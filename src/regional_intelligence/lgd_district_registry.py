from __future__ import annotations

import argparse
import csv
import hashlib
import json
import posixpath
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

BASE_DIR = Path(__file__).resolve().parents[2]
LGD_ROOT = BASE_DIR / "data" / "india_geography" / "lgd"
RAW_SOURCE_DIR = LGD_ROOT / "raw"
NORMALIZED_DIR = LGD_ROOT / "normalized"
NORMALIZED_REGISTRY = NORMALIZED_DIR / "india_lgd_districts_current.csv"
CANDIDATE_MAPPINGS = NORMALIZED_DIR / "district_candidate_mappings.csv"
PACK_CANDIDATES = (
    BASE_DIR / "data" / "india_evidence_pack" / "data" / "district_name_seeds_from_emc.csv"
)

SOURCE_NAME = "Ministry of Panchayati Raj - Local Government Directory (LGD)"
LGD_HOME_URL = "https://lgdirectory.gov.in/"
LGD_DISTRICT_LIST_URL = "https://lgdirectory.gov.in/globalviewdistrictforcitizen.do"
DATAGOV_CATALOG_URL = "https://data.gov.in/catalog/local-government-directory-lgd"

NORMALIZED_COLUMNS = (
    "lgd_district_code",
    "district_name",
    "district_name_local",
    "district_short_name",
    "state_lgd_code",
    "state_name",
    "administrative_status",
    "effective_from",
    "effective_to",
    "source_name",
    "source_url",
    "retrieved_at",
    "source_updated_at",
    "source_record_id",
    "source_row_number",
    "record_temporality",
    "source_file_name",
    "source_file_sha256",
    "source_workbook_name",
    "source_workbook_sha256",
)
REQUIRED_MAPPING_FIELDS = (
    "lgd_district_code",
    "district_name",
    "state_lgd_code",
    "state_name",
)
CANDIDATE_MAPPING_COLUMNS = (
    "seed_id",
    "state_lgd_code",
    "lgd_district_code",
    "decision",
    "reviewer",
    "reviewed_at",
    "source_reference",
    "review_notes",
)
MAX_SOURCE_BYTES = 20 * 1024 * 1024
DISTRICT_CODE_PATTERN = re.compile(r"^[0-9]+$")
SHA256_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")
XLSX_NAMESPACES = {
    "main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "office_rel": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "package_rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
ACTIVE_STATUSES = {"active", "current", "valid", "in force", "in-force"}
INACTIVE_STATUSES = {
    "abolished", "deleted", "historical", "inactive", "invalidated", "retired", "superseded",
}


def convert_lgd_workbook_to_csv(
    source_path: Path | str,
    destination: Path | str,
    *,
    expected_record_count: int | None = None,
) -> dict[str, Any]:
    source = Path(source_path)
    target = Path(destination)
    if not source.is_file():
        raise ValueError(f"LGD workbook does not exist: {source}")
    if source.stat().st_size > MAX_SOURCE_BYTES:
        raise ValueError(f"LGD workbook exceeds {MAX_SOURCE_BYTES // (1024 * 1024)} MB.")

    try:
        with ZipFile(source) as archive:
            entries = archive.infolist()
            names = [entry.filename for entry in entries]
            if len(names) != len(set(names)):
                raise ValueError("LGD workbook contains duplicate ZIP entry names.")
            if sum(entry.file_size for entry in entries) > 50 * 1024 * 1024:
                raise ValueError("LGD workbook expands beyond the 50 MB safety limit.")
            if any(entry.file_size > 20 * 1024 * 1024 for entry in entries):
                raise ValueError("LGD workbook contains an oversized internal part.")
            required_parts = {"xl/workbook.xml", "xl/_rels/workbook.xml.rels"}
            if not required_parts.issubset(names):
                raise ValueError("LGD workbook is missing its OOXML workbook metadata.")

            def read_xml(part: str) -> ET.Element:
                content = archive.read(part)
                if b"<!DOCTYPE" in content.upper() or b"<!ENTITY" in content.upper():
                    raise ValueError(f"LGD workbook part {part} contains a prohibited XML declaration.")
                try:
                    return ET.fromstring(content)
                except ET.ParseError as exc:
                    raise ValueError(f"LGD workbook part {part} is malformed XML: {exc}") from exc

            workbook_xml = read_xml("xl/workbook.xml")
            relationships_xml = read_xml("xl/_rels/workbook.xml.rels")
            relationships = {}
            for relation in relationships_xml.findall("package_rel:Relationship", XLSX_NAMESPACES):
                if relation.attrib.get("TargetMode", "").casefold() == "external":
                    continue
                relationships[relation.attrib.get("Id", "")] = relation.attrib.get("Target", "")
            sheets = workbook_xml.findall("main:sheets/main:sheet", XLSX_NAMESPACES)
            if len(sheets) != 1:
                raise ValueError(f"Expected one worksheet in the LGD workbook; found {len(sheets)}.")
            sheet = sheets[0]
            if sheet.attrib.get("state", "visible").casefold() != "visible":
                raise ValueError("The LGD workbook worksheet is hidden.")
            relation_id = sheet.attrib.get(
                f"{{{XLSX_NAMESPACES['office_rel']}}}id",
                "",
            )
            target_part = relationships.get(relation_id, "")
            sheet_part = (
                target_part.lstrip("/")
                if target_part.startswith("/")
                else posixpath.normpath(posixpath.join("xl", target_part))
            )
            if not sheet_part.startswith("xl/worksheets/") or sheet_part not in names:
                raise ValueError("LGD workbook worksheet relationship is invalid.")

            shared_strings: list[str] = []
            if "xl/sharedStrings.xml" in names:
                shared_root = read_xml("xl/sharedStrings.xml")
                shared_strings = [
                    "".join(
                        text.text or ""
                        for text in item.findall(".//main:t", XLSX_NAMESPACES)
                    )
                    for item in shared_root.findall("main:si", XLSX_NAMESPACES)
                ]

            def column_number(reference: str) -> int:
                letters = "".join(character for character in reference if character.isalpha())
                if not letters:
                    raise ValueError(f"Invalid cell reference in LGD workbook: {reference!r}.")
                number = 0
                for character in letters.upper():
                    number = number * 26 + ord(character) - ord("A") + 1
                return number

            def cell_value(cell: ET.Element) -> str:
                if cell.find("main:f", XLSX_NAMESPACES) is not None:
                    raise ValueError("Formula cells are not accepted in the LGD source workbook.")
                cell_type = cell.attrib.get("t", "")
                if cell_type == "inlineStr":
                    return "".join(
                        text.text or ""
                        for text in cell.findall(".//main:t", XLSX_NAMESPACES)
                    )
                value = cell.find("main:v", XLSX_NAMESPACES)
                if value is None:
                    return ""
                raw = value.text or ""
                if cell_type == "s":
                    try:
                        return shared_strings[int(raw)]
                    except (ValueError, IndexError) as exc:
                        raise ValueError("LGD workbook contains an invalid shared-string index.") from exc
                if cell_type == "b":
                    return "TRUE" if raw == "1" else "FALSE"
                if cell_type == "e":
                    raise ValueError("LGD workbook contains an error-valued source cell.")
                return raw

            sheet_xml = read_xml(sheet_part)
            row_elements = sheet_xml.findall(".//main:sheetData/main:row", XLSX_NAMESPACES)
            if not row_elements:
                raise ValueError("LGD workbook worksheet is empty.")
            matrix: list[list[str]] = []
            expected_row_number = 1
            for row_element in row_elements:
                row_number = int(row_element.attrib.get("r", "0"))
                if row_number != expected_row_number:
                    raise ValueError(
                        f"LGD workbook has a missing or out-of-order worksheet row at {expected_row_number}."
                    )
                expected_row_number += 1
                cells = row_element.findall("main:c", XLSX_NAMESPACES)
                values_by_column = {
                    column_number(cell.attrib.get("r", "")): cell_value(cell)
                    for cell in cells
                }
                matrix.append([
                    values_by_column.get(column, "")
                    for column in range(1, max(values_by_column, default=0) + 1)
                ])
    except BadZipFile as exc:
        raise ValueError(f"LGD workbook is not a valid XLSX archive: {exc}") from exc
    except OSError as exc:
        raise ValueError(f"Could not read LGD workbook: {exc}") from exc

    headers = matrix[0]
    if not headers or any(not header.strip() for header in headers):
        raise ValueError("LGD workbook header row contains an empty column name.")
    if len(headers) != len(set(headers)):
        raise ValueError("LGD workbook header row contains duplicate column names.")
    expected_headers = {
        "State Code",
        "State Name",
        "District LGD Code",
        "District Name (In English)",
        "District Name (In Local language)",
        "Short Name of District",
    }
    missing = sorted(expected_headers - set(headers))
    if missing:
        raise ValueError(f"LGD workbook is missing required columns: {', '.join(missing)}.")
    data_rows = matrix[1:]
    if any(len(row) > len(headers) for row in data_rows):
        raise ValueError("LGD workbook data row contains cells beyond the header columns.")
    if expected_record_count is not None and len(data_rows) != expected_record_count:
        raise ValueError(
            f"Expected {expected_record_count} LGD district rows; found {len(data_rows)}."
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("x", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(headers)
            for row in data_rows:
                writer.writerow(row + [""] * (len(headers) - len(row)))
    except FileExistsError as exc:
        raise ValueError(f"Refusing to overwrite converted source CSV {target}.") from exc
    except OSError as exc:
        raise ValueError(f"Could not write converted source CSV {target}: {exc}") from exc

    return {
        "status": "CONVERTED",
        "source_workbook": source.name,
        "source_workbook_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "worksheet": sheet.attrib.get("name"),
        "source_columns": headers,
        "record_count": len(data_rows),
        "csv_path": str(target),
        "csv_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
    }


def _official_https_url(value: str) -> bool:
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


def _states(state_records: list[Any] | None = None) -> list[Any]:
    if state_records is not None:
        return state_records
    from src.regional_intelligence.geography import _read_states

    return _read_states()


def _state_index(state_records: list[Any]) -> tuple[dict[str, Any], dict[str, list[Any]]]:
    by_code: dict[str, Any] = {}
    by_label: dict[str, list[Any]] = {}
    for record in state_records:
        if record.region_type not in {"STATE", "UNION_TERRITORY"}:
            continue
        if record.source_record_id:
            by_code[record.source_record_id] = record
        for label in (record.name, *record.aliases):
            by_label.setdefault(label.strip().casefold(), []).append(record)
    return by_code, by_label


def _parse_iso_date(value: str, field: str, errors: list[str], row_number: int) -> date | None:
    value = value.strip()
    if not value:
        return None
    try:
        if "T" not in value and " " not in value:
            return date.fromisoformat(value)
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("timezone required")
        return parsed.date()
    except ValueError:
        errors.append(f"row {row_number}: {field} must be an ISO date or timezone-aware ISO timestamp.")
        return None


def _parse_timestamp(value: str, field: str, errors: list[str], row_number: int) -> datetime | None:
    value = value.strip()
    if not value:
        errors.append(f"row {row_number}: {field} is required.")
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("timezone required")
        return parsed.astimezone(timezone.utc)
    except ValueError:
        errors.append(f"row {row_number}: {field} must be a timezone-aware ISO timestamp.")
        return None


def _temporality(
    administrative_status: str,
    effective_from: str,
    effective_to: str,
    retrieved_at: datetime | None,
    scope: str,
    errors: list[str],
    row_number: int,
) -> str:
    start = _parse_iso_date(effective_from, "effective_from", errors, row_number)
    end = _parse_iso_date(effective_to, "effective_to", errors, row_number)
    as_of = retrieved_at.date() if retrieved_at else None
    if start and as_of and start > as_of:
        return "NOT_YET_EFFECTIVE"
    if end and as_of and end <= as_of:
        return "HISTORICAL"
    status = administrative_status.strip().casefold()
    if status in INACTIVE_STATUSES:
        return "HISTORICAL"
    if status in ACTIVE_STATUSES:
        return "CURRENT"
    if scope == "current":
        return "CURRENT"
    if scope == "historical":
        return "HISTORICAL"
    return "UNRESOLVED_TEMPORAL_STATUS"


def _candidate_district_name_key(value: str) -> str:
    return re.sub(r"\s+district$", "", value.strip(), flags=re.IGNORECASE).strip().casefold()


def _read_csv(path: Path) -> tuple[list[dict[str, str]], list[str]]:
    errors: list[str] = []
    try:
        if path.stat().st_size > MAX_SOURCE_BYTES:
            return [], [f"Source CSV exceeds {MAX_SOURCE_BYTES // (1024 * 1024)} MB."]
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            headers = reader.fieldnames or []
            if not headers:
                return [], ["Source CSV has no header row."]
            if len(headers) != len(set(headers)):
                return [], ["Source CSV contains duplicate header names."]
            rows = []
            for row_number, row in enumerate(reader, start=2):
                if None in row:
                    errors.append(f"row {row_number}: source CSV has more values than header columns.")
                if any(value is None for key, value in row.items() if key is not None):
                    errors.append(f"row {row_number}: source CSV has fewer values than header columns.")
                rows.append({
                    key: (value or "").strip()
                    for key, value in row.items()
                    if key is not None
                })
            return rows, errors
    except (OSError, UnicodeError, csv.Error) as exc:
        return [], [f"Could not read source CSV: {exc}"]


def _validate_normalized_rows(
    rows: list[dict[str, str]],
    state_records: list[Any],
    *,
    allow_historical: bool = False,
) -> tuple[list[str], list[dict[str, Any]]]:
    errors: list[str] = []
    warnings: list[dict[str, Any]] = []
    states_by_code, states_by_label = _state_index(state_records)
    seen_current_codes: dict[str, int] = {}
    seen_rows: set[tuple[str, ...]] = set()
    names_by_code: dict[str, set[str]] = {}
    for index, row in enumerate(rows, start=2):
        code = row.get("lgd_district_code", "").strip()
        district_name = row.get("district_name", "").strip()
        state_code = row.get("state_lgd_code", "").strip()
        state_name = row.get("state_name", "").strip()
        temporality = row.get("record_temporality", "").strip()
        if not code or not district_name or not state_code or not state_name:
            errors.append(f"row {index}: district code, name, state code, and state name are required.")
            continue
        if (
            not DISTRICT_CODE_PATTERN.fullmatch(code)
            or not any(character != "0" for character in code)
        ):
            errors.append(f"row {index}: invalid LGD district code {code!r}.")
        state = states_by_code.get(state_code)
        if state is None:
            errors.append(f"row {index}: LGD state code {state_code!r} is not in states_uts.csv.")
        else:
            valid_names = {state.name.casefold(), *(alias.casefold() for alias in state.aliases)}
            if state_name.casefold() not in valid_names:
                errors.append(
                    f"row {index}: state name {state_name!r} does not match LGD state code {state_code!r}."
                )
        if temporality != "CURRENT" and not (
            allow_historical and temporality == "HISTORICAL"
        ):
            errors.append(f"row {index}: only CURRENT records may be promoted to the active registry.")
        if not row.get("source_name", "").strip() or not _official_https_url(row.get("source_url", "").strip()):
            errors.append(f"row {index}: official source name and HTTPS source URL are required.")
        if row.get("source_file_name") and not row.get("source_file_sha256"):
            errors.append(f"row {index}: source file name is present without its SHA-256 digest.")
        if row.get("source_file_sha256") and not SHA256_PATTERN.fullmatch(
            row["source_file_sha256"].strip()
        ):
            errors.append(f"row {index}: source file SHA-256 digest is invalid.")
        workbook_name = row.get("source_workbook_name", "").strip()
        workbook_hash = row.get("source_workbook_sha256", "").strip()
        if bool(workbook_name) != bool(workbook_hash):
            errors.append(f"row {index}: source workbook name and SHA-256 digest must be supplied together.")
        if workbook_hash and not SHA256_PATTERN.fullmatch(workbook_hash):
            errors.append(f"row {index}: source workbook SHA-256 digest is invalid.")
        if not row.get("source_record_id", "").strip():
            warnings.append({
                "row_number": index,
                "status": "MISSING_SOURCE_RECORD_ID",
                "reason": "The source record has no separate ID; the LGD district code remains its canonical identity.",
            })
        _parse_timestamp(row.get("retrieved_at", ""), "retrieved_at", errors, index)
        _parse_iso_date(row.get("effective_from", ""), "effective_from", errors, index)
        _parse_iso_date(row.get("effective_to", ""), "effective_to", errors, index)
        if row.get("source_updated_at", "").strip():
            _parse_timestamp(row["source_updated_at"], "source_updated_at", errors, index)
        names_by_code.setdefault(code, set()).add(district_name)
        if temporality == "CURRENT":
            if code in seen_current_codes:
                errors.append(
                    f"row {index}: duplicate current LGD district code {code!r} "
                    f"(first seen at row {seen_current_codes[code]})."
                )
            else:
                seen_current_codes[code] = index
        identity = tuple(row.get(field, "").strip() for field in NORMALIZED_COLUMNS)
        if identity in seen_rows:
            errors.append(f"row {index}: duplicate normalized district record.")
        seen_rows.add(identity)
    name_changes = [
        {"lgd_district_code": code, "names": sorted(names)}
        for code, names in sorted(names_by_code.items())
        if len(names) > 1
    ]
    for change in name_changes:
        warnings.append({
            "status": "DISTRICT_NAME_CHANGED_BY_CODE",
            "lgd_district_code": change["lgd_district_code"],
            "names": change["names"],
            "reason": "The source contains multiple names for this LGD code; historical records require review and are not promoted.",
        })
    return errors, warnings


def dry_run_source_import(
    source_path: Path | str,
    column_mapping: dict[str, str],
    *,
    source_url: str,
    retrieved_at: str,
    source_updated_at: str = "",
    source_name: str = SOURCE_NAME,
    scope: str = "current",
    expected_row_count: int | None = None,
    source_workbook_name: str = "",
    source_workbook_sha256: str = "",
    state_records: list[Any] | None = None,
) -> dict[str, Any]:
    path = Path(source_path)
    errors: list[str] = []
    warnings: list[dict[str, Any]] = []
    if scope not in {"current", "historical"}:
        errors.append("scope must be either 'current' or 'historical'.")
    if not source_name.strip():
        errors.append("source_name is required.")
    if not _official_https_url(source_url):
        errors.append("source_url must be an official HTTPS .gov.in or .nic.in URL.")
    if source_updated_at:
        _parse_timestamp(source_updated_at, "source_updated_at", errors, 0)
    retrieval_timestamp = _parse_timestamp(retrieved_at, "retrieved_at", errors, 0)
    if expected_row_count is not None and expected_row_count < 1:
        errors.append("expected_row_count must be a positive integer.")
    if source_workbook_name and not source_workbook_sha256:
        errors.append("source_workbook_sha256 is required when source_workbook_name is supplied.")
    if source_workbook_sha256 and not SHA256_PATTERN.fullmatch(source_workbook_sha256):
        errors.append("source_workbook_sha256 must be a 64-character hexadecimal digest.")
    raw_rows, read_errors = _read_csv(path)
    errors.extend(read_errors)
    try:
        source_hash = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    except OSError:
        source_hash = None

    missing_mappings = sorted(
        field for field in REQUIRED_MAPPING_FIELDS
        if not column_mapping.get(field, "").strip()
    )
    if missing_mappings:
        errors.append(f"Required source-column mappings are missing: {', '.join(missing_mappings)}.")
    if expected_row_count is not None and len(raw_rows) != expected_row_count:
        errors.append(
            f"Expected {expected_row_count} source rows; found {len(raw_rows)}."
        )
    headers = set(raw_rows[0]) if raw_rows else set()
    for target, source_header in column_mapping.items():
        if source_header and source_header not in headers:
            errors.append(f"Column mapping for {target!r} names missing source header {source_header!r}.")

    states = _states(state_records)
    states_by_code, states_by_label = _state_index(states)
    normalized_rows: list[dict[str, str]] = []
    for row_number, raw in enumerate(raw_rows, start=2):
        values = {
            target: raw.get(source_header, "").strip() if source_header else ""
            for target, source_header in column_mapping.items()
        }
        code = values.get("lgd_district_code", "")
        district_name = values.get("district_name", "")
        state_code = values.get("state_lgd_code", "")
        state_name = values.get("state_name", "")
        if not code or not district_name or not state_code or not state_name:
            errors.append(
                f"row {row_number}: district code, district name, state code, and state name are mandatory."
            )
        if code and (
            not DISTRICT_CODE_PATTERN.fullmatch(code)
            or not any(character != "0" for character in code)
        ):
            errors.append(f"row {row_number}: invalid LGD district code {code!r}.")
        state = states_by_code.get(state_code)
        if not state:
            errors.append(f"row {row_number}: LGD state code {state_code!r} is not in states_uts.csv.")
        else:
            valid_state_names = {
                state.name.casefold(), *(alias.casefold() for alias in state.aliases)
            }
            comparable_state_name = re.sub(
                r"\s*\((?:State|UT)\)\s*$",
                "",
                state_name,
                flags=re.IGNORECASE,
            ).strip()
            if comparable_state_name.casefold() not in valid_state_names:
                errors.append(
                    f"row {row_number}: state name {state_name!r} does not match state code {state_code!r}."
                )
        effective_from = values.get("effective_from", "")
        effective_to = values.get("effective_to", "")
        temporality = _temporality(
            values.get("administrative_status", ""),
            effective_from,
            effective_to,
            retrieval_timestamp,
            scope,
            errors,
            row_number,
        )
        normalized_rows.append({
            "lgd_district_code": code,
            "district_name": district_name,
            "district_name_local": values.get("district_name_local", ""),
            "district_short_name": values.get("district_short_name", ""),
            "state_lgd_code": state_code,
            "state_name": state.name if state else state_name,
            "administrative_status": values.get("administrative_status", ""),
            "effective_from": effective_from,
            "effective_to": effective_to,
            "source_name": source_name.strip(),
            "source_url": source_url.strip(),
            "retrieved_at": retrieved_at.strip(),
            "source_updated_at": source_updated_at.strip(),
            "source_record_id": values.get("source_record_id", ""),
            "source_row_number": str(row_number),
            "record_temporality": temporality,
            "source_file_name": path.name,
            "source_file_sha256": source_hash or "",
            "source_workbook_name": source_workbook_name,
            "source_workbook_sha256": source_workbook_sha256.lower(),
        })
    row_errors, row_warnings = _validate_normalized_rows(
        normalized_rows,
        states,
        allow_historical=True,
    )
    errors.extend(row_errors)
    warnings.extend(row_warnings)
    current_count = sum(row["record_temporality"] == "CURRENT" for row in normalized_rows)
    historical_count = sum(row["record_temporality"] == "HISTORICAL" for row in normalized_rows)
    unresolved_count = sum(
        row["record_temporality"] not in {"CURRENT", "HISTORICAL"}
        for row in normalized_rows
    )
    status = (
        "INVALID"
        if errors
        else "VALID_WITH_HISTORICAL_AND_UNRESOLVED_ROWS"
        if historical_count and unresolved_count
        else "VALID_WITH_HISTORICAL_ROWS"
        if historical_count
        else "VALID_WITH_UNRESOLVED_ROWS"
        if unresolved_count
        else "VALID"
    )
    return {
        "status": status,
        "source_name": source_name,
        "source_url": source_url,
        "source_file": str(path),
        "source_file_sha256": source_hash,
        "source_workbook_name": source_workbook_name or None,
        "source_workbook_sha256": source_workbook_sha256.lower() or None,
        "source_updated_at": source_updated_at or None,
        "retrieved_at": retrieved_at,
        "scope": scope,
        "row_count": len(normalized_rows),
        "current_record_count": current_count,
        "historical_record_count": historical_count,
        "unresolved_record_count": unresolved_count,
        "expected_row_count": expected_row_count,
        "promotable": (
            not errors
            and unresolved_count == 0
            and scope == "current"
            and current_count > 0
        ),
        "errors": errors,
        "warnings": warnings,
        "normalized_rows": normalized_rows,
    }


def promote_validated_registry(report: dict[str, Any], destination: Path | str = NORMALIZED_REGISTRY) -> Path:
    if not report.get("promotable"):
        raise ValueError("Registry dry run is not promotable; resolve validation errors first.")
    current_rows = [
        row for row in report["normalized_rows"]
        if row.get("record_temporality") == "CURRENT"
    ]
    errors, _ = _validate_normalized_rows(current_rows, _states())
    if errors or not current_rows or report.get("scope") != "current":
        raise ValueError(
            "Registry rows failed promotion-time validation; run a new dry run and review the errors."
        )
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("x", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=NORMALIZED_COLUMNS)
            writer.writeheader()
            writer.writerows(current_rows)
    except FileExistsError as exc:
        raise ValueError(
            f"Refusing to overwrite existing registry {target}; archive it before promoting a new snapshot."
        ) from exc
    except OSError as exc:
        raise ValueError(f"Could not write normalized registry {target}: {exc}") from exc
    return target


def load_normalized_registry(
    path: Path | str = NORMALIZED_REGISTRY,
    *,
    state_records: list[Any] | None = None,
) -> list[Any]:
    from src.regional_intelligence.geography import (
        GeographyDataError,
        GeographyRecord,
        _read_states,
    )

    source = Path(path)
    if not source.is_file():
        return []
    states = state_records if state_records is not None else _read_states()
    rows, read_errors = _read_csv(source)
    if read_errors:
        raise GeographyDataError("; ".join(read_errors))
    missing = sorted(set(NORMALIZED_COLUMNS) - set(rows[0] if rows else []))
    if missing:
        raise GeographyDataError(
            f"Normalized LGD registry is missing columns: {', '.join(missing)}."
        )
    errors, _ = _validate_normalized_rows(rows, states)
    if errors:
        raise GeographyDataError("; ".join(errors))
    states_by_code, _ = _state_index(states)
    return [
        GeographyRecord(
            region_id=f"IN:LGD:DISTRICT:{row['state_lgd_code']}:{row['lgd_district_code']}",
            region_type="DISTRICT",
            name=row["district_name"],
            parent_region_id=states_by_code[row["state_lgd_code"]].region_id,
            aliases=(),
            source_name=row["source_name"],
            source_url=row["source_url"],
            source_record_id=row["lgd_district_code"],
            source_updated_at=row["source_updated_at"] or None,
            verification_status="OFFICIAL_SOURCE",
            source_published_date=None,
            retrieved_date=row["retrieved_at"],
            evidence_class="OFFICIAL_ADMINISTRATIVE_GEOGRAPHY",
            location_precision="LGD_DISTRICT_CODE",
            caveats=(
                f"Administrative status: {row['administrative_status'] or 'not supplied'}; "
                "district identity is based on the exact LGD code."
            ),
            administrative_status=row["administrative_status"] or None,
            effective_from=row["effective_from"] or None,
            effective_to=row["effective_to"] or None,
            district_name_local=row.get("district_name_local") or None,
            district_short_name=row.get("district_short_name") or None,
            source_file_name=row.get("source_file_name") or None,
            source_file_sha256=row.get("source_file_sha256") or None,
            source_workbook_name=row.get("source_workbook_name") or None,
            source_workbook_sha256=row.get("source_workbook_sha256") or None,
        )
        for row in rows
    ]


def resolve_seed_candidates(
    seeds: list[dict[str, str]],
    district_records: list[Any],
    state_records: list[Any],
    mappings_path: Path | str = CANDIDATE_MAPPINGS,
) -> dict[str, Any]:
    mapping_file = Path(mappings_path)
    mapping_errors: list[str] = []
    mapping_rows: list[dict[str, str]] = []
    if mapping_file.is_file():
        mapping_rows, mapping_errors = _read_csv(mapping_file)
        if not mapping_errors:
            if mapping_rows:
                mapping_headers = set(mapping_rows[0])
            else:
                try:
                    with mapping_file.open(encoding="utf-8-sig", newline="") as handle:
                        mapping_headers = set(csv.DictReader(handle).fieldnames or [])
                except (OSError, UnicodeError, csv.Error):
                    mapping_headers = set()
            missing = sorted(set(CANDIDATE_MAPPING_COLUMNS) - mapping_headers)
            if missing:
                mapping_errors.append(
                    f"Candidate mapping file is missing columns: {', '.join(missing)}."
                )
    mappings_by_seed: dict[str, list[dict[str, str]]] = {}
    for mapping in mapping_rows:
        mappings_by_seed.setdefault(mapping.get("seed_id", ""), []).append(mapping)
    seed_ids = {seed.get("seed_id", "") for seed in seeds}
    for seed_id in sorted(set(mappings_by_seed) - seed_ids):
        mapping_errors.append(
            f"Candidate mapping references unknown evidence-pack seed {seed_id!r}."
        )
    for seed_id, candidates in mappings_by_seed.items():
        if len(candidates) > 1:
            mapping_errors.append(
                f"Candidate mapping has multiple rows for seed {seed_id!r}."
            )
        for mapping in candidates:
            if not mapping.get("seed_id", "").strip():
                mapping_errors.append("Candidate mapping row is missing seed_id.")
            if mapping.get("decision", "").strip().upper() == "APPROVED" and (
                not mapping.get("state_lgd_code", "").strip()
                or not mapping.get("lgd_district_code", "").strip()
                or not mapping.get("reviewer", "").strip()
                or not mapping.get("reviewed_at", "").strip()
                or not _official_https_url(mapping.get("source_reference", "").strip())
            ):
                mapping_errors.append(
                    f"Approved candidate mapping for {seed_id!r} is missing exact codes or review provenance."
                )

    states_by_code, states_by_label = _state_index(state_records)
    districts_by_code: dict[str, list[Any]] = {}
    districts_by_state_name: dict[tuple[str, str], list[Any]] = {}
    for district in district_records:
        districts_by_code.setdefault(district.source_record_id or "", []).append(district)
        parent = next(
            (
                state for state in state_records
                if state.region_id == district.parent_region_id
            ),
            None,
        )
        if parent:
            key = (
                parent.source_record_id or "",
                _candidate_district_name_key(district.name),
            )
            districts_by_state_name.setdefault(key, []).append(district)

    results = []
    for seed in seeds:
        seed_id = seed.get("seed_id", "")
        label = seed.get("district_name_source_exact", "")
        state_label = seed.get("state_or_ut", "")
        state_matches = states_by_label.get(state_label.strip().casefold(), [])
        state = state_matches[0] if len(state_matches) == 1 else None
        base = {
            "seed_id": seed_id,
            "district_name_source_exact": label,
            "state_or_ut_source_exact": state_label,
            "state_lgd_code": state.source_record_id if state else None,
            "supporting_project_id": seed.get("supporting_project_id"),
            "source_url": seed.get("source_url"),
            "source_published_date": seed.get("source_published_date"),
            "resolution_status": "UNRESOLVED_NO_VALIDATED_REGISTRY",
            "lgd_district_code": None,
            "canonical_name": None,
            "region_id": None,
            "reason": "No validated current LGD district registry is available.",
            "provenance": {
                "source_name": seed.get("source_name") or "PIB / Ministry of Electronics and Information Technology",
                "source_url": seed.get("source_url"),
                "source_record_id": seed_id,
                "evidence_class": "OFFICIAL_PROJECT_LOCATION_TEXT_CANDIDATE",
                "verification_status": "UNRESOLVED",
                "risk_propagation_enabled": False,
            },
        }
        if district_records:
            if not state:
                base["resolution_status"] = (
                    "UNRESOLVED_STATE" if not state_matches else "MANUAL_REVIEW_REQUIRED_AMBIGUOUS_STATE"
                )
                base["reason"] = "Source State/UT text does not map to exactly one LGD State/UT record."
            else:
                source_code = seed.get("lgd_district_code", "").strip()
                if source_code:
                    direct_matches = [
                        record for record in districts_by_code.get(source_code, [])
                        if record.parent_region_id == state.region_id
                    ]
                    source_canonical_name = seed.get("canonical_lgd_district_name", "").strip()
                    if (
                        len(direct_matches) == 1
                        and (
                            not source_canonical_name
                            or source_canonical_name.casefold()
                            == direct_matches[0].name.strip().casefold()
                        )
                    ):
                        direct = direct_matches[0]
                        base.update({
                            "resolution_status": "RESOLVED_EXACT_SOURCE_CODE",
                            "lgd_district_code": direct.source_record_id,
                            "canonical_name": direct.name,
                            "region_id": direct.region_id,
                            "reason": "The source candidate supplies an exact LGD state/district code pair.",
                        })
                    elif direct_matches:
                        base["resolution_status"] = "UNRESOLVED_LGD_CODE_NAME_CONFLICT"
                        base["reason"] = "The source LGD code does not agree with its canonical district name."
                    else:
                        base["resolution_status"] = "UNRESOLVED_LGD_CODE_NOT_FOUND"
                        base["reason"] = "The exact source state/district code pair is absent from the current registry."
                    results.append(base)
                    continue
                exact_name_matches = districts_by_state_name.get(
                    (state.source_record_id or "", _candidate_district_name_key(label)),
                    [],
                )
                if len(exact_name_matches) > 1:
                    base["resolution_status"] = "MANUAL_REVIEW_REQUIRED_AMBIGUOUS_NAME"
                    base["reason"] = "Multiple current LGD records have this exact name in the source State/UT."
                    base["suggested_lgd_district_codes"] = sorted(
                        item.source_record_id for item in exact_name_matches if item.source_record_id
                    )
                elif len(exact_name_matches) == 1:
                    candidate_source_url = seed.get("source_url", "").strip()
                    if (
                        seed.get("supporting_project_id", "").strip()
                        and _official_https_url(candidate_source_url)
                    ):
                        matched = exact_name_matches[0]
                        name_match_type = (
                            "EXACT"
                            if label.strip().casefold() == matched.name.strip().casefold()
                            else "TRAILING_DISTRICT_DESCRIPTOR_REMOVED"
                        )
                        base.update({
                            "resolution_status": "RESOLVED_EXACT_NAME_AND_STATE_CODE",
                            "lgd_district_code": matched.source_record_id,
                            "canonical_name": matched.name,
                            "region_id": matched.region_id,
                            "reason": (
                                "The official source candidate and LGD record have a unique exact district-name "
                                "match within the exact State LGD code; the district code is taken from the registry."
                            ),
                            "matching_basis": {
                                "state_lgd_code": state.source_record_id,
                                "district_name_match": name_match_type,
                                "district_lgd_code_source": "CURRENT_VALIDATED_LGD_REGISTRY",
                            },
                            "mapping_provenance": {
                                "source_name": matched.source_name,
                                "source_url": matched.source_url,
                                "source_record_id": matched.source_record_id,
                                "source_file_name": matched.source_file_name,
                                "source_file_sha256": matched.source_file_sha256,
                                "source_workbook_name": matched.source_workbook_name,
                                "source_workbook_sha256": matched.source_workbook_sha256,
                                "candidate_source_url": candidate_source_url,
                            },
                        })
                    else:
                        base["resolution_status"] = "UNRESOLVED_CODE_REVIEW_REQUIRED"
                        base["reason"] = (
                            "A unique exact name is only a suggestion without the source project identifier "
                            "and official source reference required for a state-code-qualified mapping."
                        )
                        base["suggested_lgd_district_code"] = exact_name_matches[0].source_record_id
                else:
                    base["resolution_status"] = "UNRESOLVED_NAME_VARIANT_REQUIRES_REVIEW"
                    base["reason"] = "No exact State/UT and district-name match; a changed-name mapping needs manual evidence."
        candidate_mappings = mappings_by_seed.get(seed_id, [])
        if len(candidate_mappings) > 1:
            base["resolution_status"] = "MANUAL_REVIEW_REQUIRED_DUPLICATE_MAPPING"
            base["reason"] = "More than one mapping row exists for this source candidate."
        elif len(candidate_mappings) == 1 and district_records:
            mapping = candidate_mappings[0]
            decision = mapping.get("decision", "").strip().upper()
            state_code = mapping.get("state_lgd_code", "").strip()
            district_code = mapping.get("lgd_district_code", "").strip()
            if decision != "APPROVED":
                base["resolution_status"] = f"UNRESOLVED_MAPPING_{decision or 'DECISION_MISSING'}"
                base["reason"] = "Only manually reviewed APPROVED mappings can resolve a candidate."
            elif not state or state_code != state.source_record_id:
                base["resolution_status"] = "UNRESOLVED_MAPPING_STATE_MISMATCH"
                base["reason"] = "Mapping State LGD code does not exactly match the source candidate State/UT."
            else:
                matches = [
                    record for record in districts_by_code.get(district_code, [])
                    if record.parent_region_id == state.region_id
                ]
                reviewed_at = mapping.get("reviewed_at", "").strip()
                review_errors: list[str] = []
                _parse_timestamp(reviewed_at, "reviewed_at", review_errors, 0)
                source_reference = mapping.get("source_reference", "").strip()
                if (
                    not mapping.get("reviewer", "").strip()
                    or not reviewed_at
                    or not _official_https_url(source_reference)
                    or review_errors
                ):
                    base["resolution_status"] = "UNRESOLVED_MAPPING_PROVENANCE_INCOMPLETE"
                    base["reason"] = "Approved mappings require reviewer, timezone-aware review time, and official source reference."
                elif len(matches) != 1:
                    base["resolution_status"] = (
                        "MANUAL_REVIEW_REQUIRED_AMBIGUOUS_CODE"
                        if len(matches) > 1
                        else "UNRESOLVED_LGD_CODE_NOT_FOUND"
                    )
                    base["reason"] = "The exact state/district code pair does not identify exactly one current LGD record."
                else:
                    canonical = matches[0]
                    name_is_exact = canonical.name.strip().casefold() == label.strip().casefold()
                    if not name_is_exact and not mapping.get("review_notes", "").strip():
                        base["resolution_status"] = "UNRESOLVED_NAME_VARIANT_NEEDS_EVIDENCE"
                        base["reason"] = "A changed district name requires a reviewer note explaining the source-backed mapping."
                    else:
                        base.update({
                            "resolution_status": (
                                "RESOLVED_EXACT_CODE_AND_NAME"
                                if name_is_exact
                                else "RESOLVED_REVIEWED_NAME_VARIANT"
                            ),
                            "lgd_district_code": canonical.source_record_id,
                            "canonical_name": canonical.name,
                            "region_id": canonical.region_id,
                            "reason": "Mapped by manually reviewed exact state and district LGD codes.",
                            "mapping_provenance": {
                                "source_name": SOURCE_NAME,
                                "source_url": source_reference,
                                "source_record_id": canonical.source_record_id,
                                "reviewer": mapping["reviewer"].strip(),
                                "reviewed_at": reviewed_at,
                                "review_notes": mapping.get("review_notes", "").strip() or None,
                            },
                        })
        results.append(base)
    return {
        "resolved_count": sum(row["region_id"] is not None for row in results),
        "unresolved_count": sum(row["region_id"] is None for row in results),
        "mapping_file": str(mapping_file),
        "mapping_errors": mapping_errors,
        "candidates": results,
    }


def registry_status(
    district_records: list[Any],
    state_records: list[Any],
    seeds: list[dict[str, str]],
    *,
    registry_path: Path | str = NORMALIZED_REGISTRY,
    now: datetime | None = None,
) -> dict[str, Any]:
    path = Path(registry_path)
    candidates = resolve_seed_candidates(seeds, district_records, state_records)
    retrieval_times = sorted({
        record.retrieved_date for record in district_records if record.retrieved_date
    })
    update_times = sorted({
        record.source_updated_at for record in district_records if record.source_updated_at
    })
    retrieval = retrieval_times[-1] if retrieval_times else None
    source_updated = update_times[-1] if update_times else None
    representative = district_records[0] if district_records else None
    freshness = "MISSING"
    age_days = None
    if retrieval:
        try:
            retrieved_at = datetime.fromisoformat(retrieval.replace("Z", "+00:00"))
            current = now or datetime.now(timezone.utc)
            if retrieved_at.tzinfo is None:
                freshness = "UNKNOWN"
            else:
                age_days = max(0, (current - retrieved_at.astimezone(timezone.utc)).days)
                freshness = "FRESH" if age_days <= 30 else "STALE"
        except ValueError:
            freshness = "INVALID_TIMESTAMP"
    return {
        "status": "AVAILABLE" if district_records else "SOURCE_UNAVAILABLE",
        "verified_district_count": len(district_records),
        "state_count_with_districts": len({
            record.parent_region_id for record in district_records
        }),
        "state_count": len([
            record for record in state_records
            if record.region_type in {"STATE", "UNION_TERRITORY"}
        ]),
        "resolved_candidate_count": candidates["resolved_count"],
        "unresolved_candidate_count": candidates["unresolved_count"],
        "source_name": SOURCE_NAME,
        "source_url": LGD_DISTRICT_LIST_URL,
        "source_updated_at": source_updated,
        "retrieved_at": retrieval,
        "source_file_name": getattr(representative, "source_file_name", None),
        "source_file_sha256": getattr(representative, "source_file_sha256", None),
        "source_workbook_name": getattr(representative, "source_workbook_name", None),
        "source_workbook_sha256": getattr(representative, "source_workbook_sha256", None),
        "freshness": freshness,
        "age_days": age_days,
        "registry_path": str(path),
        "candidate_mapping_errors": candidates["mapping_errors"],
        "candidate_resolutions": candidates["candidates"],
        "limitations": (
            []
            if district_records
            else ["No validated LGD district source file has been imported."]
        ),
    }


def _read_mapping_file(path: Path) -> dict[str, str]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or any(
        not isinstance(key, str) or not isinstance(header, str)
        for key, header in value.items()
    ):
        raise ValueError("Column mapping must be a JSON object of normalized field to exact source header.")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Dry-run and optionally promote a manually downloaded official LGD district CSV."
    )
    parser.add_argument("--source-file", required=True, type=Path)
    parser.add_argument("--column-map", required=True, type=Path)
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--retrieved-at", required=True)
    parser.add_argument("--source-updated-at", default="")
    parser.add_argument("--source-name", default=SOURCE_NAME)
    parser.add_argument("--expected-row-count", type=int)
    parser.add_argument("--source-workbook-name", default="")
    parser.add_argument("--source-workbook-sha256", default="")
    parser.add_argument("--scope", required=True, choices=("current", "historical"))
    parser.add_argument("--promote", action="store_true", help="Write validated CURRENT rows; default is dry-run only.")
    arguments = parser.parse_args(argv)
    source = arguments.source_file.resolve()
    raw_root = RAW_SOURCE_DIR.resolve()
    if not source.is_relative_to(raw_root):
        print(json.dumps({
            "status": "INVALID",
            "errors": [f"Keep the original downloaded file under {raw_root} before importing."],
        }, indent=2))
        return 2
    try:
        mapping = _read_mapping_file(arguments.column_map)
        report = dry_run_source_import(
            source,
            mapping,
            source_url=arguments.source_url,
            retrieved_at=arguments.retrieved_at,
            source_updated_at=arguments.source_updated_at,
            source_name=arguments.source_name,
            scope=arguments.scope,
            expected_row_count=arguments.expected_row_count,
            source_workbook_name=arguments.source_workbook_name,
            source_workbook_sha256=arguments.source_workbook_sha256,
        )
        if arguments.promote and report["promotable"]:
            destination = promote_validated_registry(report)
            report["promoted_to"] = str(destination)
        elif arguments.promote:
            report["promotion_error"] = "Dry-run is not valid for promotion."
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        report = {"status": "INVALID", "errors": [str(exc)]}
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if str(report.get("status", "")).startswith("VALID") else 1


if __name__ == "__main__":
    sys.exit(main())
