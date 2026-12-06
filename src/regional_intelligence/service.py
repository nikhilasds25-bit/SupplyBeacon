from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from src.bom.service import build_workspace_graph
from src.dynamic_risk.weather_forecasts import load_india_weather_forecasts
from src.event_extraction.temporal_validity import temporal_status
from src.regional_intelligence.geography import (
    GeographyRecord,
    geography_summary,
    load_india_geography,
    graph_logistics_locations,
    normalize_name,
)

MAX_EXPOSURE_PATHS = 500
MAX_UNRESOLVED_LOCATIONS = 500
def _region_index(records: list[GeographyRecord]) -> tuple[
    dict[str, GeographyRecord], dict[str, GeographyRecord]
]:
    by_id = {record.region_id: record for record in records}
    by_name: dict[str, list[GeographyRecord]] = defaultdict(list)
    for record in records:
        if record.region_type != "DISTRICT":
            continue
        for name in (record.name, *record.aliases):
            by_name[normalize_name(name)].append(record)
    return by_id, {
        key: values[0]
        for key, values in by_name.items()
        if len({item.region_id for item in values}) == 1
    }


def _exact_district_match(
    value: str | None,
    by_id: dict[str, GeographyRecord],
    districts: dict[str, GeographyRecord],
) -> GeographyRecord | None:
    normalized = normalize_name(value)
    if not normalized:
        return None
    direct = districts.get(normalized)
    if direct:
        return direct
    tokens = [normalize_name(token) for token in str(value).split(",")]
    tokens = [token for token in tokens if token]
    if not tokens:
        return None
    candidates = {
        districts[token].region_id
        for token in tokens
        if token in districts
    }
    if len(candidates) != 1:
        return None
    district = by_id[next(iter(candidates))]
    parent = by_id.get(district.parent_region_id or "")
    if parent is None:
        return None
    other_tokens = set(tokens) - {
        normalize_name(district.name),
        *(normalize_name(alias) for alias in district.aliases),
    }
    parent_names = {normalize_name(parent.name), *(normalize_name(alias) for alias in parent.aliases)}
    return district if other_tokens and other_tokens <= parent_names else None


def _resolve_warning_area(
    area: dict[str, Any],
    records: list[GeographyRecord],
    by_id: dict[str, GeographyRecord],
    unique_districts: dict[str, GeographyRecord],
) -> dict[str, Any]:
    area_desc = str(area.get("area_desc") or "")
    tokens = {normalize_name(token) for token in area_desc.split(",") if normalize_name(token)}
    district_code_names = {
        "lgd", "lgd district code", "district lgd code",
    }
    state_code_names = {
        "lgd state code", "state lgd code",
    }
    district_codes: set[str] = set()
    state_codes: set[str] = set()
    invalid_code = False
    for geocode in area.get("geocodes") or []:
        if not isinstance(geocode, dict):
            continue
        value_name = normalize_name(geocode.get("value_name"))
        value = str(geocode.get("value") or "").strip()
        if value_name in district_code_names:
            if value.isdigit():
                district_codes.add(value)
            elif value:
                invalid_code = True
        elif value_name in state_code_names:
            if value.isdigit():
                state_codes.add(value)
            elif value:
                invalid_code = True

    states_by_code = {
        record.source_record_id: record
        for record in records
        if record.region_type in {"STATE", "UNION_TERRITORY"}
    }
    districts_by_code: dict[str, list[GeographyRecord]] = defaultdict(list)
    districts_by_name: dict[str, list[GeographyRecord]] = defaultdict(list)
    for record in records:
        if record.region_type != "DISTRICT":
            continue
        districts_by_code[str(record.source_record_id or "")].append(record)
        for name in (record.name, *record.aliases):
            districts_by_name[normalize_name(name)].append(record)

    unresolved = {
        "region": None,
        "state": None,
        "matching_method": "UNRESOLVED",
        "resolution_confidence": "NONE",
        "resolution_status": "UNRESOLVED",
        "reason": "Area does not exactly match an LGD district identity.",
    }
    if len(district_codes) > 1 or len(state_codes) > 1:
        return {**unresolved, "reason": "Area contains conflicting LGD district or state codes."}
    if invalid_code:
        return {**unresolved, "reason": "Area contains a non-numeric LGD code."}

    state_code = next(iter(state_codes), None)
    state = states_by_code.get(state_code) if state_code else None
    if state_code and state is None:
        return {**unresolved, "reason": "CAP state LGD code is absent from the loaded official state registry."}
    if state is None:
        state_name_matches = [
            record for record in records
            if record.region_type in {"STATE", "UNION_TERRITORY"}
            and normalize_name(record.name) in tokens
        ]
        if len(state_name_matches) == 1:
            state = state_name_matches[0]

    if district_codes:
        district_code = next(iter(district_codes))
        matches = districts_by_code.get(district_code, [])
        if state is not None:
            matches = [
                record for record in matches
                if record.parent_region_id == state.region_id
            ]
        if len(matches) == 1:
            return {
                **unresolved,
                "region": matches[0],
                "state": state or by_id.get(matches[0].parent_region_id or ""),
                "matching_method": "EXACT_LGD_DISTRICT_CODE",
                "resolution_confidence": "HIGH",
                "resolution_status": "RESOLVED",
                "reason": None,
            }
        return {
            **unresolved,
            "reason": (
                "LGD district code does not uniquely match the loaded registry"
                + (" within the supplied state code." if state_code else ".")
            ),
        }

    name_candidates: dict[str, GeographyRecord] = {}
    for token in tokens:
        for record in districts_by_name.get(token, []):
            name_candidates[record.region_id] = record
    if state is not None:
        name_candidates = {
            key: record for key, record in name_candidates.items()
            if record.parent_region_id == state.region_id
        }
    if len(name_candidates) == 1:
        region = next(iter(name_candidates.values()))
        parent = by_id.get(region.parent_region_id or "")
        parent_names = {
            normalize_name(parent.name),
            *(normalize_name(alias) for alias in parent.aliases),
        } if parent else set()
        has_state_name = bool(tokens & parent_names)
        if state is not None or has_state_name:
            method = "EXACT_LGD_DISTRICT_NAME_AND_STATE"
            confidence = "HIGH"
        elif normalize_name(area_desc) in unique_districts:
            method = "EXACT_UNIQUE_LGD_DISTRICT_NAME"
            confidence = "MEDIUM"
        else:
            method = "EXACT_LGD_DISTRICT_NAME"
            confidence = "LOW"
        return {
            **unresolved,
            "region": region,
            "state": parent,
            "matching_method": method,
            "resolution_confidence": confidence,
            "resolution_status": "RESOLVED",
            "reason": None,
        }

    if state is None:
        normalized_area = normalize_name(area_desc)
        state_matches = [
            record for record in records
            if record.region_type in {"STATE", "UNION_TERRITORY"}
            and normalized_area
            and normalized_area in {
                normalize_name(record.name),
                *(normalize_name(alias) for alias in record.aliases),
            }
        ]
        state = state_matches[0] if len(state_matches) == 1 else None
    if state is not None:
        return {
            **unresolved,
            "state": state,
            "matching_method": "EXACT_LGD_STATE_CODE" if state_code else "EXACT_LGD_STATE_NAME",
            "resolution_status": "STATE_ONLY",
            "reason": "State-level scope is not expanded to districts or supplier sites.",
        }
    return unresolved


def _graph_indexes(graph_data: dict[str, Any]) -> tuple[
    dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]
]:
    nodes = {str(node["id"]): node for node in graph_data.get("nodes", [])}
    incoming: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for edge in graph_data.get("edges", []):
        target = str(edge.get("target"))
        incoming[target].append(edge)
    return nodes, incoming


def _path_edge(
    path_from: str,
    path_to: str,
    graph_edge: dict[str, Any] | None,
    *,
    relationship: str,
    provenance: str,
    traversal: str = "FORWARD",
    source_reference: str | None = None,
) -> dict[str, Any]:
    return {
        "from": path_from,
        "to": path_to,
        "relationship": relationship,
        "provenance": provenance,
        "traversal_direction": traversal,
        "graph_edge_source": graph_edge.get("source") if graph_edge else None,
        "graph_edge_target": graph_edge.get("target") if graph_edge else None,
        "source_reference": source_reference or (
            graph_edge.get("source_reference") if graph_edge else None
        ),
    }


def _edges_for_line(
    edges: list[dict[str, Any]],
    relation: str,
    line_id: str,
) -> list[dict[str, Any]]:
    return [
        edge for edge in edges
        if edge.get("relation_type") == relation and edge.get("line_id") == line_id
    ]


def _build_warning_exposure(
    warning: dict[str, Any],
    graph_data: dict[str, Any],
    records: list[GeographyRecord],
    now: datetime,
    unresolved: list[dict[str, Any]],
) -> dict[str, Any]:
    by_id, districts = _region_index(records)
    nodes, incoming = _graph_indexes(graph_data)
    warning_id = str(warning.get("record_id") or "UNKNOWN_IMD_ALERT")
    warning_status = temporal_status(
        warning.get("event_start"),
        warning.get("event_end"),
        now=now,
    )
    areas = warning.get("areas") or []
    area_matches = [
        {
            "source_area": area,
            **_resolve_warning_area(area, records, by_id, districts),
        }
        for area in areas
        if isinstance(area, dict)
    ]
    warning["original_source_geography"] = deepcopy(areas)
    warning["geography_matches"] = [
        {
            "original_source_geography": deepcopy(match["source_area"]),
            "matched_lgd_district_code": (
                match["region"].source_record_id if match["region"] else None
            ),
            "matched_state_lgd_code": (
                match["state"].source_record_id if match["state"] else None
            ),
            "matching_method": match["matching_method"],
            "resolution_confidence": match["resolution_confidence"],
            "resolution_status": match["resolution_status"],
            "reason": match["reason"],
        }
        for match in area_matches
    ]
    warning["matched_lgd_district_codes"] = list(dict.fromkeys(
        str(match["region"].source_record_id)
        for match in area_matches
        if match["region"] and match["region"].source_record_id
    ))
    methods = list(dict.fromkeys(
        match["matching_method"] for match in area_matches
        if match["resolution_status"] == "RESOLVED"
    ))
    warning["matching_method"] = methods[0] if len(methods) == 1 else (
        "MULTIPLE_METHODS" if methods else "UNRESOLVED"
    )
    confidence_order = {"NONE": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3}
    confidences = [
        match["resolution_confidence"] for match in area_matches
        if match["resolution_status"] == "RESOLVED"
    ]
    warning["resolution_confidence"] = (
        min(confidences, key=lambda value: confidence_order.get(value, 0))
        if confidences else "NONE"
    )
    cap_status = str(warning.get("cap_status") or "").casefold()
    message_type = str(warning.get("message_type") or "").casefold()
    scope = str(warning.get("scope") or "").casefold()
    source_freshness = str(warning.get("source_feed_freshness") or "").upper()
    lifecycle_status = str(warning.get("lifecycle_status") or "").upper()
    archive_status = str(warning.get("archive_status") or "").upper()
    ineligible_reason = None
    if source_freshness and source_freshness != "FRESH":
        ineligible_reason = (
            f"IMD CAP source feed is {source_freshness}; warning is retained but cannot produce current exposure."
        )
    elif lifecycle_status and lifecycle_status != "ACTIVE":
        ineligible_reason = (
            f"CAP lifecycle status is {lifecycle_status}; warning cannot produce current exposure."
        )
    elif archive_status and archive_status != "AVAILABLE":
        ineligible_reason = "Original CAP payload was not archived; warning cannot produce current exposure."
    elif warning.get("source_payload_archived") is False:
        ineligible_reason = "Original CAP payload is unavailable; warning cannot produce current exposure."
    if ineligible_reason:
        return {
            "status": "NOT_CURRENTLY_ELIGIBLE",
            "event_status": warning_status,
            "eligibility_reason": ineligible_reason,
            "paths": [],
            "matched_regions": [
                match["region"].as_dict()
                for match in area_matches if match["region"]
            ],
            "matched_states": [
                match["state"].as_dict()
                for match in area_matches if match["state"]
            ],
            "affected_components": [],
            "affected_products": [],
            "uncertainty": [
                "The source record is retained, but stale, unarchived, or superseded evidence cannot establish current exposure."
            ],
        }
    if cap_status != "actual" or message_type not in {"alert", "update"} or scope != "public":
        return {
            "status": "NOT_CURRENTLY_ELIGIBLE",
            "event_status": warning_status,
            "eligibility_reason": (
                "Only public CAP Alert/Update messages with CAP status Actual can be matched."
            ),
            "paths": [],
            "matched_regions": [
                match["region"].as_dict()
                for match in area_matches if match["region"]
            ],
            "matched_states": [
                match["state"].as_dict()
                for match in area_matches if match["state"]
            ],
            "affected_components": [],
            "affected_products": [],
            "uncertainty": [
                "This CAP message is retained as source evidence but is not eligible for current BOM exposure."
            ],
        }
    paths: list[dict[str, Any]] = []
    paths_truncated = False
    matched_regions: set[str] = set()
    matched_states: set[str] = set()
    if warning_status not in {"ACTIVE", "UPCOMING"}:
        return {
            "status": "NOT_CURRENTLY_ELIGIBLE",
            "event_status": warning_status,
            "paths": [],
            "matched_regions": [],
            "matched_states": [],
            "affected_components": [],
            "affected_products": [],
            "uncertainty": [
                "Only active or upcoming official warnings are eligible for potential BOM exposure."
            ],
        }

    if not areas:
        unresolved.append({
            "evidence_id": warning_id,
            "location": None,
            "location_type": "WARNING_SCOPE",
            "resolution_status": "UNRESOLVED",
            "reason": "IMD alert has no parseable geographic area.",
        })
    for match in area_matches:
        area = match["source_area"]
        area_name = area.get("area_desc")
        region = match["region"]
        if region is None:
            state_match = match["state"]
            if state_match:
                matched_states.add(state_match.region_id)
            unresolved.append({
                "evidence_id": warning_id,
                "location": area_name,
                "location_type": "WARNING_SCOPE",
                "resolution_status": "UNRESOLVED",
                "reason": (
                    "State/UT-wide warnings are not expanded to all districts or suppliers."
                    if state_match
                    else match["reason"] or "Area does not exactly match a loaded official district record."
                ),
            })
            continue
        matched_regions.add(region.region_id)
        parent = by_id.get(region.parent_region_id or "")
        if parent:
            matched_states.add(parent.region_id)
        region_node_id = f"GEOGRAPHY:{region.region_id}"
        site_nodes = [
            node for node in nodes.values()
            if node.get("node_type") == "SUPPLIER_LOCATION"
            and _exact_district_match(str(node.get("name") or ""), by_id, districts) == region
        ]
        region_path_count = 0
        for site in site_nodes:
            site_id = str(site["id"])
            for site_edge in incoming.get(site_id, []):
                if site_edge.get("relation_type") != "OPERATES_AT":
                    continue
                supplier_id = str(site_edge.get("source"))
                for supplier_edge in incoming.get(supplier_id, []):
                    if supplier_edge.get("relation_type") != "SUPPLIED_BY":
                        continue
                    component_id = str(supplier_edge.get("source"))
                    line_id = str(supplier_edge.get("line_id") or "")
                    if not line_id or supplier_edge.get("line_id") != site_edge.get("line_id"):
                        continue
                    line_edges = _edges_for_line(
                        incoming.get(component_id, []), "SPECIFIES_COMPONENT", line_id
                    )
                    product_edges = _edges_for_line(
                        incoming.get(line_id, []), "HAS_BOM_LINE", line_id
                    )
                    if not line_edges or not product_edges:
                        continue
                    line_edge = line_edges[0]
                    product_edge = product_edges[0]
                    product_id = str(product_edge.get("source"))
                    evidence_edges = [
                        _path_edge(
                            warning_id,
                            region_node_id,
                            None,
                            relationship="OFFICIAL_WARNING_COVERS_DISTRICT",
                            provenance=(
                                "OFFICIAL_IMD_CAP_AREA + "
                                + str(match["matching_method"])
                            ),
                            source_reference=warning.get("source_url"),
                        ),
                        _path_edge(
                            region_node_id,
                            site_id,
                            None,
                            relationship="EXACT_DISTRICT_NAME_MATCH",
                            provenance="OFFICIAL_LGD_NAME + CUSTOMER_PROVIDED_SITE_TEXT",
                            source_reference=region.source_url,
                        ),
                        _path_edge(
                            site_id,
                            supplier_id,
                            site_edge,
                            relationship="OPERATES_AT",
                            provenance="CUSTOMER_PROVIDED",
                            traversal="REVERSE",
                        ),
                        _path_edge(
                            supplier_id,
                            component_id,
                            supplier_edge,
                            relationship="SUPPLIED_BY",
                            provenance="CUSTOMER_PROVIDED",
                            traversal="REVERSE",
                        ),
                        _path_edge(
                            component_id,
                            line_id,
                            line_edge,
                            relationship="SPECIFIES_COMPONENT",
                            provenance="CUSTOMER_PROVIDED",
                            traversal="REVERSE",
                        ),
                        _path_edge(
                            line_id,
                            product_id,
                            product_edge,
                            relationship="HAS_BOM_LINE",
                            provenance="CUSTOMER_PROVIDED",
                            traversal="REVERSE",
                        ),
                    ]
                    paths.append({
                        "path_id": f"{warning_id}:{line_id}",
                        "nodes": [
                            warning_id, region_node_id, site_id, supplier_id,
                            component_id, line_id, product_id,
                        ],
                        "relationships": evidence_edges,
                        "region": region.as_dict(),
                        "state": parent.name if parent else None,
                        "supplier_site": site,
                        "supplier": nodes.get(supplier_id, {}),
                        "component": nodes.get(component_id, {}),
                        "bom_line": nodes.get(line_id, {}),
                        "finished_product": nodes.get(product_id, {}),
                        "bom_source_reference": line_edge.get("source_reference"),
                    })
                    region_path_count += 1
                    if len(paths) >= MAX_EXPOSURE_PATHS:
                        paths_truncated = True
                        break
                if len(paths) >= MAX_EXPOSURE_PATHS:
                    break
            if len(paths) >= MAX_EXPOSURE_PATHS:
                break
        if paths_truncated:
            break
        if not region_path_count:
            unresolved.append({
                "evidence_id": warning_id,
                "location": area_name,
                "location_type": "DISTRICT",
                "region_id": region.region_id,
                "resolution_status": "NO_MATCHING_CUSTOMER_BOM_SITE",
                "reason": "No complete customer BOM supplier-site dependency path matched this district.",
            })

    components = {
        path["component"]["id"]: path["component"]
        for path in paths
    }
    products = {
        path["finished_product"]["id"]: path["finished_product"]
        for path in paths
    }
    return {
        "status": "POTENTIAL_BOM_EXPOSURE" if paths else (
            "UNRESOLVED_LOCATION" if unresolved else "NO_MATCHED_BOM_PATH"
        ),
        "event_status": warning_status,
        "matched_regions": [
            by_id[region_id].as_dict() for region_id in sorted(matched_regions)
        ],
        "matched_states": [
            by_id[state_id].as_dict() for state_id in sorted(matched_states)
        ],
        "matched_bom_line_count": len(paths),
        "affected_component_count": len(components),
        "affected_product_count": len(products),
        "affected_components": list(components.values()),
        "affected_products": list(products.values()),
        "paths": paths,
        "paths_truncated": paths_truncated,
        "uncertainty": [
            "Supplier-site locations are customer-provided text and are not independently geocoded.",
            "A potential geographic match does not establish site damage, inventory loss, or an operational interruption.",
            "The BOM describes sourced component relationships, not current inventory or on-hand quantities.",
        ],
    }


def _weather_observations(state: dict[str, Any]) -> list[dict[str, Any]]:
    cities = (state.get("weather") or {}).get("cities") or {}
    observations: list[dict[str, Any]] = []
    for key, record in cities.items():
        if not isinstance(record, dict):
            continue
        provider = str(record.get("source_channel") or (
            "WEATHERAPI" if str(key).endswith(":WEATHERAPI") else "OPENWEATHER"
        ))
        alerts = record.get("alerts") or []
        record_kind = str(record.get("record_kind") or (
            "ALERT" if alerts
            else "DAILY_FORECAST" if provider == "WEATHERAPI"
            else "OBSERVATION"
        ))
        if record_kind != "OBSERVATION":
            continue
        if str(record.get("location_validation_status") or "").upper().startswith("REJECTED"):
            continue
        weather = (record.get("weather") or [{}])[0]
        epoch = record.get("dt")
        try:
            observed_at = datetime.fromtimestamp(int(epoch), timezone.utc).isoformat() if epoch else None
        except (TypeError, ValueError, OSError):
            observed_at = None
        observations.append({
            "evidence_id": f"OBSERVATION:{key}",
            "evidence_type": "CURRENT_OBSERVATION",
            "title": weather.get("description") or weather.get("main") or "Current weather observation",
            "location": record.get("requested_city") or record.get("city") or str(key).split(":", 1)[0],
            "severity": "UNKNOWN",
            "published_at": None,
            "observed_at": observed_at,
            "source_updated_at": record.get("source_updated_at"),
            "event_start": None,
            "event_end": None,
            "event_status": "OBSERVATION",
            "source_name": provider,
            "source_url": record.get("source_url"),
            "provenance": ["EXTERNAL_WEATHER_PROVIDER", "OBSERVATION"],
            "operational_disruption_confirmed": False,
            "details": {
                "temperature_c": (record.get("main") or {}).get("temp"),
                "rain": record.get("rain") or {},
                "wind": record.get("wind") or {},
            },
        })
    return observations


def _event_evidence(
    state: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    news: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    confirmed: list[dict[str, Any]] = []
    for event in state.get("events", []):
        category = str(event.get("Category") or event.get("category") or "").casefold()
        base = {
            "evidence_id": str(event.get("Event_ID") or event.get("event_id") or ""),
            "title": event.get("Title") or event.get("title") or "",
            "location": event.get("Location") or event.get("location") or None,
            "severity": event.get("Severity") or event.get("severity") or "UNKNOWN",
            "published_at": event.get("published_at") or event.get("Date"),
            "observed_at": event.get("observed_at"),
            "source_updated_at": event.get("source_updated_at"),
            "event_start": event.get("event_start"),
            "event_end": event.get("event_end"),
            "event_status": event.get("event_status") or "UNKNOWN",
            "source_name": event.get("source_channel") or event.get("Source") or "Existing event pipeline",
            "source_url": event.get("source_url") or event.get("Source_URL"),
            "provenance": ["EXISTING_CURRENT_EVENT"],
            "operational_disruption_confirmed": (
                event.get("operational_disruption_confirmed") is True
                or event.get("Operational_Disruption_Confirmed") is True
            ),
        }
        if category == "news":
            news.append({
                **base,
                "evidence_type": "NEWS_REPORT",
                "details": "News reports are evidence candidates and are not independently confirmed disruptions.",
            })
        if event.get("Operationally_Relevant") is True or event.get("operationally_relevant") is True:
            row = {
                **base,
                "evidence_type": (
                    "CONFIRMED_OPERATIONAL_DISRUPTION"
                    if base["operational_disruption_confirmed"]
                    else "OPERATIONAL_EVENT_CANDIDATE"
                ),
                "details": (
                    "Explicitly marked confirmed by the source pipeline."
                    if base["operational_disruption_confirmed"]
                    else "Rule-eligible operational candidate; not independently confirmed."
                ),
            }
            (confirmed if base["operational_disruption_confirmed"] else candidates).append(row)
    return news, candidates, confirmed


def _filter_rows(
    rows: list[dict[str, Any]],
    *,
    state: str | None,
    district: str | None,
    severity: str | None,
) -> list[dict[str, Any]]:
    state_key = normalize_name(state)
    district_key = normalize_name(district)
    severity_key = normalize_name(severity)
    filtered = []
    for row in rows:
        areas = row.get("areas") or []
        area_names = {normalize_name(area.get("area_desc")) for area in areas}
        row_state = normalize_name(row.get("state"))
        row_district = normalize_name(row.get("district"))
        if state_key and state_key not in {row_state, *(normalize_name(v) for v in row.get("states") or [])}:
            continue
        if district_key and district_key not in {row_district, *area_names}:
            continue
        if severity_key and normalize_name(row.get("severity")) != severity_key:
            continue
        filtered.append(row)
    return filtered


def build_india_regional_intelligence(
    workspace_id: str,
    warning_feed: dict[str, Any],
    state_data: dict[str, Any],
    *,
    forecast_feed: dict[str, Any] | None = None,
    geography_records: list[GeographyRecord] | None = None,
    state_filter: str | None = None,
    district_filter: str | None = None,
    severity_filter: str | None = None,
    evidence_type_filter: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    current_time = now or datetime.now(timezone.utc)
    records = geography_records if geography_records is not None else load_india_geography()
    records = records + graph_logistics_locations(state_data.get("graph"), records)
    geography_by_id, districts = _region_index(records)
    unresolved: list[dict[str, Any]] = []
    graph_data = build_workspace_graph(workspace_id)
    for node in graph_data.get("nodes", []):
        if node.get("node_type") != "SUPPLIER_LOCATION":
            continue
        if _exact_district_match(str(node.get("name") or ""), geography_by_id, districts):
            continue
        unresolved.append({
            "evidence_id": node["id"],
            "location": node.get("name"),
            "location_type": "CUSTOMER_BOM_SUPPLIER_SITE",
            "resolution_status": "UNRESOLVED",
            "reason": "Supplier-site text does not exactly match a loaded official district record.",
            "provenance": node.get("provenance") or "CUSTOMER_PROVIDED",
        })

    warnings = deepcopy(warning_feed.get("warnings") or [])
    for warning in warnings:
        exposure = _build_warning_exposure(
            warning,
            graph_data,
            records,
            current_time,
            unresolved,
        )
        warning["exposure"] = exposure
        matched_regions = exposure.get("matched_regions") or []
        if matched_regions:
            warning["district"] = matched_regions[0]["name"] if len(matched_regions) == 1 else None
        warning["states"] = [
            region["name"] for region in exposure.get("matched_states", [])
        ]
        warning["state"] = warning["states"][0] if len(warning["states"]) == 1 else None
        for path in exposure.get("paths", []):
            path["evidence_type"] = "OFFICIAL_WARNING"

    current_observations = _weather_observations(state_data)
    if forecast_feed is None:
        try:
            forecast_feed = load_india_weather_forecasts(graph=None)
        except (FileNotFoundError, ValueError) as exc:
            forecast_feed = {"forecast_warnings": [], "error": str(exc)}
    forecast_rows = [
        {
            "evidence_id": warning["record_id"],
            "evidence_type": "FORECAST",
            "title": warning.get("weather_signal") or warning.get("forecast_category"),
            "location": warning.get("meteorological_area"),
            "state": warning.get("state_or_ut"),
            "district": None,
            "severity": warning.get("alert_severity") or "UNKNOWN",
            "published_at": warning.get("published_at"),
            "observed_at": None,
            "source_updated_at": warning.get("source_updated_at"),
            "event_start": warning.get("event_start"),
            "event_end": warning.get("event_end"),
            "event_status": warning.get("event_status"),
            "source_name": warning.get("source_name"),
            "source_url": warning.get("source_url"),
            "provenance": warning.get("provenance") or ["SIMULATED", "DEMO_DATASET"],
            "operational_disruption_confirmed": False,
            "details": warning.get("notes"),
        }
        for warning in forecast_feed.get("forecast_warnings", [])
    ]
    news, operational_candidates, confirmed_disruptions = _event_evidence(state_data)

    evidence_groups = {
        "current_observations": current_observations,
        "forecasts": forecast_rows,
        "official_warnings": warnings,
        "news_reports": news,
        "operational_event_candidates": operational_candidates,
        "confirmed_disruptions": confirmed_disruptions,
    }
    selected_type = (evidence_type_filter or "").strip().upper()
    for group_name, rows in list(evidence_groups.items()):
        evidence_groups[group_name] = _filter_rows(
            rows,
            state=state_filter,
            district=district_filter,
            severity=severity_filter,
        )
        if selected_type and selected_type not in {
            row.get("evidence_type") for row in evidence_groups[group_name]
        }:
            evidence_groups[group_name] = []
    all_evidence = [
        row for rows in evidence_groups.values() for row in rows
    ]
    paths = [
        path
        for warning in evidence_groups["official_warnings"]
        for path in warning.get("exposure", {}).get("paths", [])
    ]
    geo_summary = geography_summary(records)
    unresolved_location_count = len(unresolved)
    locations_truncated = unresolved_location_count > MAX_UNRESOLVED_LOCATIONS
    unresolved = unresolved[:MAX_UNRESOLVED_LOCATIONS]
    imd_source = {
        key: value
        for key, value in warning_feed.items()
        if key != "warnings"
    }
    return {
        "workspace_id": workspace_id,
        "generated_at": current_time.astimezone(timezone.utc).isoformat(),
        "evidence_groups": evidence_groups,
        "evidence_count": len(all_evidence),
        "summary": {
            "current_observation_count": len(evidence_groups["current_observations"]),
            "forecast_count": len(evidence_groups["forecasts"]),
            "official_warning_count": len(evidence_groups["official_warnings"]),
            "news_report_count": len(evidence_groups["news_reports"]),
            "operational_event_candidate_count": len(evidence_groups["operational_event_candidates"]),
            "confirmed_disruption_count": len(evidence_groups["confirmed_disruptions"]),
            "potential_bom_path_count": len(paths),
            "affected_customer_component_count": len({
                path["component"]["id"] for path in paths
            }),
            "affected_finished_product_count": len({
                path["finished_product"]["id"] for path in paths
            }),
            "unresolved_location_count": unresolved_location_count,
        },
        "sources": {
            "imd_cap": imd_source,
            "forecast_reference": {
                "status": "UNAVAILABLE" if forecast_feed.get("error") else "AVAILABLE",
                "source": forecast_feed.get("source"),
                "error": forecast_feed.get("error"),
                "provenance": ["SIMULATED", "DEMO_DATASET"],
            },
            "geography": {
                **geo_summary,
                "source_name": "Local Government Directory (LGD), Ministry of Panchayati Raj",
                "source_url": "https://lgdirectory.gov.in/",
                "source_note": (
                    "State/UT codes are loaded from the official LGD directory. Districts, "
                    "clusters, ports, and logistics records require an official-source CSV."
                ),
                "district_import_env": "SUPPLYBEACON_INDIA_GEOGRAPHY_CSV",
            },
        },
        "geography": {
            "regions": [record.as_dict() for record in records],
            "states": [
                record.as_dict()
                for record in records
                if record.region_type in {"STATE", "UNION_TERRITORY"}
            ],
            "districts": [
                record.as_dict()
                for record in records
                if record.region_type == "DISTRICT"
            ],
            "industrial_clusters": [
                record.as_dict()
                for record in records
                if record.region_type == "INDUSTRIAL_CLUSTER"
            ],
            "ports": [
                record.as_dict()
                for record in records
                if record.region_type == "PORT"
            ],
            "logistics_locations": [
                record.as_dict()
                for record in records
                if record.region_type == "LOGISTICS_LOCATION"
            ],
        },
        "unresolved_locations": unresolved,
        "unresolved_locations_truncated": locations_truncated,
        "graph": {
            "node_count": graph_data.get("node_count"),
            "edge_count": graph_data.get("edge_count"),
            "line_count": graph_data.get("line_count"),
            "truncated": graph_data.get("truncated"),
            "version_selection": graph_data.get("version_selection"),
        },
        "matching_contract": {
            "district_match": "Exact official district name or alias only; no fuzzy or coordinate inference.",
            "state_warnings_expand_to_suppliers": False,
            "supplier_location_provenance": "CUSTOMER_PROVIDED",
            "operational_disruption_confirmed_by_warning": False,
        },
        "limitations": [
            "A state/UT warning is never expanded to all districts, sites, suppliers, or products.",
            "Only active or upcoming official IMD warnings can produce potential BOM paths.",
            "District, cluster, port, and logistics records are used only when loaded with official source provenance.",
            "Customer BOM supplier sites are text assertions; exact-name matching is not independent site verification.",
            "Potential exposure is not a confirmed disruption, inventory loss, or product-risk score.",
            "Workspace IDs partition BOM data but are not an authorization boundary.",
        ],
    }
