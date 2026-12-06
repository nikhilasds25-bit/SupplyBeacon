from __future__ import annotations

import csv
import hashlib
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from src.api.app import app
from src.regional_intelligence.evidence_pack import (
    PACK_ROOT,
    _resolve_district_candidate,
    _state_indexes,
    build_evidence_pack_dry_run,
)
from src.regional_intelligence.geography import (
    GeographyDataError,
    GeographyRecord,
    load_india_geography,
    load_lgd_districts,
)


def _record(
    region_id: str,
    region_type: str,
    name: str,
    *,
    parent_region_id: str | None = None,
    source_record_id: str | None = None,
) -> GeographyRecord:
    return GeographyRecord(
        region_id=region_id,
        region_type=region_type,
        name=name,
        parent_region_id=parent_region_id,
        aliases=(),
        source_name="LGD test fixture",
        source_url="https://lgdirectory.gov.in/",
        source_record_id=source_record_id,
        source_updated_at=None,
        verification_status="OFFICIAL_SOURCE",
    )


def _write_lgd(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "state_code", "state_name", "district_code", "district_name",
            "source_url", "retrieved_at_utc",
        ])
        writer.writeheader()
        writer.writerows(rows)


def _update_checksum(pack_root: Path, relative_path: str) -> None:
    path = pack_root / relative_path
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    checksum_file = pack_root / "checksums.sha256"
    lines = checksum_file.read_text(encoding="utf-8").splitlines()
    lines = [
        f"{digest}  {relative_path}" if line.split(maxsplit=1)[-1] == relative_path else line
        for line in lines
    ]
    checksum_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _pack_with_exact_district_seed(tmp_path: Path) -> Path:
    pack_root = tmp_path / "india_evidence_pack"
    shutil.copytree(PACK_ROOT, pack_root)
    seed_path = pack_root / "data" / "district_name_seeds_from_emc.csv"
    with seed_path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    states = load_india_geography()
    state = next(
        record for record in states
        if record.region_type in {"STATE", "UNION_TERRITORY"}
        and record.name.casefold() == rows[0]["state_or_ut"].casefold()
    )
    rows[0]["lgd_district_code"] = "999001"
    with seed_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    _update_checksum(pack_root, "data/district_name_seeds_from_emc.csv")
    lgd_path = pack_root / "data" / "lgd_current" / "india_lgd_districts_current.csv"
    lgd_path.parent.mkdir(parents=True)
    _write_lgd(lgd_path, [{
        "state_code": state.source_record_id or "",
        "state_name": state.name,
        "district_code": "999001",
        "district_name": rows[0]["district_name_source_exact"],
        "source_url": "https://lgdirectory.gov.in/",
        "retrieved_at_utc": "2026-12-06T00:00:00Z",
    }])
    return pack_root


def test_district_candidate_uses_exact_state_and_lgd_district_codes() -> None:
    state = _record("IN:LGD:33", "STATE", "Tamil Nadu", source_record_id="33")
    district = _record(
        "IN:LGD:DISTRICT:33:6001",
        "DISTRICT",
        "Chennai",
        parent_region_id=state.region_id,
        source_record_id="6001",
    )
    _, state_labels = _state_indexes([state])

    result = _resolve_district_candidate(
        state_or_ut="Tamil Nadu",
        district_name="Chennai",
        district_code="6001",
        states_by_label=state_labels,
        lgd_districts=[district],
        lgd_master_available=True,
    )

    assert result == {
        "status": "EXACT_LGD_CODE_MATCH",
        "region_id": district.region_id,
        "canonical_name": "Chennai",
        "reason": "Matched by exact LGD state code and district code.",
    }


def test_duplicate_name_without_code_is_ambiguous_and_never_promoted() -> None:
    state = _record("IN:LGD:33", "STATE", "Tamil Nadu", source_record_id="33")
    districts = [
        _record(
            f"IN:LGD:DISTRICT:33:{code}",
            "DISTRICT",
            "Example",
            parent_region_id=state.region_id,
            source_record_id=code,
        )
        for code in ("6001", "6002")
    ]
    _, state_labels = _state_indexes([state])

    result = _resolve_district_candidate(
        state_or_ut="Tamil Nadu",
        district_name="Example",
        district_code="",
        states_by_label=state_labels,
        lgd_districts=districts,
        lgd_master_available=True,
    )

    assert result["status"] == "AMBIGUOUS_DISTRICT_NAME"
    assert result["region_id"] is None


def test_missing_lgd_code_remains_unresolved_even_for_unique_name() -> None:
    state = _record("IN:LGD:33", "STATE", "Tamil Nadu", source_record_id="33")
    district = _record(
        "IN:LGD:DISTRICT:33:6001",
        "DISTRICT",
        "Chennai",
        parent_region_id=state.region_id,
        source_record_id="6001",
    )
    _, state_labels = _state_indexes([state])

    result = _resolve_district_candidate(
        state_or_ut="Tamil Nadu",
        district_name="Chennai",
        district_code="",
        states_by_label=state_labels,
        lgd_districts=[district],
        lgd_master_available=True,
    )

    assert result["status"] == "MISSING_LGD_DISTRICT_CODE"
    assert result["region_id"] is None


def test_lgd_loader_requires_unique_exact_state_district_code_pair(tmp_path: Path) -> None:
    states = load_india_geography()
    state = next(record for record in states if record.region_id == "IN:LGD:33")
    path = tmp_path / "lgd.csv"
    row = {
        "state_code": state.source_record_id or "",
        "state_name": state.name,
        "district_code": "6001",
        "district_name": "Chennai",
        "source_url": "https://lgdirectory.gov.in/",
        "retrieved_at_utc": "2026-12-06T00:00:00Z",
    }
    _write_lgd(path, [row, row])

    try:
        load_lgd_districts(path, state_records=states)
    except GeographyDataError as exc:
        assert "Duplicate LGD state/district code pair" in str(exc)
    else:
        raise AssertionError("Duplicate LGD state/district code pair was accepted.")


def test_dry_run_resolves_seed_only_after_exact_lgd_code_is_present(
    tmp_path: Path,
    monkeypatch,
) -> None:
    pack_root = _pack_with_exact_district_seed(tmp_path)
    monkeypatch.setattr(
        "src.regional_intelligence.evidence_pack.LGD_DISTRICTS_DATASET",
        tmp_path / "no-active-registry.csv",
    )

    report = build_evidence_pack_dry_run(pack_root, geography_records=load_india_geography())

    assert report["validation"]["status"] == "VALID_WITH_UNRESOLVED_RECORDS"
    seed = report["district_name_candidates"][0]
    assert seed["resolution"]["status"] == "RESOLVED_EXACT_SOURCE_CODE"
    assert seed["resolution"]["region_id"].endswith(":999001")
    project = next(
        record for record in report["emc_cfc_projects"]
        if record["record_id"] == seed["supporting_project_id"]
    )
    assert project["district_resolution"]["region_id"] == seed["resolution"]["region_id"]


def test_dry_run_keeps_port_and_facility_evidence_out_of_risk_propagation() -> None:
    report = build_evidence_pack_dry_run()

    assert report["validation"]["status"] == "VALID_WITH_UNRESOLVED_RECORDS"
    assert report["lgd_district_master"]["available"] is True
    assert report["lgd_district_master"]["record_count"] == 790
    assert report["district_registry"]["verified_district_count"] == 790
    assert report["district_registry"]["resolved_candidate_count"] == 7
    assert report["district_registry"]["unresolved_candidate_count"] == 2
    assert len(report["ports_by_status"]["operational_major"]) == 12
    assert len(report["ports_by_status"]["operational_otmp"]) == 68
    assert len(report["ports_by_status"]["notified_major"]) == 2
    assert len(report["ports_by_status"]["under_construction"]) == 4
    state_only = next(
        record for record in report["ports_by_status"]["notified_major"]
        if record["district_name_source_exact"] is None
    )
    assert state_only["district_resolution"]["status"] == "STATE_ONLY"
    assert state_only["risk_propagation_enabled"] is False
    assert all(
        not record["operational"]
        for record in report["ports_by_status"]["under_construction"]
    )
    assert all(
        record["risk_propagation_enabled"] is False
        for record in report["emc_cfc_projects"] + report["semiconductor_projects"]
    )
    approved_project = report["emc_cfc_projects"][0]
    assert approved_project["approval_status"] == "APPROVED_PROJECT"
    assert approved_project["operational_status"].startswith("NOT_PROVIDED")
    assert report["summary"]["supplier_or_bom_relationships_created"] == 0
    assert all(
        record["record_type"] == "OFFICIAL_ALERT_SOURCE_CATALOG_ENTRY"
        and record["is_live_alert"] is False
        and "evidence_type" not in record
        for record in report["official_alert_sources"]
    )
    assert report["summary"]["live_alert_records_in_pack"] == 0
    assert report["approval_for_relations"] == []


def test_evidence_pack_endpoint_is_read_only_and_separate_from_regional_events() -> None:
    with TestClient(app) as client:
        response = client.get("/regional/india/evidence-pack")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "READ_ONLY_DRY_RUN"
    assert body["summary"]["supplier_or_bom_relationships_created"] == 0
    assert body["summary"]["live_alert_records_in_pack"] == 0
    assert body["risk_propagation"]["enabled"] is False
