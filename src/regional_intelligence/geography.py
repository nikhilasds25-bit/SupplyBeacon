from __future__ import annotations

import csv
import os
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parents[2]
STATE_DATASET = BASE_DIR / "data" / "india_geography" / "states_uts.csv"
LGD_DISTRICTS_DATASET = (
    BASE_DIR
    / "data" / "india_geography" / "lgd" / "normalized"
    / "india_lgd_districts_current.csv"
)
LEGACY_LGD_DISTRICTS_DATASET = (
    BASE_DIR / "data" / "india_evidence_pack" / "data" / "lgd_current"
    / "india_lgd_districts_current.csv"
)
GEOGRAPHY_TYPES = {
    "STATE",
    "UNION_TERRITORY",
    "DISTRICT",
    "INDUSTRIAL_CLUSTER",
    "PORT",
    "LOGISTICS_LOCATION",
}
OFFICIAL_SOURCE = "OFFICIAL_SOURCE"


class GeographyDataError(ValueError):
    """The configured India geography reference data is invalid."""


@dataclass(frozen=True)
class GeographyRecord:
    region_id: str
    region_type: str
    name: str
    parent_region_id: str | None
    aliases: tuple[str, ...]
    source_name: str
    source_url: str | None
    source_record_id: str | None
    source_updated_at: str | None
    verification_status: str
    latitude: float | None = None
    longitude: float | None = None
    source_published_date: str | None = None
    retrieved_date: str | None = None
    evidence_class: str | None = None
    location_precision: str | None = None
    caveats: str | None = None
    administrative_status: str | None = None
    effective_from: str | None = None
    effective_to: str | None = None
    district_name_local: str | None = None
    district_short_name: str | None = None
    source_file_name: str | None = None
    source_file_sha256: str | None = None
    source_workbook_name: str | None = None
    source_workbook_sha256: str | None = None

    def as_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["aliases"] = list(self.aliases)
        return result


def normalize_name(value: Any) -> str:
    import re

    value = str(value or "").casefold().replace("&", " and ")
    value = re.sub(r"[^\w\s]", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _official_url(value: str) -> bool:
    parsed = urlparse(value)
    host = (parsed.hostname or "").casefold()
    return (
        parsed.scheme == "https"
        and not parsed.username
        and not parsed.password
        and not parsed.fragment
        and (
            host == "gov.in"
            or host.endswith(".gov.in")
            or host == "nic.in"
            or host.endswith(".nic.in")
        )
    )


def _read_states() -> list[GeographyRecord]:
    if not STATE_DATASET.is_file():
        raise GeographyDataError(f"Official India state reference file is missing: {STATE_DATASET}")
    records: list[GeographyRecord] = []
    with STATE_DATASET.open(encoding="utf-8-sig", newline="") as handle:
        for row_number, row in enumerate(csv.DictReader(handle), start=2):
            aliases = tuple(
                alias.strip() for alias in row.get("aliases", "").split("|") if alias.strip()
            )
            source_url = row.get("source_url", "").strip()
            if (
                not row.get("region_id")
                or not row.get("lgd_code")
                or not row.get("name")
                or row.get("region_type") not in {"STATE", "UNION_TERRITORY"}
                or not _official_url(source_url)
            ):
                raise GeographyDataError(f"Invalid official state reference at row {row_number}.")
            records.append(GeographyRecord(
                region_id=row["region_id"].strip(),
                region_type=row["region_type"].strip(),
                name=row["name"].strip(),
                parent_region_id=None,
                aliases=aliases,
                source_name=row["source_name"].strip(),
                source_url=source_url,
                source_record_id=row["lgd_code"].strip(),
                source_updated_at=None,
                verification_status=OFFICIAL_SOURCE,
                evidence_class="OFFICIAL_ADMINISTRATIVE_GEOGRAPHY",
                location_precision="LGD_STATE_UT_CODE",
                caveats="Canonical administrative identity; no coordinates are inferred.",
            ))
    if (
        len(records) != 36
        or len({record.region_id for record in records}) != len(records)
        or len({record.source_record_id for record in records}) != len(records)
    ):
        raise GeographyDataError("The official state reference must contain 36 unique State/UT codes.")
    return records


def load_lgd_districts(
    path: Path | str | None = None,
    state_records: list[GeographyRecord] | None = None,
) -> list[GeographyRecord]:
    if path is None:
        resolved_path = (
            LGD_DISTRICTS_DATASET
            if LGD_DISTRICTS_DATASET.is_file()
            else LEGACY_LGD_DISTRICTS_DATASET
        )
    else:
        resolved_path = Path(path)
    if not resolved_path.is_file():
        return []
    states = state_records if state_records is not None else _read_states()
    try:
        with resolved_path.open(encoding="utf-8-sig", newline="") as handle:
            headers = set(csv.DictReader(handle).fieldnames or [])
    except (OSError, UnicodeError, csv.Error) as exc:
        raise GeographyDataError(
            f"Could not read current LGD district CSV {resolved_path}: {exc}"
        ) from exc
    normalized_schema = {
        "lgd_district_code", "district_name", "state_lgd_code", "state_name",
        "administrative_status", "effective_from", "effective_to", "source_name",
        "source_url", "retrieved_at", "source_updated_at", "source_record_id",
        "source_row_number", "record_temporality",
    }
    if normalized_schema.issubset(headers):
        from src.regional_intelligence.lgd_district_registry import load_normalized_registry

        return load_normalized_registry(resolved_path, state_records=states)
    states_by_code = {
        record.source_record_id: record
        for record in states
        if record.region_type in {"STATE", "UNION_TERRITORY"}
    }
    required = {
        "state_code", "state_name", "district_code", "district_name",
        "source_url", "retrieved_at_utc",
    }
    records: list[GeographyRecord] = []
    seen_codes: set[tuple[str, str]] = set()
    try:
        if resolved_path.stat().st_size > 5 * 1024 * 1024:
            raise GeographyDataError("The current LGD district CSV exceeds the 5 MB limit.")
        with resolved_path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            headers = reader.fieldnames or []
            if len(headers) != len(set(headers)):
                raise GeographyDataError("The current LGD district CSV has duplicate columns.")
            missing = sorted(required - set(headers))
            if missing:
                raise GeographyDataError(
                    f"The current LGD district CSV is missing columns: {', '.join(missing)}."
                )
            for row_number, row in enumerate(reader, start=2):
                state_code = (row.get("state_code") or "").strip()
                state_name = (row.get("state_name") or "").strip()
                district_code = (row.get("district_code") or "").strip()
                district_name = (row.get("district_name") or "").strip()
                source_url = (row.get("source_url") or "").strip()
                retrieved_date = (row.get("retrieved_at_utc") or "").strip()
                state = states_by_code.get(state_code)
                state_labels = {state.name.casefold(), *(alias.casefold() for alias in state.aliases)} if state else set()
                if (
                    not state_code
                    or not district_code
                    or not district_name
                    or not state_name
                    or not retrieved_date
                    or not _official_url(source_url)
                    or state is None
                    or state_name.casefold() not in state_labels
                ):
                    raise GeographyDataError(
                        f"Invalid state/district codes or source metadata in LGD row {row_number}."
                    )
                try:
                    datetime.fromisoformat(retrieved_date.replace("Z", "+00:00"))
                except ValueError as exc:
                    raise GeographyDataError(
                        f"Invalid LGD retrieval timestamp at row {row_number}."
                    ) from exc
                code_key = (state_code, district_code)
                if code_key in seen_codes:
                    raise GeographyDataError(
                        f"Duplicate LGD state/district code pair at row {row_number}."
                    )
                seen_codes.add(code_key)
                records.append(GeographyRecord(
                    region_id=f"IN:LGD:DISTRICT:{state_code}:{district_code}",
                    region_type="DISTRICT",
                    name=district_name,
                    parent_region_id=state.region_id,
                    aliases=(),
                    source_name="Local Government Directory (LGD)",
                    source_url=source_url,
                    source_record_id=district_code,
                    source_updated_at=None,
                    verification_status=OFFICIAL_SOURCE,
                    source_published_date=None,
                    retrieved_date=retrieved_date,
                    evidence_class="OFFICIAL_ADMINISTRATIVE_GEOGRAPHY",
                    location_precision="LGD_DISTRICT_CODE",
                    caveats="Canonical administrative boundary identity; no coordinates are inferred.",
                ))
    except (OSError, UnicodeError, csv.Error) as exc:
        raise GeographyDataError(
            f"Could not read current LGD district CSV {resolved_path}: {exc}"
        ) from exc
    return records


def _read_extended_records(
    path: Path,
    known_records: dict[str, GeographyRecord],
) -> list[GeographyRecord]:
    try:
        if path.stat().st_size > 5 * 1024 * 1024:
            raise GeographyDataError("The India geography CSV exceeds the 5 MB limit.")
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            required = {
                "region_id", "region_type", "name", "parent_region_id",
                "source_name", "source_url",
            }
            missing = sorted(required - set(reader.fieldnames or []))
            if missing:
                raise GeographyDataError(
                    f"India geography CSV is missing columns: {', '.join(missing)}."
                )
            records: list[GeographyRecord] = []
            seen: set[str] = set()
            for row_number, row in enumerate(reader, start=2):
                region_id = (row.get("region_id") or "").strip()
                region_type = (row.get("region_type") or "").strip().upper()
                name = (row.get("name") or "").strip()
                parent_id = (row.get("parent_region_id") or "").strip() or None
                source_url = (row.get("source_url") or "").strip()
                if (
                    not region_id or region_id in seen or not name
                    or region_type not in GEOGRAPHY_TYPES
                    or region_type in {"STATE", "UNION_TERRITORY"}
                    or not parent_id or not _official_url(source_url)
                    or not (row.get("source_name") or "").strip()
                ):
                    raise GeographyDataError(
                        f"Invalid or duplicate official geography record at row {row_number}."
                    )
                seen.add(region_id)
                latitude_text = (row.get("latitude") or "").strip()
                longitude_text = (row.get("longitude") or "").strip()
                if bool(latitude_text) != bool(longitude_text):
                    raise GeographyDataError(
                        f"Latitude and longitude must both be provided or both omitted (row {row_number})."
                    )
                try:
                    latitude = float(latitude_text) if latitude_text else None
                    longitude = float(longitude_text) if longitude_text else None
                except ValueError as exc:
                    raise GeographyDataError(f"Invalid coordinates at row {row_number}.") from exc
                if latitude is not None and not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                    raise GeographyDataError(f"Coordinates are out of range at row {row_number}.")
                records.append(GeographyRecord(
                    region_id=region_id,
                    region_type=region_type,
                    name=name,
                    parent_region_id=parent_id,
                    aliases=tuple(
                        value.strip()
                        for value in (row.get("aliases") or "").split("|")
                        if value.strip()
                    ),
                    source_name=(row.get("source_name") or "").strip(),
                    source_url=source_url,
                    source_record_id=(row.get("source_record_id") or "").strip() or None,
                    source_updated_at=(row.get("source_updated_at") or "").strip() or None,
                    verification_status=OFFICIAL_SOURCE,
                    latitude=latitude,
                    longitude=longitude,
                    source_published_date=(row.get("source_published_date") or "").strip() or None,
                    retrieved_date=(row.get("retrieved_date") or "").strip() or None,
                    evidence_class=(row.get("evidence_class") or "").strip() or None,
                    location_precision=(row.get("location_precision") or "").strip() or None,
                    caveats=(row.get("caveats") or "").strip() or None,
                ))
    except OSError as exc:
        raise GeographyDataError(f"Could not read India geography CSV {path}: {exc}") from exc

    all_records = {**known_records, **{record.region_id: record for record in records}}
    all_ids = set(all_records)
    for record in records:
        if record.parent_region_id not in all_ids:
            raise GeographyDataError(
                f"Unknown parent region {record.parent_region_id!r} for {record.region_id!r}."
            )
        parent = all_records.get(record.parent_region_id or "")
        parent_type = parent.region_type if parent else "STATE"
        allowed_parents = {
            "DISTRICT": {"STATE", "UNION_TERRITORY"},
            "INDUSTRIAL_CLUSTER": {"STATE", "UNION_TERRITORY", "DISTRICT"},
            "PORT": {"STATE", "UNION_TERRITORY", "DISTRICT"},
            "LOGISTICS_LOCATION": {
                "STATE", "UNION_TERRITORY", "DISTRICT", "INDUSTRIAL_CLUSTER", "PORT",
            },
        }
        if parent_type not in allowed_parents.get(record.region_type, set()):
            raise GeographyDataError(
                f"Invalid parent type {parent_type!r} for {record.region_id!r}."
            )
    return records


def load_india_geography(path: Path | str | None = None) -> list[GeographyRecord]:
    """Load official LGD State/UT records and optional source-attributed geography."""
    records = _read_states()
    districts = load_lgd_districts(state_records=records)
    extended_path = path or os.getenv("SUPPLYBEACON_INDIA_GEOGRAPHY_CSV")
    if not extended_path:
        return records + districts
    resolved_path = Path(extended_path)
    if not resolved_path.is_file():
        raise GeographyDataError(
            f"Configured India geography CSV was not found: {resolved_path}"
        )
    existing_records = {record.region_id: record for record in records + districts}
    extended = _read_extended_records(resolved_path, existing_records)
    existing_ids = set(existing_records)
    duplicate_ids = existing_ids.intersection(record.region_id for record in extended)
    if duplicate_ids:
        raise GeographyDataError(
            f"Extended geography CSV duplicates region IDs: {', '.join(sorted(duplicate_ids))}."
        )
    combined = records + districts + extended
    if len({record.region_id for record in combined}) != len(combined):
        raise GeographyDataError("India geography contains duplicate region IDs.")
    return combined


def geography_summary(records: list[GeographyRecord]) -> dict[str, Any]:
    counts = {
        region_type: sum(record.region_type == region_type for record in records)
        for region_type in sorted(GEOGRAPHY_TYPES)
    }
    return {
        "record_count": len(records),
        "state_count": counts["STATE"],
        "union_territory_count": counts["UNION_TERRITORY"],
        "district_count": counts["DISTRICT"],
        "industrial_cluster_count": counts["INDUSTRIAL_CLUSTER"],
        "port_count": counts["PORT"],
        "logistics_location_count": counts["LOGISTICS_LOCATION"],
        "district_data_status": "AVAILABLE" if counts["DISTRICT"] else "NOT_LOADED",
        "industrial_cluster_data_status": (
            "AVAILABLE" if counts["INDUSTRIAL_CLUSTER"] else "NOT_LOADED"
        ),
        "port_data_status": "AVAILABLE" if counts["PORT"] else "NOT_LOADED",
    }


def graph_logistics_locations(
    graph: Any,
    records: list[GeographyRecord],
) -> list[GeographyRecord]:
    if graph is None:
        return []
    state_by_name = {
        normalize_name(name): record
        for record in records
        if record.region_type in {"STATE", "UNION_TERRITORY"}
        for name in (record.name, *record.aliases)
    }
    results: list[GeographyRecord] = []
    for node_id, attributes in graph.nodes(data=True):
        if attributes.get("node_type") != "Location":
            continue
        city = str(attributes.get("city") or "").strip()
        state = str(attributes.get("state") or "").strip()
        provenance = str(attributes.get("provenance") or attributes.get("source") or "").strip()
        synthetic = attributes.get("synthetic")
        if (
            not city or not state or not provenance
            or synthetic is True or str(synthetic).casefold() == "true"
        ):
            continue
        parent = state_by_name.get(normalize_name(state))
        if parent is None:
            continue
        results.append(GeographyRecord(
            region_id=f"GRAPH:{node_id}",
            region_type="LOGISTICS_LOCATION",
            name=city,
            parent_region_id=parent.region_id,
            aliases=(),
            source_name=provenance,
            source_url=attributes.get("source_url"),
            source_record_id=str(node_id),
            source_updated_at=None,
            verification_status="GRAPH_SOURCE_ATTRIBUTED",
            latitude=None,
            longitude=None,
            evidence_class="SOURCE_ATTRIBUTED_GRAPH_LOCATION",
            location_precision="GRAPH_LOCATION_TEXT",
            caveats="Graph attribution is not independently geocoded.",
        ))
    return results
