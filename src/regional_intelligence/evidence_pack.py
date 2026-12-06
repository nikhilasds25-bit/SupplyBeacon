from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from typing import Any

from src.regional_intelligence.geography import (
    LEGACY_LGD_DISTRICTS_DATASET,
    LGD_DISTRICTS_DATASET,
    GeographyRecord,
    load_india_geography,
    load_lgd_districts,
)
from src.regional_intelligence.lgd_district_registry import registry_status

BASE_DIR = Path(__file__).resolve().parents[2]
PACK_ROOT = BASE_DIR / "data" / "india_evidence_pack"
PACK_DATA = PACK_ROOT / "data"
MAX_CSV_BYTES = 5 * 1024 * 1024

PACK_FILES: dict[str, tuple[int, set[str]]] = {
    "india_ports.csv": (86, {
        "record_id", "port_name_source_exact", "port_class", "status_as_of_source",
        "state_or_ut", "district_name", "location_resolution", "latitude", "longitude",
        "source_name", "source_url", "source_published_date", "retrieved_date",
        "matching_policy", "notes",
    }),
    "india_emc_2_0_projects.csv": (13, {
        "project_id", "project_type", "project_name_source_exact", "state_or_ut",
        "source_location_text", "district_name_source_explicit", "district_resolution_status",
        "approval_date", "approval_status", "operational_status", "source_name",
        "source_url", "source_published_date", "retrieved_date", "evidence_type", "notes",
    }),
    "india_semiconductor_projects_ism.csv": (12, {
        "project_id", "company_or_jv_source_exact", "city_or_location_source_text",
        "state_or_ut", "district_name", "district_resolution_status", "project_type",
        "approval_or_status_note", "operational_status", "supply_chain_role",
        "source_name", "source_url", "source_published_date", "retrieved_date",
        "evidence_type", "matching_policy", "notes",
    }),
    "india_electronics_sez_approvals.csv": (5, {
        "approval_id", "entity_name_source_exact", "notification_date", "state_or_ut",
        "district_name", "facility_location", "location_resolution_status",
        "approval_status", "operational_status", "source_name", "source_url",
        "source_published_date", "retrieved_date", "notes",
    }),
    "district_name_seeds_from_emc.csv": (9, {
        "seed_id", "district_name_source_exact", "state_or_ut", "supporting_project_id",
        "supporting_locality_text", "lgd_district_code", "canonical_lgd_district_name",
        "resolution_status", "source_url", "source_published_date", "notes",
    }),
    "sachet_state_ut_feed_regions.csv": (36, {
        "region_id", "region_name_sachet_exact", "region_type", "lgd_code",
        "code_status", "feed_portal_url", "source_name", "source_published_date",
        "retrieved_date", "notes",
    }),
    "official_disruption_sources.csv": (15, {
        "source_id", "agency", "source_name", "endpoint_or_portal_url",
        "spatial_granularity", "available_evidence_summary", "access_or_matching_caveat",
        "evidence_class", "live_data_included_in_this_pack", "retrieved_date",
        "source_reference_page",
    }),
    "infrastructure_location_registry.csv": (111, {
        "entity_id", "entity_name", "entity_type", "state_or_ut", "district_name",
        "locality_text", "source_url", "source_name", "evidence_status",
        "location_precision", "latitude", "longitude", "do_not_infer_operating_status",
        "notes",
    }),
    "source_catalog.csv": (13, {
        "source_id", "publisher", "title", "published_or_updated", "url",
        "used_for", "limitations",
    }),
}


def _official_https_url(value: str) -> bool:
    from urllib.parse import urlparse

    parsed = urlparse(value)
    host = (parsed.hostname or "").casefold()
    return (
        parsed.scheme == "https"
        and not parsed.username
        and not parsed.password
        and not parsed.fragment
        and (
        host == "gov.in" or host.endswith(".gov.in")
        or host == "nic.in" or host.endswith(".nic.in")
        )
    )


def _safe_https_url(value: str) -> bool:
    from urllib.parse import urlparse

    parsed = urlparse(value)
    return (
        parsed.scheme == "https"
        and bool(parsed.hostname)
        and not parsed.username
        and not parsed.password
        and not parsed.fragment
    )


def _read_manifest(root: Path, errors: list[str]) -> dict[str, Any]:
    path = root / "manifest.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        errors.append(f"manifest.json: {exc}")
        return {}
    if not isinstance(manifest, dict):
        errors.append("manifest.json: expected a JSON object.")
        return {}
    if manifest.get("is_live_alert_snapshot") is not False:
        errors.append("manifest.json: live-alert snapshots are not accepted as this evidence pack.")
    if manifest.get("contains_full_all_india_district_master") is not False:
        errors.append("manifest.json: district-master declaration is inconsistent.")
    return manifest


def _verify_checksums(root: Path, errors: list[str]) -> dict[str, str]:
    path = root / "checksums.sha256"
    expected: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        errors.append(f"checksums.sha256: {exc}")
        return expected
    for line_number, line in enumerate(lines, start=1):
        match = re.fullmatch(r"([0-9a-fA-F]{64})\s+(.+)", line)
        if not match:
            errors.append(f"checksums.sha256 row {line_number}: invalid checksum entry.")
            continue
        relative = PurePosixPath(match.group(2).strip())
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or "\\" in match.group(2)
        ):
            errors.append(f"checksums.sha256 row {line_number}: unsafe source path.")
            continue
        source_path = root.joinpath(*relative.parts)
        if not source_path.resolve().is_relative_to(root.resolve()):
            errors.append(f"checksums.sha256 row {line_number}: source path escapes the pack.")
            continue
        try:
            digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
        except OSError as exc:
            errors.append(f"{relative.as_posix()}: could not verify source checksum: {exc}")
            continue
        expected[relative.as_posix()] = match.group(1).lower()
        if digest != match.group(1).lower():
            errors.append(f"{relative.as_posix()}: source checksum mismatch.")
    return expected


def _read_csv(
    data_root: Path,
    filename: str,
    required_columns: set[str],
    errors: list[str],
) -> list[dict[str, str]]:
    path = data_root / filename
    try:
        if path.stat().st_size > MAX_CSV_BYTES:
            errors.append(f"{filename}: source CSV exceeds the 5 MB limit.")
            return []
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            headers = reader.fieldnames or []
            if len(headers) != len(set(headers)):
                errors.append(f"{filename}: duplicate CSV column names.")
                return []
            missing = sorted(required_columns - set(headers))
            if missing:
                errors.append(f"{filename}: missing columns: {', '.join(missing)}.")
                return []
            return [
                {key: (value or "").strip() for key, value in row.items() if key}
                for row in reader
            ]
    except (OSError, UnicodeError, csv.Error) as exc:
        errors.append(f"{filename}: could not parse source CSV: {exc}")
        return []


def _source_hash(relative_path: str, checksums: dict[str, str]) -> str | None:
    expected = checksums.get(relative_path)
    if expected:
        return expected
    try:
        return hashlib.sha256((PACK_ROOT / relative_path).read_bytes()).hexdigest()
    except OSError:
        return None


def _field_date(row: dict[str, str], *keys: str) -> str | None:
    for key in keys:
        value = row.get(key, "").strip()
        if value:
            return value
    return None


def _provenance(
    row: dict[str, str],
    *,
    source_record_id: str | None,
    evidence_class: str,
    location_precision: str,
    verification_status: str,
    source_name_key: str = "source_name",
    source_url_key: str = "source_url",
    caveat_keys: tuple[str, ...] = ("notes",),
) -> dict[str, Any]:
    caveats = [row[key].strip() for key in caveat_keys if row.get(key, "").strip()]
    return {
        "source_name": row.get(source_name_key) or None,
        "source_url": row.get(source_url_key) or None,
        "source_published_date": _field_date(row, "source_published_date", "published_or_updated"),
        "retrieval_date": _field_date(row, "retrieved_date", "retrieved_at_utc"),
        "source_record_id": source_record_id,
        "evidence_class": evidence_class,
        "location_precision": location_precision or "NOT_PROVIDED",
        "verification_status": verification_status,
        "caveats": caveats,
    }


def _state_indexes(
    records: list[GeographyRecord],
) -> tuple[dict[str, GeographyRecord], dict[str, list[GeographyRecord]]]:
    by_label: dict[str, list[GeographyRecord]] = defaultdict(list)
    by_id = {}
    for record in records:
        if record.region_type not in {"STATE", "UNION_TERRITORY"}:
            continue
        by_id[record.region_id] = record
        for label in (record.name, *record.aliases):
            by_label[label.strip().casefold()].append(record)
    return by_id, by_label


def _resolve_district_candidate(
    *,
    state_or_ut: str,
    district_name: str,
    district_code: str,
    states_by_label: dict[str, list[GeographyRecord]],
    lgd_districts: list[GeographyRecord],
    lgd_master_available: bool,
) -> dict[str, Any]:
    state_matches = states_by_label.get(state_or_ut.strip().casefold(), [])
    if len(state_matches) != 1:
        return {
            "status": "UNRESOLVED_STATE" if not state_matches else "AMBIGUOUS_STATE",
            "region_id": None,
            "canonical_name": None,
            "reason": "The source state/UT label does not map to exactly one existing LGD State/UT record.",
        }
    state = state_matches[0]
    if not lgd_master_available:
        return {
            "status": "LGD_DISTRICT_MASTER_UNAVAILABLE",
            "region_id": None,
            "canonical_name": None,
            "reason": "The current LGD district master is absent; no district identity or code is inferred.",
        }
    if not district_code.strip():
        exact_name_matches = [
            record for record in lgd_districts
            if record.parent_region_id == state.region_id
            and record.name.strip().casefold() == district_name.strip().casefold()
        ]
        if len(exact_name_matches) > 1:
            return {
                "status": "AMBIGUOUS_DISTRICT_NAME",
                "region_id": None,
                "canonical_name": None,
                "reason": "The exact district text matches multiple LGD records; the source has no LGD district code.",
            }
        return {
            "status": "MISSING_LGD_DISTRICT_CODE",
            "region_id": None,
            "canonical_name": None,
            "reason": "The source record has no LGD district code; a name match is diagnostic only and is not promoted to a canonical join.",
        }
    matches = [
        record for record in lgd_districts
        if record.parent_region_id == state.region_id
        and record.source_record_id == district_code.strip()
    ]
    if len(matches) != 1:
        return {
            "status": "AMBIGUOUS_LGD_CODE" if len(matches) > 1 else "LGD_CODE_NOT_FOUND",
            "region_id": None,
            "canonical_name": None,
            "reason": (
                "The exact state/district code pair maps to multiple LGD rows."
                if len(matches) > 1
                else "The exact source state/district code pair is absent from the current LGD master."
            ),
        }
    return {
        "status": "EXACT_LGD_CODE_MATCH",
        "region_id": matches[0].region_id,
        "canonical_name": matches[0].name,
        "reason": "Matched by exact LGD state code and district code.",
    }


def _row_identities(
    rows_by_file: dict[str, list[dict[str, str]]],
    errors: list[str],
) -> None:
    id_fields = {
        "india_ports.csv": "record_id",
        "india_emc_2_0_projects.csv": "project_id",
        "india_semiconductor_projects_ism.csv": "project_id",
        "india_electronics_sez_approvals.csv": "approval_id",
        "district_name_seeds_from_emc.csv": "seed_id",
        "sachet_state_ut_feed_regions.csv": "region_id",
        "official_disruption_sources.csv": "source_id",
        "infrastructure_location_registry.csv": "entity_id",
        "source_catalog.csv": "source_id",
    }
    for filename, id_field in id_fields.items():
        values = [row.get(id_field, "") for row in rows_by_file.get(filename, [])]
        if any(not value for value in values):
            errors.append(f"{filename}: every row must have a non-empty {id_field}.")
        if len(values) != len(set(values)):
            errors.append(f"{filename}: duplicate {id_field} values.")


def _validate_source_provenance(
    rows_by_file: dict[str, list[dict[str, str]]],
    errors: list[str],
) -> None:
    source_fields = {
        "india_ports.csv": ("source_name", "source_url"),
        "india_emc_2_0_projects.csv": ("source_name", "source_url"),
        "india_semiconductor_projects_ism.csv": ("source_name", "source_url"),
        "india_electronics_sez_approvals.csv": ("source_name", "source_url"),
        "district_name_seeds_from_emc.csv": (None, "source_url"),
        "sachet_state_ut_feed_regions.csv": ("source_name", "feed_portal_url"),
        "official_disruption_sources.csv": ("agency", "endpoint_or_portal_url"),
        "infrastructure_location_registry.csv": ("source_name", "source_url"),
    }
    from urllib.parse import urlparse

    for filename, (name_field, url_field) in source_fields.items():
        for index, row in enumerate(rows_by_file.get(filename, []), start=2):
            source_name = row.get(name_field, "").strip() if name_field else "source URL"
            source_url = row.get(url_field, "").strip()
            parsed = urlparse(source_url)
            host = (parsed.hostname or "").casefold()
            if not source_name or not source_url or parsed.scheme != "https" or not host:
                errors.append(
                    f"{filename} row {index}: source attribution must include a name and HTTPS URL."
                )
                continue
            if not (
                host == "gov.in" or host.endswith(".gov.in")
                or host == "nic.in" or host.endswith(".nic.in")
            ):
                errors.append(
                    f"{filename} row {index}: source URL is not an official .gov.in/.nic.in host."
                )
            if parsed.username or parsed.password or parsed.fragment:
                errors.append(f"{filename} row {index}: source URL contains unsafe URL metadata.")
    for index, row in enumerate(rows_by_file.get("official_disruption_sources.csv", []), start=2):
        reference = row.get("source_reference_page", "").strip()
        if reference and not _safe_https_url(reference):
            errors.append(
                f"official_disruption_sources.csv row {index}: reference page must be a safe HTTPS URL."
            )


def build_evidence_pack_dry_run(
    pack_root: Path | str = PACK_ROOT,
    *,
    geography_records: list[GeographyRecord] | None = None,
) -> dict[str, Any]:
    root = Path(pack_root)
    data_root = root / "data"
    errors: list[str] = []
    warnings: list[str] = []
    checksums = _verify_checksums(root, errors)
    manifest = _read_manifest(root, errors)
    rows_by_file = {
        filename: _read_csv(data_root, filename, columns, errors)
        for filename, (_, columns) in PACK_FILES.items()
    }
    declared_counts = manifest.get("record_counts")
    if not isinstance(declared_counts, dict):
        errors.append("manifest.json: record_counts must be an object.")
        declared_counts = {}
    for filename, (expected_count, _) in PACK_FILES.items():
        declared_count = declared_counts.get({
            "india_ports.csv": "ports",
            "india_emc_2_0_projects.csv": "emc_2_0_projects",
            "india_semiconductor_projects_ism.csv": "semiconductor_ism_projects",
            "india_electronics_sez_approvals.csv": "sez_approvals",
            "district_name_seeds_from_emc.csv": "emc_district_seed_names",
            "sachet_state_ut_feed_regions.csv": "sachet_state_ut_regions",
            "official_disruption_sources.csv": "official_disruption_sources",
            "infrastructure_location_registry.csv": "combined_infrastructure_locations",
            "source_catalog.csv": "source_catalog",
        }[filename])
        if declared_count != expected_count:
            errors.append(f"manifest.json: declared count for {filename} is inconsistent.")
        if f"data/{filename}" not in checksums:
            errors.append(f"checksums.sha256: missing checksum for data/{filename}.")
    files = []
    for filename, (expected_count, _) in PACK_FILES.items():
        rows = rows_by_file[filename]
        if len(rows) != expected_count:
            errors.append(
                f"{filename}: found {len(rows)} rows; expected {expected_count}."
            )
        relative_path = f"data/{filename}"
        files.append({
            "path": relative_path,
            "row_count": len(rows),
            "expected_row_count": expected_count,
            "sha256": _source_hash(relative_path, checksums),
            "status": "VALID" if len(rows) == expected_count else "ROW_COUNT_MISMATCH",
        })
    _row_identities(rows_by_file, errors)
    _validate_source_provenance(rows_by_file, errors)

    try:
        records = geography_records if geography_records is not None else load_india_geography()
    except (OSError, ValueError) as exc:
        errors.append(f"Existing geography could not be loaded: {exc}")
        records = []
    states = [r for r in records if r.region_type in {"STATE", "UNION_TERRITORY"}]
    legacy_pack_registry = data_root / "lgd_current" / "india_lgd_districts_current.csv"
    registry_path = (
        LGD_DISTRICTS_DATASET
        if LGD_DISTRICTS_DATASET.is_file()
        else legacy_pack_registry
        if legacy_pack_registry.is_file()
        else LEGACY_LGD_DISTRICTS_DATASET
        if LEGACY_LGD_DISTRICTS_DATASET.is_file()
        else LGD_DISTRICTS_DATASET
    )
    district_master_errors: list[str] = []
    try:
        district_master = load_lgd_districts(registry_path, state_records=states)
        lgd_master_available = bool(district_master)
        if not lgd_master_available:
            warnings.append(
                "No current LGD district master is present; district candidates remain unresolved."
            )
    except ValueError as exc:
        error = f"Current LGD district master: {exc}"
        errors.append(error)
        district_master_errors.append(error)
        district_master = []
        lgd_master_available = False

    _, states_by_label = _state_indexes(states)
    seeds = rows_by_file["district_name_seeds_from_emc.csv"]
    district_registry_report = registry_status(
        district_master,
        states,
        seeds,
        registry_path=registry_path,
    )
    district_registry_report["validation_errors"] = district_master_errors
    if district_master_errors:
        district_registry_report["status"] = "INVALID"
    resolution_by_seed = {
        row["seed_id"]: row
        for row in district_registry_report["candidate_resolutions"]
    }
    seed_results = []
    seed_by_project: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in seeds:
        registry_resolution = resolution_by_seed.get(row.get("seed_id", ""), {})
        resolution = {
            "status": registry_resolution.get(
                "resolution_status",
                "UNRESOLVED_CANDIDATE_NOT_IN_REGISTRY_REPORT",
            ),
            "region_id": registry_resolution.get("region_id"),
            "canonical_name": registry_resolution.get("canonical_name"),
            "state_lgd_code": registry_resolution.get("state_lgd_code"),
            "lgd_district_code": registry_resolution.get("lgd_district_code"),
            "matching_basis": registry_resolution.get("matching_basis"),
            "reason": registry_resolution.get(
                "reason",
                "Candidate is missing from the validated district registry report.",
            ),
        }
        record = {
            "record_id": row.get("seed_id"),
            "source_name": "PIB / Ministry of Electronics and Information Technology",
            "source_record_id": row.get("seed_id"),
            "district_name_source_exact": row.get("district_name_source_exact"),
            "state_or_ut_source_exact": row.get("state_or_ut"),
            "supporting_project_id": row.get("supporting_project_id"),
            "supporting_locality_text": row.get("supporting_locality_text"),
            "resolution": resolution,
            "mapping_provenance": registry_resolution.get("mapping_provenance"),
            "risk_propagation_enabled": False,
            "provenance": _provenance(
                row,
                source_record_id=row.get("seed_id"),
                evidence_class="OFFICIAL_PROJECT_LOCATION_TEXT_CANDIDATE",
                location_precision="DISTRICT_TEXT_EXPLICIT_UNRESOLVED",
                verification_status=resolution["status"],
                source_url_key="source_url",
            ),
        }
        record["provenance"]["source_name"] = record["source_name"]
        seed_results.append(record)
        seed_by_project[row.get("supporting_project_id", "")].append(record)

    state_by_label = {
        label: matches[0]
        for label, matches in states_by_label.items()
        if len(matches) == 1
    }

    def state_region_id(value: str) -> str | None:
        record = state_by_label.get(value.strip().casefold())
        return record.region_id if record else None

    ports_by_status: dict[str, list[dict[str, Any]]] = {
        "operational_major": [],
        "operational_otmp": [],
        "notified_major": [],
        "under_construction": [],
    }
    for row in rows_by_file["india_ports.csv"]:
        status = row.get("status_as_of_source", "")
        status_key = {
            "OPERATIONAL_MAJOR_PORT": "operational_major",
            "OPERATIONAL_OTMP_LISTED": "operational_otmp",
            "NOTIFIED_NOT_IN_12_OPERATIONAL_PORT_LIST": "notified_major",
            "UNDER_CONSTRUCTION_AS_REPORTED": "under_construction",
        }.get(status)
        if status_key is None:
            errors.append(f"india_ports.csv: unsupported port status {status!r}.")
            continue
        if bool(row.get("latitude")) != bool(row.get("longitude")):
            errors.append(f"{row.get('record_id')}: port coordinates must be paired.")
        if row.get("latitude") or row.get("longitude"):
            try:
                latitude = float(row["latitude"])
                longitude = float(row["longitude"])
                if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                    raise ValueError("out of range")
            except ValueError:
                errors.append(f"{row.get('record_id')}: port coordinates are invalid.")
            warnings.append(
                f"{row.get('record_id')}: source pack contains coordinates; inspect their source before use."
            )
        district_resolution = _resolve_district_candidate(
            state_or_ut=row.get("state_or_ut", ""),
            district_name=row.get("district_name", ""),
            district_code="",
            states_by_label=states_by_label,
            lgd_districts=district_master,
            lgd_master_available=lgd_master_available,
        ) if row.get("district_name") else {
            "status": "STATE_ONLY",
            "region_id": None,
            "canonical_name": None,
            "reason": "The source provides state scope only; no district or supplier-site link is created.",
        }
        record = {
            "record_id": row.get("record_id"),
            "record_type": "PORT_REFERENCE",
            "name": row.get("port_name_source_exact"),
            "port_class": row.get("port_class"),
            "status_as_of_source": status,
            "operational": status in {"OPERATIONAL_MAJOR_PORT", "OPERATIONAL_OTMP_LISTED"},
            "state_or_ut": row.get("state_or_ut"),
            "state_region_id": state_region_id(row.get("state_or_ut", "")),
            "district_name_source_exact": row.get("district_name") or None,
            "district_resolution": district_resolution,
            "location_resolution": row.get("location_resolution"),
            "latitude": row.get("latitude") or None,
            "longitude": row.get("longitude") or None,
            "matching_policy": row.get("matching_policy"),
            "risk_propagation_enabled": False,
            "provenance": _provenance(
                row,
                source_record_id=row.get("record_id"),
                evidence_class="OFFICIAL_PORT_STATUS_RECORD",
                location_precision=row.get("location_resolution", ""),
                verification_status="SOURCE_ATTRIBUTED_STATUS_NOT_SITE_VERIFIED",
            ),
        }
        ports_by_status[status_key].append(record)

    emc_records = []
    for row in rows_by_file["india_emc_2_0_projects.csv"]:
        seed_rows = seed_by_project.get(row.get("project_id", ""), [])
        matching_seed_rows = [
            seed for seed in seed_rows
            if seed["district_name_source_exact"].strip().casefold()
            == row.get("district_name_source_explicit", "").strip().casefold()
            and seed["state_or_ut_source_exact"].strip().casefold()
            == row.get("state_or_ut", "").strip().casefold()
        ]
        district_candidate = matching_seed_rows[0]["resolution"] if len(matching_seed_rows) == 1 else {
            "status": "NOT_EXPLICIT" if not row.get("district_name_source_explicit") else "UNRESOLVED_SEED",
            "region_id": None,
            "canonical_name": None,
            "reason": "No unique supporting district seed matches the project's exact state and district text.",
        }
        emc_records.append({
            "record_id": row.get("project_id"),
            "record_type": "EMC_CFC_APPROVED_PROJECT_CANDIDATE",
            "project_type": row.get("project_type"),
            "name": row.get("project_name_source_exact"),
            "state_or_ut": row.get("state_or_ut"),
            "state_region_id": state_region_id(row.get("state_or_ut", "")),
            "district_name_source_exact": row.get("district_name_source_explicit") or None,
            "district_resolution": district_candidate,
            "approval_date": row.get("approval_date") or None,
            "approval_status": row.get("approval_status"),
            "operational_status": row.get("operational_status"),
            "area_acres": row.get("area_acres") or None,
            "project_cost_inr_crore": row.get("project_cost_inr_crore") or None,
            "risk_propagation_enabled": False,
            "provenance": _provenance(
                row,
                source_record_id=row.get("project_id"),
                evidence_class=row.get("evidence_type", "OFFICIAL_GOVERNMENT_PROJECT_APPROVAL_RECORD"),
                location_precision=(
                    "DISTRICT_TEXT_EXPLICIT_UNRESOLVED"
                    if row.get("district_name_source_explicit")
                    else "LOCALITY_OR_STATE_ONLY"
                ),
                verification_status="APPROVAL_REPORTED_OPERATIONAL_STATUS_UNVERIFIED",
            ),
        })

    ism_records = []
    for row in rows_by_file["india_semiconductor_projects_ism.csv"]:
        district_resolution = _resolve_district_candidate(
            state_or_ut=row.get("state_or_ut", ""),
            district_name=row.get("district_name", ""),
            district_code="",
            states_by_label=states_by_label,
            lgd_districts=district_master,
            lgd_master_available=lgd_master_available,
        ) if row.get("district_name") else {
            "status": "DISTRICT_NOT_PROVIDED",
            "region_id": None,
            "canonical_name": None,
            "reason": "The source does not identify a district; city text is not used to infer one.",
        }
        ism_records.append({
            "record_id": row.get("project_id"),
            "record_type": "SEMICONDUCTOR_APPROVED_PROJECT_CANDIDATE",
            "name": row.get("company_or_jv_source_exact"),
            "location_text_source_exact": row.get("city_or_location_source_text"),
            "state_or_ut": row.get("state_or_ut"),
            "state_region_id": state_region_id(row.get("state_or_ut", "")),
            "district_name_source_exact": row.get("district_name") or None,
            "district_resolution": district_resolution,
            "project_type": row.get("project_type"),
            "technology_or_scope": row.get("technology_or_scope"),
            "capacity_source_text": row.get("capacity_source_text"),
            "investment_inr_crore_source_text": row.get("investment_inr_crore_source_text"),
            "approval_status": row.get("approval_or_status_note"),
            "operational_status": row.get("operational_status"),
            "supply_chain_role": row.get("supply_chain_role"),
            "risk_propagation_enabled": False,
            "provenance": _provenance(
                row,
                source_record_id=row.get("project_id"),
                evidence_class=row.get("evidence_type"),
                location_precision="CITY_OR_STATE_ONLY_DISTRICT_NOT_PROVIDED",
                verification_status="APPROVED_PROJECT_NOT_VERIFIED_SUPPLIER_OR_OPERATIONAL_FACILITY",
                caveat_keys=("notes", "matching_policy"),
            ),
        })

    project_identity_index: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for project in [*emc_records, *ism_records]:
        source_name = next(
            row.get("project_name_source_exact") or row.get("company_or_jv_source_exact")
            for row in rows_by_file["india_emc_2_0_projects.csv"] + rows_by_file["india_semiconductor_projects_ism.csv"]
            if row.get("project_id") == project["record_id"]
        )
        project_identity_index[source_name].append(project)

    sez_records = []
    approval_for_relations = []
    for row in rows_by_file["india_electronics_sez_approvals.csv"]:
        exact_projects = project_identity_index.get(row.get("entity_name_source_exact", ""), [])
        sez = {
            "record_id": row.get("approval_id"),
            "record_type": "SEZ_REGULATORY_APPROVAL",
            "name": row.get("entity_name_source_exact"),
            "notification_date": row.get("notification_date"),
            "land_area_hectares": row.get("land_area_hectares") or None,
            "proposed_investment_inr_crore": row.get("proposed_investment_inr_crore") or None,
            "proposed_employment_source_value": row.get("proposed_employment_source_value") or None,
            "operation_type_source_exact": row.get("operation_type_source_exact"),
            "state_or_ut": row.get("state_or_ut") or None,
            "district_name_source_exact": row.get("district_name") or None,
            "location_resolution_status": row.get("location_resolution_status"),
            "approval_status": row.get("approval_status"),
            "operational_status": row.get("operational_status"),
            "exact_project_match_count": len(exact_projects),
            "risk_propagation_enabled": False,
            "provenance": _provenance(
                row,
                source_record_id=row.get("approval_id"),
                evidence_class="REGULATORY_LAND_OR_SEZ_APPROVAL",
                location_precision="NOT_IN_SEZ_ANNEXURE",
                verification_status="APPROVAL_RECORD_NOT_OPERATIONAL_EVIDENCE",
            ),
        }
        sez_records.append(sez)
        if len(exact_projects) == 1:
            approval_for_relations.append({
                "from": row.get("approval_id"),
                "to": exact_projects[0]["record_id"],
                "relationship": "APPROVAL_FOR",
                "source_record_id": row.get("approval_id"),
                "provenance": sez["provenance"],
                "risk_propagation_enabled": False,
            })
        elif len(exact_projects) > 1:
            errors.append(
                f"{row.get('approval_id')}: exact SEZ entity identity is ambiguous across project records."
            )

    alert_sources = []
    for row in rows_by_file["official_disruption_sources.csv"]:
        alert_sources.append({
            "record_id": row.get("source_id"),
            "record_type": "OFFICIAL_ALERT_SOURCE_CATALOG_ENTRY",
            "agency": row.get("agency"),
            "name": row.get("source_name"),
            "endpoint_or_portal_url": row.get("endpoint_or_portal_url"),
            "spatial_granularity": row.get("spatial_granularity"),
            "available_evidence_summary": row.get("available_evidence_summary"),
            "access_or_matching_caveat": row.get("access_or_matching_caveat"),
            "live_data_included_in_this_pack": row.get("live_data_included_in_this_pack"),
            "source_reference_page": (
                row.get("source_reference_page")
                if _safe_https_url(row.get("source_reference_page", ""))
                else None
            ),
            "is_live_alert": False,
            "risk_propagation_enabled": False,
            "provenance": _provenance(
                row,
                source_record_id=row.get("source_id"),
                evidence_class=row.get("evidence_class"),
                location_precision=row.get("spatial_granularity", ""),
                verification_status="OFFICIAL_SOURCE_CATALOG_ONLY_NO_ALERT_RECORD",
                source_url_key="endpoint_or_portal_url",
                caveat_keys=("access_or_matching_caveat",),
            ),
        })

    sachet_regions = []
    for row in rows_by_file["sachet_state_ut_feed_regions.csv"]:
        sachet_regions.append({
            "record_id": row.get("region_id"),
            "record_type": "SACHET_STATE_UT_SCOPE_CANDIDATE",
            "name": row.get("region_name_sachet_exact"),
            "region_type": row.get("region_type"),
            "lgd_code_source": row.get("lgd_code") or None,
            "resolution_status": (
                "UNRESOLVED_MISSING_LGD_STATE_CODE"
                if not row.get("lgd_code")
                else "NOT_LINKED"
            ),
            "resolution_reason": (
                "The pack explicitly contains no LGD code; exact label similarity is not used to invent one."
                if not row.get("lgd_code")
                else "SACHET regions are source-catalog candidates, not alert records."
            ),
            "risk_propagation_enabled": False,
            "provenance": _provenance(
                row,
                source_record_id=row.get("region_id"),
                evidence_class="OFFICIAL_ALERT_FEED_SCOPE_CATALOG",
                location_precision="STATE_UT_LABEL_ONLY",
                verification_status="UNRESOLVED_MISSING_LGD_CODE",
                source_url_key="feed_portal_url",
            ),
        })

    source_catalog = []
    for row in rows_by_file["source_catalog.csv"]:
        url = row.get("url", "")
        if not _safe_https_url(url):
            errors.append(
                f"source_catalog.csv record {row.get('source_id')}: reference URL must be HTTPS without credentials or fragments."
            )
        official = _official_https_url(url)
        source_catalog.append({
            "record_id": row.get("source_id"),
            "record_type": "SOURCE_CATALOG_REFERENCE",
            "publisher": row.get("publisher"),
            "title": row.get("title"),
            "used_for": row.get("used_for"),
            "limitations": row.get("limitations"),
            "risk_propagation_enabled": False,
            "provenance": {
                "source_name": row.get("publisher"),
                "source_url": url if _safe_https_url(url) else None,
                "source_published_date": row.get("published_or_updated") or None,
                "retrieval_date": None,
                "source_record_id": row.get("source_id"),
                "evidence_class": "SOURCE_CATALOG_REFERENCE",
                "location_precision": "NOT_APPLICABLE",
                "verification_status": (
                    "OFFICIAL_SOURCE_REFERENCE" if official
                    else "NON_AUTHORITATIVE_REFERENCE_NOT_USED_FOR_CANONICAL_MAPPING"
                ),
                "caveats": [row.get("limitations")] if row.get("limitations") else [],
            },
        })

    registry = rows_by_file["infrastructure_location_registry.csv"]
    registry_ids = {row.get("entity_id") for row in registry}
    primary_ids = {
        row.get("record_id") for row in rows_by_file["india_ports.csv"]
    } | {
        row.get("project_id") for row in rows_by_file["india_emc_2_0_projects.csv"]
    } | {
        row.get("project_id") for row in rows_by_file["india_semiconductor_projects_ism.csv"]
    }
    if registry_ids != primary_ids:
        errors.append(
            "infrastructure_location_registry.csv: entity IDs do not exactly match the primary port and project records."
        )

    status_counts = Counter(
        row.get("status_as_of_source", "") for row in rows_by_file["india_ports.csv"]
    )
    unresolved_seed_count = sum(
        row["resolution"]["region_id"] is None for row in seed_results
    )
    live_alert_record_count = 0
    validation_status = (
        "INVALID" if errors
        else "VALID_WITH_UNRESOLVED_RECORDS" if warnings or unresolved_seed_count
        else "VALID"
    )
    if not lgd_master_available:
        warnings.append(
            "No LGD district master was bundled. District text, state-only ports, and SACHET labels do not resolve to canonical districts."
        )
        validation_status = "VALID_WITH_UNRESOLVED_RECORDS" if not errors else "INVALID"

    return {
        "pack_name": manifest.get("pack_name", "India evidence pack"),
        "snapshot_date": manifest.get("snapshot_date"),
        "mode": "READ_ONLY_DRY_RUN",
        "validation": {
            "status": validation_status,
            "errors": errors,
            "warnings": warnings,
            "files": files,
            "raw_sources_immutable": True,
            "active_geography_files_modified": False,
        },
        "lgd_district_master": {
            "available": lgd_master_available,
            "record_count": len(district_master),
            "canonical_identity": "EXACT_STATE_CODE_AND_DISTRICT_CODE",
        },
        "district_registry": district_registry_report,
        "summary": {
            "operational_major_ports": status_counts["OPERATIONAL_MAJOR_PORT"],
            "operational_otmp_ports": status_counts["OPERATIONAL_OTMP_LISTED"],
            "notified_major_ports": status_counts["NOTIFIED_NOT_IN_12_OPERATIONAL_PORT_LIST"],
            "under_construction_ports": status_counts["UNDER_CONSTRUCTION_AS_REPORTED"],
            "emc_cfc_approved_candidates": len(emc_records),
            "semiconductor_approved_candidates": len(ism_records),
            "sez_approval_records": len(sez_records),
            "district_name_candidates": len(seed_results),
            "unresolved_district_name_candidates": district_registry_report[
                "unresolved_candidate_count"
            ],
            "verified_district_count": district_registry_report["verified_district_count"],
            "resolved_district_candidates": district_registry_report["resolved_candidate_count"],
            "district_registry_state_coverage": district_registry_report["state_count_with_districts"],
            "sachet_scope_candidates": len(sachet_regions),
            "alert_source_catalog_entries": len(alert_sources),
            "live_alert_records_in_pack": live_alert_record_count,
            "exact_approval_for_relations": len(approval_for_relations),
            "supplier_or_bom_relationships_created": 0,
            "risk_propagation_relationships_created": 0,
        },
        "ports_by_status": ports_by_status,
        "emc_cfc_projects": emc_records,
        "semiconductor_projects": ism_records,
        "sez_approvals": sez_records,
        "approval_for_relations": approval_for_relations,
        "district_name_candidates": seed_results,
        "sachet_scope_candidates": sachet_regions,
        "official_alert_sources": alert_sources,
        "source_catalog": source_catalog,
        "risk_propagation": {
            "enabled": False,
            "reason": "This pack contains source evidence and candidate records, not validated supplier/BOM or disruption relationships.",
        },
    }
