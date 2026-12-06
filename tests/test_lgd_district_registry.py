from __future__ import annotations

import csv
from pathlib import Path
from zipfile import ZipFile

from src.regional_intelligence.geography import (
    GeographyRecord,
    load_india_geography,
)
from src.regional_intelligence.lgd_district_registry import (
    CANDIDATE_MAPPING_COLUMNS,
    convert_lgd_workbook_to_csv,
    dry_run_source_import,
    load_normalized_registry,
    promote_validated_registry,
    registry_status,
    resolve_seed_candidates,
)

SOURCE_URL = "https://lgdirectory.gov.in/globalviewdistrictforcitizen.do"
RETRIEVED_AT = "2026-12-06T13:00:00+05:30"
SOURCE_UPDATED_AT = "2026-12-06T12:00:00+05:30"
SOURCE_COLUMNS = {
    "lgd_district_code": "District Code",
    "district_name": "District Name",
    "district_name_local": "District Name (Local)",
    "district_short_name": "Short Name",
    "state_lgd_code": "State Code",
    "state_name": "State Name",
    "administrative_status": "District Status",
    "effective_from": "Effective From",
    "effective_to": "Effective To",
    "source_record_id": "Record ID",
}


def _states() -> list[GeographyRecord]:
    return load_india_geography()


def _state_by_name(name: str) -> GeographyRecord:
    return next(
        record for record in _states()
        if record.region_type in {"STATE", "UNION_TERRITORY"}
        and record.name.casefold() == name.casefold()
    )


def _write_source(path: Path, rows: list[dict[str, str]]) -> None:
    headers = list(SOURCE_COLUMNS.values())
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)


def _source_row(
    *,
    code: str = "990001",
    name: str = "Test District",
    state_code: str | None = None,
    state_name: str = "Tamil Nadu",
    status: str = "",
    effective_from: str = "",
    effective_to: str = "",
    source_record_id: str = "",
) -> dict[str, str]:
    state = _state_by_name(state_name)
    return {
        "District Code": code,
        "District Name": name,
        "District Name (Local)": "தமிழ் பெயர்",
        "Short Name": "TEST",
        "State Code": state_code or state.source_record_id or "",
        "State Name": state_name,
        "District Status": status,
        "Effective From": effective_from,
        "Effective To": effective_to,
        "Record ID": source_record_id,
    }


def _dry_run(path: Path, rows: list[dict[str, str]]):
    _write_source(path, rows)
    return dry_run_source_import(
        path,
        SOURCE_COLUMNS,
        source_url=SOURCE_URL,
        retrieved_at=RETRIEVED_AT,
        source_updated_at=SOURCE_UPDATED_AT,
        scope="current",
    )


def test_valid_source_csv_normalizes_with_exact_provenance_and_promotes(tmp_path: Path) -> None:
    source = tmp_path / "district-export.csv"
    source_row = _source_row(source_record_id="LGD-990001")
    source_row["State Name"] = "Tamil Nadu(State)"
    report = _dry_run(source, [source_row])

    assert report["status"] == "VALID"
    assert report["promotable"] is True
    assert report["current_record_count"] == 1
    normalized = report["normalized_rows"][0]
    assert normalized["lgd_district_code"] == "990001"
    assert normalized["state_lgd_code"] == "33"
    assert normalized["state_name"] == "Tamil Nadu"
    assert normalized["source_name"].startswith("Ministry of Panchayati Raj")
    assert normalized["source_url"] == SOURCE_URL
    assert normalized["retrieved_at"] == RETRIEVED_AT
    assert normalized["source_updated_at"] == SOURCE_UPDATED_AT
    assert normalized["source_record_id"] == "LGD-990001"
    assert normalized["district_name_local"] == "தமிழ் பெயர்"
    assert normalized["district_short_name"] == "TEST"

    destination = tmp_path / "normalized" / "india_lgd_districts_current.csv"
    promote_validated_registry(report, destination)
    imported = load_normalized_registry(destination, state_records=_states())
    assert len(imported) == 1
    assert imported[0].name == "Test District"
    assert imported[0].region_id == "IN:LGD:DISTRICT:33:990001"
    assert imported[0].administrative_status is None
    assert imported[0].retrieved_date == RETRIEVED_AT
    assert imported[0].district_name_local == "தமிழ் பெயர்"
    assert imported[0].district_short_name == "TEST"


def test_workbook_conversion_preserves_original_headers_and_local_names(tmp_path: Path) -> None:
    workbook = tmp_path / "districts.xlsx"
    destination = tmp_path / "districts.csv"
    headers = [
        "State Code",
        "State Name",
        "District LGD Code",
        "District Name (In English)",
        "District Name (In Local language)",
        "Short Name of District",
    ]
    values = ["33", "Tamil Nadu(State)", "990001", "Test District", "தமிழ் மாவட்டம்", "TD"]
    cells = []
    for column, value in zip("ABCDEF", headers):
        cells.append(
            f'<c r="{column}1" t="inlineStr"><is><t>{value}</t></is></c>'
        )
    for column, value in zip("ABCDEF", values):
        cells.append(
            f'<c r="{column}2" t="inlineStr"><is><t>{value}</t></is></c>'
        )
    sheet_xml = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData><row r="1">{"".join(cells[:6])}</row>'
        f'<row r="2">{"".join(cells[6:])}</row></sheetData></worksheet>'
    )
    with ZipFile(workbook, "w") as archive:
        archive.writestr(
            "xl/workbook.xml",
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="worksheet" Target="worksheets/sheet1.xml"/>'
            '</Relationships>',
        )
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)

    report = convert_lgd_workbook_to_csv(workbook, destination, expected_record_count=1)

    assert report["status"] == "CONVERTED"
    assert report["record_count"] == 1
    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert list(rows[0]) == headers
    assert rows[0]["State Code"] == "33"
    assert rows[0]["District LGD Code"] == "990001"
    assert rows[0]["District Name (In Local language)"] == "தமிழ் மாவட்டம்"
    assert rows[0]["Short Name of District"] == "TD"


def test_dry_run_checks_expected_count_and_preserves_workbook_provenance(tmp_path: Path) -> None:
    source = tmp_path / "district-export.csv"
    _write_source(source, [_source_row()])
    workbook_hash = "a" * 64

    report = dry_run_source_import(
        source,
        SOURCE_COLUMNS,
        source_url=SOURCE_URL,
        retrieved_at=RETRIEVED_AT,
        source_updated_at=SOURCE_UPDATED_AT,
        expected_row_count=2,
        source_workbook_name="source.xlsx",
        source_workbook_sha256=workbook_hash,
        scope="current",
    )

    assert report["status"] == "INVALID"
    assert report["promotable"] is False
    assert any("Expected 2 source rows; found 1" in error for error in report["errors"])
    assert report["normalized_rows"][0]["source_workbook_name"] == "source.xlsx"
    assert report["normalized_rows"][0]["source_workbook_sha256"] == workbook_hash


def test_duplicate_current_district_codes_block_promotion(tmp_path: Path) -> None:
    source = tmp_path / "district-export.csv"
    report = _dry_run(source, [
        _source_row(name="First"),
        _source_row(name="Second"),
    ])

    assert report["status"] == "INVALID"
    assert report["promotable"] is False
    assert any("duplicate current LGD district code" in error for error in report["errors"])


def test_invalid_state_code_and_missing_district_code_are_reported(tmp_path: Path) -> None:
    source = tmp_path / "district-export.csv"
    report = _dry_run(source, [
        _source_row(state_code="999"),
        _source_row(code=""),
    ])

    assert report["status"] == "INVALID"
    assert any("not in states_uts.csv" in error for error in report["errors"])
    assert any("district code, district name, state code, and state name are mandatory" in error for error in report["errors"])


def test_historical_records_and_district_name_changes_are_not_promoted(tmp_path: Path) -> None:
    source = tmp_path / "district-export.csv"
    report = _dry_run(source, [
        _source_row(name="Current Name", status="ACTIVE", source_record_id="current"),
        _source_row(
            name="Former Name",
            status="INACTIVE",
            effective_to="2025-01-01",
            source_record_id="historic",
        ),
    ])

    assert report["status"] == "VALID_WITH_HISTORICAL_ROWS"
    assert report["current_record_count"] == 1
    assert report["historical_record_count"] == 1
    assert any(
        warning.get("status") == "DISTRICT_NAME_CHANGED_BY_CODE"
        for warning in report["warnings"]
    )
    destination = tmp_path / "normalized" / "india_lgd_districts_current.csv"
    promote_validated_registry(report, destination)
    with destination.open(encoding="utf-8", newline="") as handle:
        promoted = list(csv.DictReader(handle))
    assert len(promoted) == 1
    assert promoted[0]["district_name"] == "Current Name"
    assert promoted[0]["record_temporality"] == "CURRENT"


def test_candidate_names_do_not_promote_without_reviewed_exact_codes(tmp_path: Path) -> None:
    state = _state_by_name("Tamil Nadu")
    district = GeographyRecord(
        region_id="IN:LGD:DISTRICT:33:990001",
        region_type="DISTRICT",
        name="Chennai",
        parent_region_id=state.region_id,
        aliases=(),
        source_name="LGD",
        source_url=SOURCE_URL,
        source_record_id="990001",
        source_updated_at=SOURCE_UPDATED_AT,
        verification_status="OFFICIAL_SOURCE",
        retrieved_date=RETRIEVED_AT,
    )
    seed = {
        "seed_id": "DIST-SEED-TEST",
        "district_name_source_exact": "Chennai",
        "state_or_ut": "Tamil Nadu",
    }

    result = resolve_seed_candidates(
        [seed],
        [district],
        [state],
        mappings_path=tmp_path / "no-mappings.csv",
    )

    candidate = result["candidates"][0]
    assert candidate["resolution_status"] == "UNRESOLVED_CODE_REVIEW_REQUIRED"
    assert candidate["suggested_lgd_district_code"] == "990001"
    assert candidate["region_id"] is None
    assert result["resolved_count"] == 0


def test_official_candidate_resolution_requires_exact_state_code_and_district_name(tmp_path: Path) -> None:
    state = _state_by_name("Tamil Nadu")
    district = GeographyRecord(
        region_id="IN:LGD:DISTRICT:33:990001",
        region_type="DISTRICT",
        name="Chennai",
        parent_region_id=state.region_id,
        aliases=(),
        source_name="LGD",
        source_url=SOURCE_URL,
        source_record_id="990001",
        source_updated_at=SOURCE_UPDATED_AT,
        verification_status="OFFICIAL_SOURCE",
    )
    seed = {
        "seed_id": "DIST-SEED-TEST",
        "district_name_source_exact": "Chennai District",
        "state_or_ut": "Tamil Nadu",
        "supporting_project_id": "PROJECT-1",
        "source_url": "https://www.pib.gov.in/PressReleasePage.aspx?id=1",
    }

    result = resolve_seed_candidates([seed], [district], [state], tmp_path / "no-mappings.csv")

    candidate = result["candidates"][0]
    assert result["resolved_count"] == 1
    assert candidate["resolution_status"] == "RESOLVED_EXACT_NAME_AND_STATE_CODE"
    assert candidate["state_lgd_code"] == "33"
    assert candidate["lgd_district_code"] == "990001"
    assert candidate["matching_basis"]["district_name_match"] == "TRAILING_DISTRICT_DESCRIPTOR_REMOVED"

    mismatched_state_seed = {
        **seed,
        "state_or_ut": "Karnataka",
    }
    mismatched = resolve_seed_candidates(
        [mismatched_state_seed],
        [district],
        [*_states()],
        tmp_path / "no-mappings.csv",
    )
    assert mismatched["resolved_count"] == 0
    assert mismatched["candidates"][0]["region_id"] is None


def test_reviewed_exact_code_mapping_resolves_candidate_without_creating_edges(tmp_path: Path) -> None:
    state = _state_by_name("Tamil Nadu")
    district = GeographyRecord(
        region_id="IN:LGD:DISTRICT:33:990001",
        region_type="DISTRICT",
        name="Chennai",
        parent_region_id=state.region_id,
        aliases=(),
        source_name="LGD",
        source_url=SOURCE_URL,
        source_record_id="990001",
        source_updated_at=SOURCE_UPDATED_AT,
        verification_status="OFFICIAL_SOURCE",
        retrieved_date=RETRIEVED_AT,
    )
    seed = {
        "seed_id": "DIST-SEED-TEST",
        "district_name_source_exact": "Chennai",
        "state_or_ut": "Tamil Nadu",
    }
    mapping_path = tmp_path / "candidate-mappings.csv"
    with mapping_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CANDIDATE_MAPPING_COLUMNS)
        writer.writeheader()
        writer.writerow({
            "seed_id": "DIST-SEED-TEST",
            "state_lgd_code": "33",
            "lgd_district_code": "990001",
            "decision": "APPROVED",
            "reviewer": "reviewer-1",
            "reviewed_at": RETRIEVED_AT,
            "source_reference": SOURCE_URL,
            "review_notes": "",
        })

    result = resolve_seed_candidates([seed], [district], [state], mapping_path)

    candidate = result["candidates"][0]
    assert result["resolved_count"] == 1
    assert candidate["resolution_status"] == "RESOLVED_EXACT_CODE_AND_NAME"
    assert candidate["region_id"] == district.region_id
    assert candidate["mapping_provenance"]["reviewer"] == "reviewer-1"
    assert candidate["provenance"]["risk_propagation_enabled"] is False


def test_changed_district_name_requires_review_notes_for_exact_code_mapping(tmp_path: Path) -> None:
    state = _state_by_name("Tamil Nadu")
    district = GeographyRecord(
        region_id="IN:LGD:DISTRICT:33:990001",
        region_type="DISTRICT",
        name="New Official Name",
        parent_region_id=state.region_id,
        aliases=(),
        source_name="LGD",
        source_url=SOURCE_URL,
        source_record_id="990001",
        source_updated_at=SOURCE_UPDATED_AT,
        verification_status="OFFICIAL_SOURCE",
        retrieved_date=RETRIEVED_AT,
    )
    seed = {
        "seed_id": "DIST-SEED-TEST",
        "district_name_source_exact": "Former Name",
        "state_or_ut": "Tamil Nadu",
    }
    mapping_path = tmp_path / "candidate-mappings.csv"
    mapping = {
        "seed_id": "DIST-SEED-TEST",
        "state_lgd_code": "33",
        "lgd_district_code": "990001",
        "decision": "APPROVED",
        "reviewer": "reviewer-1",
        "reviewed_at": RETRIEVED_AT,
        "source_reference": SOURCE_URL,
        "review_notes": "",
    }
    with mapping_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CANDIDATE_MAPPING_COLUMNS)
        writer.writeheader()
        writer.writerow(mapping)

    unresolved = resolve_seed_candidates([seed], [district], [state], mapping_path)
    assert unresolved["candidates"][0]["resolution_status"] == "UNRESOLVED_NAME_VARIANT_NEEDS_EVIDENCE"
    assert unresolved["candidates"][0]["region_id"] is None

    mapping["review_notes"] = "Official record reviewed; source name change confirmed."
    with mapping_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CANDIDATE_MAPPING_COLUMNS)
        writer.writeheader()
        writer.writerow(mapping)
    resolved = resolve_seed_candidates([seed], [district], [state], mapping_path)
    assert resolved["candidates"][0]["resolution_status"] == "RESOLVED_REVIEWED_NAME_VARIANT"
    assert resolved["candidates"][0]["region_id"] == district.region_id


def test_ambiguous_duplicate_name_requires_manual_code_review(tmp_path: Path) -> None:
    state = _state_by_name("Tamil Nadu")
    districts = [
        GeographyRecord(
            region_id=f"IN:LGD:DISTRICT:33:{code}",
            region_type="DISTRICT",
            name="Example",
            parent_region_id=state.region_id,
            aliases=(),
            source_name="LGD",
            source_url=SOURCE_URL,
            source_record_id=code,
            source_updated_at=None,
            verification_status="OFFICIAL_SOURCE",
        )
        for code in ("990001", "990002")
    ]
    seed = {
        "seed_id": "DIST-SEED-TEST",
        "district_name_source_exact": "Example",
        "state_or_ut": "Tamil Nadu",
        "supporting_project_id": "PROJECT-1",
        "source_url": "https://www.pib.gov.in/PressReleasePage.aspx?id=1",
    }

    result = resolve_seed_candidates(
        [seed],
        districts,
        [state],
        mappings_path=tmp_path / "no-mappings.csv",
    )

    candidate = result["candidates"][0]
    assert candidate["resolution_status"] == "MANUAL_REVIEW_REQUIRED_AMBIGUOUS_NAME"
    assert candidate["suggested_lgd_district_codes"] == ["990001", "990002"]
    assert candidate["region_id"] is None


def test_registry_status_keeps_all_candidates_unresolved_without_source(tmp_path: Path) -> None:
    state = _state_by_name("Tamil Nadu")
    result = registry_status(
        [],
        [state],
        [{
            "seed_id": "DIST-SEED-TEST",
            "district_name_source_exact": "Chennai",
            "state_or_ut": "Tamil Nadu",
        }],
        registry_path=tmp_path / "missing.csv",
    )

    assert result["status"] == "SOURCE_UNAVAILABLE"
    assert result["verified_district_count"] == 0
    assert result["resolved_candidate_count"] == 0
    assert result["unresolved_candidate_count"] == 1
    assert result["freshness"] == "MISSING"
