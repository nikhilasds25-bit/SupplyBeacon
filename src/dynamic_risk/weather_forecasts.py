"""Ingest India-wide forecast warnings into the existing current-weather feed."""
from __future__ import annotations

import csv
import hashlib
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from src.event_extraction.temporal_validity import temporal_status

BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATASET = BASE_DIR / "data" / "weather_forecasts" / "india_weather_forecast_2026-11-20.csv"
DATASET_ID = "INDIA_WEATHER_FORECAST_2026-11-20"

INDIA_STATES_AND_UTS = {
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh",
    "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka",
    "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram",
    "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu",
    "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal",
    "Andaman and Nicobar Islands", "Chandigarh", "Dadra and Nagar Haveli and Daman and Diu",
    "Delhi", "Jammu and Kashmir", "Ladakh", "Lakshadweep", "Puducherry",
}

REQUIRED_COLUMNS = {
    "date_ist", "state_or_ut", "meteorological_area", "weather_signal",
    "forecast_category", "alert_severity", "simulated_risk_score_0_100",
    "forecast_valid_from_ist", "forecast_valid_to_ist", "source_issued_at_ist",
    "source_name", "source_url", "weather_evidence_type", "risk_score_provenance",
    "measured_weather_observation", "record_mode", "notes",
}

SEVERITY_TO_RISK_LEVEL = {
    "LOW": "Low",
    "MODERATE": "Medium",
    "HIGH": "High",
    "VERY_HIGH": "Critical",
}


class WeatherForecastDataError(ValueError):
    """The packaged forecast dataset is missing or invalid."""


def _parse_aware_timestamp(value: str, column: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise WeatherForecastDataError(f"{column} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise WeatherForecastDataError(f"{column} must include a timezone offset")
    return parsed


def _normal(value: str) -> str:
    value = value.casefold().replace("&", " and ")
    value = re.sub(r"[^\w\s]", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _warning_categories(record: dict[str, str]) -> list[str]:
    text = " ".join(
        (record.get("weather_signal", ""), record.get("forecast_category", ""))
    ).casefold().replace("_", " ")
    categories: list[str] = []
    if (
        "not specified" in text
        or "no_high_impact_alert_listed" in text
        or "no heavy-rain warning" in text
        or "rain_signal_not_heavy_alert" in text
    ):
        return ["NOT_SPECIFIED"]
    if re.search(r"\bcyclone|cyclonic storm\b", text):
        categories.append("CYCLONE")
    if re.search(r"\bextremely heavy|extreme rainfall|at least 21 cm\b", text):
        categories.append("EXTREMELY_HEAVY_RAIN")
    if re.search(r"\bvery heavy\b", text):
        categories.append("VERY_HEAVY_RAIN")
    if re.search(r"\bheavy rainfall|\bheavy rain\b", text):
        categories.append("HEAVY_RAIN")
    if re.search(r"\bthunderstorm|lightning\b", text):
        categories.append("THUNDERSTORM")
    if re.search(r"\bfog\b", text):
        categories.append("FOG")
    if re.search(r"\bgusty winds?\b", text):
        categories.append("WIND")
    if (
        re.search(r"\bscattered rainfall|\bscattered rain|\brainfall\b", text)
        and not any("HEAVY_RAIN" in category for category in categories)
    ):
        categories.append("RAIN_FORECAST")
    return list(dict.fromkeys(categories or ["OTHER_WEATHER_SIGNAL"]))


def _primary_category(categories: list[str]) -> str:
    priority = (
        "EXTREMELY_HEAVY_RAIN", "VERY_HEAVY_RAIN", "HEAVY_RAIN",
        "CYCLONE", "THUNDERSTORM", "FOG", "WIND", "RAIN_FORECAST",
    )
    return next((category for category in priority if category in categories), categories[0])


def _edge(graph: Any, source: str, target: str) -> dict[str, Any]:
    return graph.get_edge_data(source, target) or {}


def _related(graph: Any, node_id: str, relationship: str, node_type: str) -> list[str]:
    results: list[str] = []
    for neighbor in graph.successors(node_id):
        attrs = _edge(graph, str(node_id), str(neighbor))
        if attrs.get("relationship") == relationship and graph.nodes[neighbor].get("node_type") == node_type:
            results.append(str(neighbor))
    for neighbor in graph.predecessors(node_id):
        attrs = _edge(graph, str(neighbor), str(node_id))
        if attrs.get("relationship") == relationship and graph.nodes[neighbor].get("node_type") == node_type:
            results.append(str(neighbor))
    return list(dict.fromkeys(results))


def _edge_evidence(graph: Any, source: str, target: str, relationship: str) -> dict[str, Any]:
    attrs = _edge(graph, source, target)
    if attrs.get("relationship") != relationship:
        attrs = _edge(graph, target, source)
        source, target = target, source
    return {
        "source": source,
        "target": target,
        "relationship": relationship,
        "provenance": attrs.get("provenance") or attrs.get("source") or "EXISTING_GRAPH_EDGE",
    }


def _state_exposure(graph: Any, state: str, forecast_record_id: str) -> dict[str, Any]:
    if graph is None:
        return {
            "status": "UNAVAILABLE",
            "basis": "Current graph is unavailable; no exposure was inferred.",
            "warehouses": [], "locations": [], "products": [], "suppliers": [],
            "warehouse_count": None, "product_count": None, "supplier_count": None,
            "graph_evidence": [], "weather_location_paths": [], "product_paths": [],
            "catalog_only_relationships_used": False,
        }

    state_key = _normal(state)
    warehouse_locations = {
        str(node_id): [
            location_id
            for location_id in _related(graph, str(node_id), "LOCATED_IN", "Location")
            if _normal(str(graph.nodes[location_id].get("state") or "")) == state_key
        ]
        for node_id, attrs in graph.nodes(data=True)
        if attrs.get("node_type") == "Warehouse"
    }
    warehouse_locations = {
        warehouse_id: locations
        for warehouse_id, locations in warehouse_locations.items()
        if locations
    }
    warehouse_ids = sorted(warehouse_locations)
    products_by_warehouse: dict[str, list[str]] = {
        warehouse_id: sorted(
            product_id
            for product_id in _related(graph, warehouse_id, "STORED_AT", "Product")
        )
        for warehouse_id in warehouse_ids
    }
    product_ids = sorted({product_id for ids in products_by_warehouse.values() for product_id in ids})
    weather_location_paths: list[dict[str, Any]] = []
    locations: dict[str, dict[str, Any]] = {}
    product_paths: list[dict[str, Any]] = []
    for warehouse_id in warehouse_ids:
        for location_id in warehouse_locations[warehouse_id]:
            location_attrs = graph.nodes[location_id]
            locations[location_id] = {
                "node_id": location_id,
                "name": location_attrs.get("name") or location_id,
                "city": location_attrs.get("city") or "",
                "state": location_attrs.get("state") or state,
            }
            weather_location_paths.append({
                "forecast_record_id": forecast_record_id,
                "state_or_ut": state,
                "location_id": location_id,
                "warehouse_id": warehouse_id,
                "relationships": [
                    {
                        "source": forecast_record_id,
                        "target": state,
                        "relationship": "FORECAST_STATE_MATCH",
                        "provenance": "DEMO_DATASET:state_or_ut",
                    },
                    {
                        "source": state,
                        "target": location_id,
                        "relationship": "STATE_MATCHES_LOCATION_ATTRIBUTE",
                        "provenance": "CURRENT_GRAPH:Location.state",
                    },
                    _edge_evidence(graph, warehouse_id, location_id, "LOCATED_IN"),
                ],
            })
        for product_id in products_by_warehouse[warehouse_id]:
            product_paths.append({
                "product_id": product_id,
                "warehouse_id": warehouse_id,
                "relationships": [
                    _edge_evidence(graph, product_id, warehouse_id, "STORED_AT"),
                ],
            })

    supplier_paths: list[dict[str, Any]] = []
    suppliers: dict[str, str] = {}
    for supplier_id, supplier_attrs in graph.nodes(data=True):
        if supplier_attrs.get("node_type") != "Supplier":
            continue
        for brand_id in _related(graph, str(supplier_id), "SUPPLIES", "Brand"):
            for product_id in _related(graph, brand_id, "PRODUCES", "Product"):
                if product_id not in product_ids:
                    continue
                suppliers[str(supplier_id)] = str(supplier_attrs.get("name") or supplier_id)
                for warehouse_id, stored_products in products_by_warehouse.items():
                    if product_id not in stored_products:
                        continue
                    supplier_paths.append({
                        "supplier_id": str(supplier_id),
                        "brand_id": brand_id,
                        "product_id": product_id,
                        "warehouse_id": warehouse_id,
                        "relationships": [
                            _edge_evidence(graph, str(supplier_id), brand_id, "SUPPLIES"),
                            _edge_evidence(graph, brand_id, product_id, "PRODUCES"),
                            _edge_evidence(graph, product_id, warehouse_id, "STORED_AT"),
                        ],
                    })

    warehouses = [
        {
            "node_id": warehouse_id,
            "name": graph.nodes[warehouse_id].get("name") or warehouse_id,
            "city": graph.nodes[warehouse_id].get("city") or "",
            "state": state,
            "location_ids": warehouse_locations[warehouse_id],
            "scope": "STATE_CANDIDATE",
            "relationship": "LOCATED_IN",
            "provenance": "EXISTING_GRAPH_EDGE",
        }
        for warehouse_id in warehouse_ids
    ]
    products = [
        {
            "node_id": product_id,
            "name": graph.nodes[product_id].get("name") or product_id,
            "warehouse_ids": [
                warehouse_id for warehouse_id, ids in products_by_warehouse.items()
                if product_id in ids
            ],
            "relationship": "STORED_AT",
            "provenance": "EXISTING_GRAPH_EDGE",
        }
        for product_id in product_ids
    ]
    return {
        "status": "CANDIDATE_EXPOSURE" if warehouse_ids else "NO_MATCHED_WAREHOUSES",
        "basis": "State/UT candidate match from the forecast record; meteorological areas are not city-resolved.",
        "scope": "STATE_CANDIDATE",
        "warehouse_count": len(warehouse_ids),
        "product_count": len(product_ids),
        "supplier_count": len(suppliers),
        "warehouses": warehouses,
        "locations": list(locations.values()),
        "products": products,
        "suppliers": [
            {"node_id": supplier_id, "name": name, "relationship_path": "SUPPLIES -> PRODUCES -> STORED_AT"}
            for supplier_id, name in sorted(suppliers.items())
        ],
        "graph_evidence": supplier_paths,
        "weather_location_paths": weather_location_paths,
        "product_paths": product_paths,
        "catalog_only_relationships_used": False,
    }


def load_india_weather_forecasts(
    csv_path: Path | str = DEFAULT_DATASET,
    *,
    graph: Any = None,
    now: datetime | None = None,
    require_complete_coverage: bool = True,
) -> dict[str, Any]:
    """Validate forecast rows and resolve potential exposure without mutating graph/risk state."""
    path = Path(csv_path)
    if not path.is_file():
        raise FileNotFoundError(f"Weather forecast dataset not found: {path}")

    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        columns = set(reader.fieldnames or [])
        missing_columns = sorted(REQUIRED_COLUMNS - columns)
        if missing_columns:
            raise WeatherForecastDataError(f"Dataset is missing required columns: {', '.join(missing_columns)}")
        raw_records = list(reader)
    if not raw_records:
        raise WeatherForecastDataError("Dataset contains no forecast records")

    records: list[dict[str, Any]] = []
    seen_states: set[str] = set()
    for row_number, raw in enumerate(raw_records, start=2):
        row = {str(key): str(value or "").strip() for key, value in raw.items() if key is not None}
        state = row["state_or_ut"]
        missing_values = sorted(
            field for field in REQUIRED_COLUMNS - {"simulated_risk_score_0_100", "notes"}
            if not row.get(field)
        )
        if missing_values:
            raise WeatherForecastDataError(
                f"Row {row_number} is missing required values: {', '.join(missing_values)}"
            )
        if state not in INDIA_STATES_AND_UTS:
            raise WeatherForecastDataError(f"Row {row_number} has an unsupported State/UT: {state!r}")
        state_key = _normal(state)
        if state_key in seen_states:
            raise WeatherForecastDataError(f"Duplicate State/UT record: {state}")
        seen_states.add(state_key)

        try:
            date.fromisoformat(row["date_ist"])
        except ValueError as exc:
            raise WeatherForecastDataError(f"Row {row_number} has invalid date_ist") from exc
        start = _parse_aware_timestamp(row["forecast_valid_from_ist"], "forecast_valid_from_ist")
        end = _parse_aware_timestamp(row["forecast_valid_to_ist"], "forecast_valid_to_ist")
        published = _parse_aware_timestamp(row["source_issued_at_ist"], "source_issued_at_ist")
        if end <= start:
            raise WeatherForecastDataError(f"Row {row_number} forecast validity must end after it starts")
        source_url = urlparse(row["source_url"])
        if source_url.scheme not in {"http", "https"} or not source_url.netloc:
            raise WeatherForecastDataError(f"Row {row_number} has an invalid source_url")
        if row["record_mode"] != "DEMO_ONLY_NOT_LIVE_WEATHER":
            raise WeatherForecastDataError(f"Row {row_number} is not explicitly marked as demo-only weather")
        if row["measured_weather_observation"] != "NOT_PROVIDED":
            raise WeatherForecastDataError(
                f"Row {row_number} includes an observation value not supported by this demo feed"
            )
        score_value: float | None = None
        if row["simulated_risk_score_0_100"]:
            try:
                score_value = float(row["simulated_risk_score_0_100"])
            except ValueError as exc:
                raise WeatherForecastDataError(f"Row {row_number} has an invalid simulated risk score") from exc
            if not 0 <= score_value <= 100:
                raise WeatherForecastDataError(f"Row {row_number} simulated risk score must be between 0 and 100")
        if score_value is None and row["risk_score_provenance"] != "NOT_ASSIGNED":
            raise WeatherForecastDataError(f"Row {row_number} has no demo score but declares a score provenance")
        if score_value is not None and row["risk_score_provenance"] != "SYNTHETIC_DEMO_SCORE":
            raise WeatherForecastDataError(f"Row {row_number} score is not marked as synthetic demo data")

        categories = _warning_categories(row)
        record_id = hashlib.sha256(
            f"{DATASET_ID}|{state_key}|{start.isoformat()}|{end.isoformat()}".encode("utf-8")
        ).hexdigest()[:16]
        status = temporal_status(start.isoformat(), end.isoformat(), now=now)
        has_forecast_signal = categories != ["NOT_SPECIFIED"]
        exposure = (
            _state_exposure(graph, state, f"{DATASET_ID}:{record_id}")
            if has_forecast_signal and status in {"ACTIVE", "UPCOMING"}
            else {
                "status": "NOT_APPLICABLE" if not has_forecast_signal else "NO_CURRENT_EXPOSURE",
                "basis": (
                    "The source record does not specify a high-impact weather alert."
                    if not has_forecast_signal
                    else f"Forecast is {status.lower()}; it is not a current exposure."
                ),
                "warehouses": [], "locations": [], "products": [], "suppliers": [],
                "warehouse_count": 0, "product_count": 0, "supplier_count": 0,
                "graph_evidence": [], "weather_location_paths": [], "product_paths": [],
                "catalog_only_relationships_used": False,
            }
        )
        alert_severity = row["alert_severity"].upper()
        records.append({
            "record_id": f"{DATASET_ID}:{record_id}",
            "date_ist": row["date_ist"],
            "state_or_ut": state,
            "meteorological_area": row["meteorological_area"],
            "weather_signal": row["weather_signal"],
            "forecast_category": row["forecast_category"],
            "warning_category": _primary_category(categories),
            "warning_categories": categories,
            "alert_severity": alert_severity,
            "risk_level": SEVERITY_TO_RISK_LEVEL.get(alert_severity, "Unavailable"),
            "simulated_risk_score_0_100": score_value,
            "risk_score_provenance": row["risk_score_provenance"],
            "forecast_valid_from_ist": start.isoformat(),
            "forecast_valid_to_ist": end.isoformat(),
            "published_at": published.isoformat(),
            "observed_at": None,
            "source_updated_at": None,
            "event_start": start.isoformat(),
            "event_end": end.isoformat(),
            "event_status": status,
            "temporal_basis": "Explicit forecast validity interval supplied in the demo dataset",
            "source_name": row["source_name"],
            "source_url": row["source_url"],
            "weather_evidence_type": row["weather_evidence_type"],
            "measured_weather_observation": row["measured_weather_observation"],
            "record_mode": row["record_mode"],
            "notes": row["notes"],
            "provenance": ["SIMULATED", "IMD_FORECAST_REFERENCE", "DEMO_DATASET"],
            "is_heavy_rain_warning": any("HEAVY_RAIN" in category for category in categories),
            "is_severe_weather_warning": alert_severity in {"HIGH", "VERY_HIGH"},
            "operational_disruption_confirmed": False,
            "exposure": exposure,
        })

    if require_complete_coverage:
        expected_states = {_normal(state) for state in INDIA_STATES_AND_UTS}
        missing_state_keys = expected_states - seen_states
        missing_states = sorted(
            state for state in INDIA_STATES_AND_UTS
            if _normal(state) in missing_state_keys
        )
        unexpected_count = len(seen_states) != 36
        if missing_states or unexpected_count:
            raise WeatherForecastDataError(
                f"Expected exactly 36 distinct State/UT records; found {len(seen_states)}. "
                f"Missing: {', '.join(missing_states) or 'none'}"
            )

    summary = {
        "dataset_id": DATASET_ID,
        "dataset_name": path.name,
        "dataset_date": "2026-11-20",
        "states_uts_covered": len(seen_states),
        "record_count": len(records),
        "heavy_rain_warning_count": sum(record["is_heavy_rain_warning"] for record in records),
        "severe_weather_warning_count": sum(record["is_severe_weather_warning"] for record in records),
        "event_status_counts": {
            status: sum(record["event_status"] == status for record in records)
            for status in ("ACTIVE", "UPCOMING", "EXPIRED", "UNKNOWN")
        },
        "warning_category_counts": {
            category: sum(category in record["warning_categories"] for record in records)
            for category in sorted({
                category for record in records for category in record["warning_categories"]
            })
        },
        "provenance": ["SIMULATED", "IMD_FORECAST_REFERENCE", "DEMO_DATASET"],
        "risk_scores_are_simulated": True,
        "observations_provided": False,
        "operational_disruptions_confirmed": 0,
    }
    return {
        "generated_at": (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(),
        "timezone": "Asia/Kolkata",
        "source": str(path.relative_to(BASE_DIR)) if path.is_relative_to(BASE_DIR) else path.name,
        "summary": summary,
        "forecast_warnings": records,
    }
