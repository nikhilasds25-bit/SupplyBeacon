from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from src.api.app import app
from src.regional_intelligence.geography import (
    GeographyDataError,
    GeographyRecord,
    geography_summary,
    load_india_geography,
)
from src.regional_intelligence.imd_cap import (
    DEFAULT_IMD_CAP_FEED_URL,
    _fetch_feed_uncached,
    parse_cap_alert,
    parse_imd_rss,
)

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


def _cap_document(area: str = "Chennai") -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
  <identifier>imd-warning-1</identifier>
  <sender>imd@example.gov.in</sender>
  <sent>2026-12-05T11:00:00+00:00</sent>
  <status>Actual</status>
  <msgType>Alert</msgType>
  <scope>Public</scope>
  <info>
    <category>Met</category>
    <event>Heavy Rain</event>
    <urgency>Expected</urgency>
    <severity>Severe</severity>
    <certainty>Likely</certainty>
    <effective>2026-12-05T12:30:00+00:00</effective>
    <onset>2026-12-05T13:00:00+00:00</onset>
    <expires>2026-12-05T16:00:00+00:00</expires>
    <headline>Heavy rain warning</headline>
    <description>Official warning text.</description>
    <area>
      <areaDesc>{area}</areaDesc>
      <geocode><valueName>LGD</valueName><value>TEST-CODE</value></geocode>
    </area>
  </info>
</alert>"""


def _warning(area: str = "Chennai") -> dict:
    now = datetime.now(timezone.utc)
    return {
        "evidence_type": "OFFICIAL_WARNING",
        "record_id": f"IMD:{area}",
        "headline": "Official district warning",
        "severity": "HIGH",
        "published_at": (now - timedelta(hours=1)).isoformat(),
        "observed_at": None,
        "source_updated_at": None,
        "event_start": (now - timedelta(minutes=5)).isoformat(),
        "event_end": (now + timedelta(hours=2)).isoformat(),
        "valid_from": (now - timedelta(minutes=5)).isoformat(),
        "valid_to": (now + timedelta(hours=2)).isoformat(),
        "event_status": "ACTIVE",
        "cap_status": "Actual",
        "message_type": "Alert",
        "scope": "Public",
        "areas": [{"area_desc": area, "geocodes": []}],
        "source_name": "India Meteorological Department (IMD)",
        "source_url": "https://cap-sources.s3.amazonaws.com/in-imd-en/test.xml",
        "operational_disruption_confirmed": False,
        "provenance": ["OFFICIAL_IMD_CAP", "OFFICIAL_WARNING"],
    }


def _geography_records() -> list[GeographyRecord]:
    states = [
        record for record in load_india_geography()
        if record.region_type in {"STATE", "UNION_TERRITORY"}
    ]
    return states + [
        GeographyRecord(
            region_id="TEST:DISTRICT:CHENNAI",
            region_type="DISTRICT",
            name="Chennai",
            parent_region_id="IN:LGD:33",
            aliases=(),
            source_name="Local Government Directory test fixture",
            source_url="https://lgdirectory.gov.in/",
            source_record_id="1",
            source_updated_at=None,
            verification_status="OFFICIAL_SOURCE",
        ),
        GeographyRecord(
            region_id="TEST:DISTRICT:MUMBAI",
            region_type="DISTRICT",
            name="Mumbai",
            parent_region_id="IN:LGD:27",
            aliases=(),
            source_name="Local Government Directory test fixture",
            source_url="https://lgdirectory.gov.in/",
            source_record_id="TEST-MUMBAI",
            source_updated_at=None,
            verification_status="OFFICIAL_SOURCE",
        ),
    ]


def _bom_csv() -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "product_id", "product_name", "bom_id", "bom_version", "component_id",
        "component_name", "supplier_id", "supplier_name", "supplier_location",
        "source", "effective_date",
    ])
    writer.writerow([
        "P-1", "Controller", "BOM-1", "Rev-A", "C-1", "Power IC", "S-1",
        "Chennai Supplier", "Chennai, Tamil Nadu", "customer-bom.csv", "2026-01-01",
    ])
    writer.writerow([
        "P-2", "Router", "BOM-2", "Rev-A", "C-2", "Memory", "S-2",
        "Mumbai Supplier", "Mumbai, Maharashtra", "customer-bom.csv", "2026-01-01",
    ])
    return output.getvalue().encode()


def _import_bom(client: TestClient, workspace_id: str) -> None:
    preview = client.post(
        "/bom/import/preview",
        data={"workspace_id": workspace_id, "column_mapping": "{}"},
        files={"file": ("regional-bom.csv", io.BytesIO(_bom_csv()), "text/csv")},
    )
    assert preview.status_code == 200, preview.text
    confirmation = client.post(
        f"/bom/import/{preview.json()['batch_id']}/confirm?workspace_id={workspace_id}"
    )
    assert confirmation.status_code == 200, confirmation.text


def test_official_cap_parser_keeps_published_validity_and_observation_times_separate() -> None:
    cap_document = _cap_document().replace(
        "</sent>",
        "</sent><references>imd@example.gov.in,previous-alert,2026-12-05T10:00:00+00:00</references>",
    )
    parsed = parse_cap_alert(
        cap_document,
        "https://cap-sources.s3.amazonaws.com/in-imd-en/test.xml",
        now=NOW,
    )

    assert parsed["evidence_type"] == "OFFICIAL_WARNING"
    assert parsed["event_status"] == "UPCOMING"
    assert parsed["published_at"] == "2026-12-05T11:00:00+00:00"
    assert parsed["valid_from"] == "2026-12-05T13:00:00+00:00"
    assert parsed["valid_to"] == "2026-12-05T16:00:00+00:00"
    assert parsed["observed_at"] is None
    assert parsed["source_updated_at"] is None
    assert parsed["cap_status"] == "Actual"
    assert parsed["message_type"] == "Alert"
    assert parsed["scope"] == "Public"
    assert parsed["source_alert_identifier"] == "imd-warning-1"
    assert parsed["category"] == ["Met"]
    assert parsed["alert_category"] == "Met"
    assert parsed["references"] == [{
        "sender": "imd@example.gov.in",
        "identifier": "previous-alert",
        "sent": "2026-12-05T10:00:00+00:00",
    }]
    assert parsed["retrieved_at"] == NOW.isoformat()
    assert parsed["areas"][0]["geocodes"][0]["value"] == "TEST-CODE"
    assert parsed["operational_disruption_confirmed"] is False


def test_rss_item_source_update_time_does_not_replace_cap_publication_time() -> None:
    cap_url = "https://cap-sources.s3.amazonaws.com/in-imd-en/test.xml"
    rss = f"""<rss version="2.0"><channel>
      <lastBuildDate>Sat, 05 Dec 2026 12:00:00 +0000</lastBuildDate>
      <item>
        <title>Heavy rain warning</title>
        <link>{cap_url}</link>
        <pubDate>Sat, 05 Dec 2026 10:30:00 +0000</pubDate>
      </item>
    </channel></rss>"""
    parsed = parse_imd_rss(
        rss,
        now=NOW,
        cap_documents={cap_url: _cap_document()},
    )

    warning = parsed["warnings"][0]
    assert warning["published_at"] == "2026-12-05T11:00:00+00:00"
    assert warning["source_updated_at"] == "2026-12-05T10:30:00+00:00"
    assert warning["retrieved_at"] == NOW.isoformat()


def test_non_actual_cap_messages_are_not_eligible_for_bom_exposure() -> None:
    from src.regional_intelligence.service import _build_warning_exposure

    warning = _warning()
    warning["cap_status"] = "Test"
    unresolved: list[dict] = []
    exposure = _build_warning_exposure(
        warning,
        {"nodes": [], "edges": []},
        _geography_records(),
        datetime.now(timezone.utc),
        unresolved,
    )

    assert exposure["status"] == "NOT_CURRENTLY_ELIGIBLE"
    assert exposure["paths"] == []
    assert "status Actual" in exposure["eligibility_reason"]


def test_stale_cap_feed_and_cancelled_alert_cannot_create_current_exposure() -> None:
    from src.regional_intelligence.service import _build_warning_exposure

    for fields, reason in (
        ({"source_feed_freshness": "STALE"}, "source feed is STALE"),
        ({"source_feed_freshness": "UNKNOWN"}, "source feed is UNKNOWN"),
        ({"lifecycle_status": "CANCELLED"}, "lifecycle status is CANCELLED"),
        ({"lifecycle_status": "SUPERSEDED"}, "lifecycle status is SUPERSEDED"),
    ):
        warning = _warning()
        warning.update(fields)
        exposure = _build_warning_exposure(
            warning,
            {"nodes": [], "edges": []},
            _geography_records(),
            datetime.now(timezone.utc),
            [],
        )
        assert exposure["status"] == "NOT_CURRENTLY_ELIGIBLE"
        assert exposure["paths"] == []
        assert reason in exposure["eligibility_reason"]


def test_expired_actual_cap_alert_is_retained_without_current_exposure() -> None:
    from src.regional_intelligence.service import _build_warning_exposure

    warning = _warning()
    warning["event_start"] = (NOW - timedelta(hours=3)).isoformat()
    warning["event_end"] = (NOW - timedelta(minutes=1)).isoformat()
    exposure = _build_warning_exposure(
        warning,
        {"nodes": [], "edges": []},
        _geography_records(),
        NOW,
        [],
    )

    assert exposure["event_status"] == "EXPIRED"
    assert exposure["status"] == "NOT_CURRENTLY_ELIGIBLE"
    assert exposure["paths"] == []


def test_exact_lgd_codes_resolve_warning_and_preserve_matching_provenance() -> None:
    from src.regional_intelligence.service import _build_warning_exposure

    warning = _warning("Untrusted spelling")
    warning["areas"] = [{
        "area_desc": "Untrusted spelling",
        "geocodes": [
            {"value_name": "LGD", "value": "1"},
            {"value_name": "State LGD Code", "value": "33"},
        ],
    }]
    _build_warning_exposure(
        warning,
        {"nodes": [], "edges": []},
        _geography_records(),
        datetime.now(timezone.utc),
        [],
    )

    assert warning["matched_lgd_district_codes"] == ["1"]
    assert warning["matching_method"] == "EXACT_LGD_DISTRICT_CODE"
    assert warning["resolution_confidence"] == "HIGH"
    assert warning["geography_matches"][0]["matched_state_lgd_code"] == "33"
    assert warning["geography_matches"][0]["original_source_geography"]["area_desc"] == "Untrusted spelling"


def test_conflicting_state_code_does_not_match_an_exact_district_code() -> None:
    from src.regional_intelligence.service import _build_warning_exposure

    warning = _warning("Chennai")
    warning["areas"][0]["geocodes"] = [
        {"value_name": "LGD", "value": "1"},
        {"value_name": "State LGD Code", "value": "27"},
    ]
    unresolved: list[dict] = []
    _build_warning_exposure(
        warning,
        {"nodes": [], "edges": []},
        _geography_records(),
        datetime.now(timezone.utc),
        unresolved,
    )

    assert warning["matched_lgd_district_codes"] == []
    assert warning["geography_matches"][0]["resolution_status"] == "UNRESOLVED"
    assert "within the supplied state code" in unresolved[0]["reason"]


def test_unknown_lgd_code_does_not_fall_back_to_matching_area_name() -> None:
    from src.regional_intelligence.service import _build_warning_exposure

    warning = _warning("Chennai")
    warning["areas"][0]["geocodes"] = [{"value_name": "LGD", "value": "999"}]
    unresolved: list[dict] = []
    _build_warning_exposure(
        warning,
        {"nodes": [], "edges": []},
        _geography_records(),
        datetime.now(timezone.utc),
        unresolved,
    )

    assert warning["matched_lgd_district_codes"] == []
    assert warning["matching_method"] == "UNRESOLVED"
    assert not warning["geography_matches"][0]["matched_lgd_district_code"]
    assert "does not uniquely match" in unresolved[0]["reason"]


def test_ambiguous_district_name_requires_state_context() -> None:
    from src.regional_intelligence.service import _build_warning_exposure

    records = _geography_records()
    records.append(GeographyRecord(
        region_id="TEST:DISTRICT:CHENNAI-OTHER",
        region_type="DISTRICT",
        name="Chennai",
        parent_region_id="IN:LGD:27",
        aliases=(),
        source_name="Local Government Directory test fixture",
        source_url="https://lgdirectory.gov.in/",
        source_record_id="2",
        source_updated_at=None,
        verification_status="OFFICIAL_SOURCE",
    ))

    ambiguous = _warning("Chennai")
    _build_warning_exposure(
        ambiguous, {"nodes": [], "edges": []}, records,
        datetime.now(timezone.utc), [],
    )
    assert ambiguous["matched_lgd_district_codes"] == []
    assert ambiguous["resolution_confidence"] == "NONE"

    contextual = _warning("Chennai, Tamil Nadu")
    _build_warning_exposure(
        contextual, {"nodes": [], "edges": []}, records,
        datetime.now(timezone.utc), [],
    )
    assert contextual["matched_lgd_district_codes"] == ["1"]
    assert contextual["matching_method"] == "EXACT_LGD_DISTRICT_NAME_AND_STATE"
    assert contextual["resolution_confidence"] == "HIGH"


def test_stale_empty_imd_feed_is_not_reported_as_a_current_all_clear() -> None:
    feed = """<rss version="2.0"><channel>
      <title>IMD alerts</title>
      <lastBuildDate>Sun, 27 Sep 2026 07:56:07 +0000</lastBuildDate>
    </channel></rss>"""
    parsed = parse_imd_rss(feed, now=NOW)

    assert parsed["status"] == "STALE"
    assert parsed["warning_count"] == 0
    assert parsed["warnings"] == []


def test_stale_feed_alert_is_not_current_even_when_cap_validity_is_active() -> None:
    cap_url = "https://cap-sources.s3.amazonaws.com/in-imd-en/stale.xml"
    feed = f"""<rss version="2.0"><channel>
      <lastBuildDate>Sun, 27 Sep 2026 07:56:07 +0000</lastBuildDate>
      <item>
        <title>Old CAP message</title>
        <link>{cap_url}</link>
      </item>
    </channel></rss>"""
    parsed = parse_imd_rss(
        feed,
        now=NOW,
        cap_documents={cap_url: _cap_document()},
    )
    warning = parsed["warnings"][0]
    from src.regional_intelligence.service import _build_warning_exposure

    exposure = _build_warning_exposure(
        warning,
        {"nodes": [], "edges": []},
        _geography_records(),
        NOW,
        [],
    )

    assert warning["event_status"] == "UPCOMING"
    assert warning["source_feed_freshness"] == "STALE"
    assert exposure["status"] == "NOT_CURRENTLY_ELIGIBLE"
    assert exposure["paths"] == []
    assert "source feed is STALE" in exposure["eligibility_reason"]


def test_source_outage_preserves_last_feed_only_as_noncurrent_evidence(monkeypatch) -> None:
    import src.regional_intelligence.imd_cap as imd_cap

    current = {
        "status": "AVAILABLE",
        "freshness": "FRESH",
        "fetched_at": "2026-12-05T12:00:00+00:00",
        "warnings": [{
            "record_id": "alert-1",
            "source_feed_freshness": "FRESH",
        }],
    }
    unavailable = {
        "status": "UNAVAILABLE",
        "freshness": "UNKNOWN",
        "fetched_at": "2026-12-05T12:05:00+00:00",
        "warnings": [],
        "errors": ["request timed out"],
    }
    responses = iter([current, unavailable])
    monkeypatch.setattr(imd_cap, "_fetch_feed_uncached", lambda now=None: next(responses))
    imd_cap.clear_imd_warning_cache()

    assert imd_cap.get_imd_warning_feed()["status"] == "AVAILABLE"
    monkeypatch.setattr(imd_cap, "_cached_at", -imd_cap.CACHE_TTL_SECONDS)
    retained = imd_cap.get_imd_warning_feed()

    assert retained["status"] == "UNAVAILABLE"
    assert retained["freshness"] == "UNKNOWN"
    assert retained["retrieval_status"] == "UNAVAILABLE"
    assert retained["warnings"][0]["source_feed_freshness"] == "UNKNOWN"
    imd_cap.clear_imd_warning_cache()


def test_invalid_configured_imd_url_is_not_echoed_in_api_source_metadata(monkeypatch) -> None:
    secret_url = "https://private-token@untrusted.example/feed"
    monkeypatch.setenv("SUPPLYBEACON_IMD_CAP_FEED_URL", secret_url)

    result = _fetch_feed_uncached(now=NOW)

    assert result["status"] == "UNAVAILABLE"
    assert result["source_url"] == DEFAULT_IMD_CAP_FEED_URL
    assert secret_url not in str(result)


def test_official_geography_model_loads_state_codes_and_source_attributed_districts(tmp_path) -> None:
    records = load_india_geography()
    counts = geography_summary(records)
    assert counts["state_count"] == 28
    assert counts["union_territory_count"] == 8
    assert counts["district_count"] == 790

    path = tmp_path / "districts.csv"
    path.write_text(
        "region_id,region_type,name,parent_region_id,aliases,source_name,source_url,source_record_id,source_updated_at,latitude,longitude\n"
        "LGD:DISTRICT:TEST, DISTRICT, Chennai, IN:LGD:33,,LGD,https://lgdirectory.gov.in/,TEST,,,\n",
        encoding="utf-8",
    )
    extended = load_india_geography(path)
    district = next(
        record for record in extended
        if record.region_type == "DISTRICT" and record.name == "Chennai"
    )
    assert district.name == "Chennai"
    assert district.parent_region_id == "IN:LGD:33"
    assert district.latitude is None
    assert geography_summary(extended)["district_count"] == 791


def test_geography_import_rejects_non_official_source_urls(tmp_path) -> None:
    path = tmp_path / "unverified.csv"
    path.write_text(
        "region_id,region_type,name,parent_region_id,source_name,source_url\n"
        "DISTRICT:1,DISTRICT,Example,IN:LGD:33,Unverified,https://example.test/region\n",
        encoding="utf-8",
    )
    try:
        load_india_geography(path)
    except GeographyDataError as exc:
        assert "Invalid or duplicate official geography record" in str(exc)
    else:
        raise AssertionError("Unverified geography source was accepted.")


def test_regional_api_traces_only_exact_district_to_customer_bom_paths(
    monkeypatch, tmp_path
) -> None:
    import src.regional_intelligence.router as regional_router
    import src.regional_intelligence.service as regional_service

    workspace_id = "regional-test"
    monkeypatch.setenv("SUPPLYBEACON_MASTER_DB_PATH", str(tmp_path / "master.db"))
    monkeypatch.setenv("SUPPLYBEACON_MASTER_WRITE_ENABLED", "true")
    monkeypatch.setattr(
        regional_router,
        "load_current_state",
        lambda: {"graph": None, "events": [], "weather": {}},
    )
    monkeypatch.setattr(
        regional_router,
        "load_india_weather_forecasts",
        lambda graph=None: {"forecast_warnings": [], "source": "test fixture"},
    )
    feed_warning = _warning("Untrusted source area label")
    feed_warning["areas"][0]["geocodes"] = [
        {"value_name": "LGD", "value": "1"},
        {"value_name": "State LGD Code", "value": "33"},
    ]
    feed = {
        "provider": "IMD_CAP_RSS",
        "source_url": "https://cap-sources.s3.amazonaws.com/in-imd-en/rss.xml",
        "status": "AVAILABLE",
        "warnings": [feed_warning],
        "warning_count": 1,
        "errors": [],
    }
    monkeypatch.setattr(regional_router, "read_latest_imd_feed", lambda: feed)
    monkeypatch.setattr(
        regional_service,
        "load_india_geography",
        lambda path=None: _geography_records(),
    )

    with TestClient(app) as client:
        _import_bom(client, workspace_id)
        response = client.get(f"/regional/india?workspace_id={workspace_id}")

    assert response.status_code == 200, response.text
    body = response.json()
    warning = body["evidence_groups"]["official_warnings"][0]
    exposure = warning["exposure"]
    assert exposure["status"] == "POTENTIAL_BOM_EXPOSURE", exposure
    assert warning["matched_lgd_district_codes"] == ["1"]
    assert warning["matching_method"] == "EXACT_LGD_DISTRICT_CODE"
    assert warning["resolution_confidence"] == "HIGH"
    assert exposure["affected_component_count"] == 1
    assert exposure["affected_product_count"] == 1
    path = exposure["paths"][0]
    assert path["nodes"][1:3] == [
        "GEOGRAPHY:TEST:DISTRICT:CHENNAI",
        path["supplier_site"]["id"],
    ]
    assert path["supplier_site"]["name"] == "Chennai, Tamil Nadu"
    assert path["component"]["name"] == "Power IC"
    assert path["bom_line"]["node_type"] == "BOM_LINE"
    assert path["finished_product"]["name"] == "Controller"
    assert path["bom_source_reference"] == "customer-bom.csv"
    assert len(path["relationships"]) == 6
    assert all(
        relationship["provenance"]
        for relationship in path["relationships"]
    )
    assert body["summary"]["potential_bom_path_count"] == 1
    assert "exposure" not in feed_warning


def test_state_scope_never_expands_to_all_supplier_sites(monkeypatch, tmp_path) -> None:
    import src.regional_intelligence.router as regional_router
    import src.regional_intelligence.service as regional_service

    workspace_id = "regional-state-test"
    monkeypatch.setenv("SUPPLYBEACON_MASTER_DB_PATH", str(tmp_path / "master.db"))
    monkeypatch.setenv("SUPPLYBEACON_MASTER_WRITE_ENABLED", "true")
    monkeypatch.setattr(
        regional_router,
        "load_current_state",
        lambda: {"graph": None, "events": [], "weather": {}},
    )
    monkeypatch.setattr(
        regional_router,
        "load_india_weather_forecasts",
        lambda graph=None: {"forecast_warnings": [], "source": "test fixture"},
    )
    monkeypatch.setattr(
        regional_router,
        "read_latest_imd_feed",
        lambda: {"warnings": [_warning("Tamil Nadu")], "warning_count": 1, "errors": []},
    )
    monkeypatch.setattr(
        regional_service,
        "load_india_geography",
        lambda path=None: _geography_records(),
    )

    with TestClient(app) as client:
        _import_bom(client, workspace_id)
        response = client.get(f"/regional/india?workspace_id={workspace_id}")

    assert response.status_code == 200, response.text
    body = response.json()
    warning = body["evidence_groups"]["official_warnings"][0]
    assert warning["exposure"]["paths"] == []
    assert warning["exposure"]["status"] == "UNRESOLVED_LOCATION"
    assert any(
        "not expanded to all districts or suppliers" in item["reason"]
        for item in body["unresolved_locations"]
    )
    assert body["summary"]["potential_bom_path_count"] == 0


def test_forecast_reference_remains_distinct_from_actual_imd_warning(monkeypatch) -> None:
    import src.regional_intelligence.service as regional_service

    monkeypatch.setattr(
        regional_service,
        "load_india_geography",
        lambda path=None: _geography_records(),
    )
    monkeypatch.setattr(
        regional_service,
        "build_workspace_graph",
        lambda workspace_id: {
            "nodes": [],
            "edges": [],
            "node_count": 0,
            "edge_count": 0,
            "line_count": 0,
        },
    )
    response = regional_service.build_india_regional_intelligence(
        "forecast-test",
        {"status": "AVAILABLE", "freshness": "FRESH", "warnings": []},
        {"graph": None, "events": [], "weather": {}},
        forecast_feed={
            "source": "fixture",
            "forecast_warnings": [{
                "record_id": "forecast-1",
                "weather_signal": "Heavy rain",
                "meteorological_area": "Tamil Nadu",
                "state_or_ut": "Tamil Nadu",
                "alert_severity": "HIGH",
                "event_start": "2026-12-05T13:00:00+00:00",
                "event_end": "2026-12-05T16:00:00+00:00",
                "event_status": "UPCOMING",
                "source_name": "Test forecast",
                "source_url": "https://example.gov.in/forecast",
            }],
        },
        now=NOW,
    )

    assert response["evidence_groups"]["forecasts"][0]["evidence_type"] == "FORECAST"
    assert response["evidence_groups"]["official_warnings"] == []
    assert response["evidence_groups"]["forecasts"][0]["operational_disruption_confirmed"] is False


def test_regional_get_reads_archive_without_triggering_imd_ingestion(monkeypatch, tmp_path) -> None:
    import src.regional_intelligence.imd_cap as imd_cap
    import src.regional_intelligence.router as regional_router
    import src.regional_intelligence.service as regional_service

    archive_path = tmp_path / "not-created.sqlite3"
    monkeypatch.setenv("SUPPLYBEACON_IMD_CAP_ARCHIVE_PATH", str(archive_path))

    def unexpected_fetch(now=None):
        raise AssertionError("GET attempted feed retrieval")

    monkeypatch.setattr(
        imd_cap,
        "_fetch_feed_uncached",
        unexpected_fetch,
    )
    monkeypatch.setattr(
        regional_router,
        "load_current_state",
        lambda: {"graph": None, "events": [], "weather": {}},
    )
    monkeypatch.setattr(
        regional_router,
        "load_india_weather_forecasts",
        lambda graph=None: {"forecast_warnings": [], "source": "test fixture"},
    )
    monkeypatch.setattr(
        regional_service,
        "load_india_geography",
        lambda path=None: _geography_records(),
    )
    monkeypatch.setattr(
        regional_service,
        "build_workspace_graph",
        lambda workspace_id: {
            "nodes": [],
            "edges": [],
            "node_count": 0,
            "edge_count": 0,
            "line_count": 0,
        },
    )

    response = regional_router.india_regional_intelligence(
        workspace_id="read-only-test",
        state=None,
        district=None,
        severity=None,
        evidence_type=None,
    )

    assert response["sources"]["imd_cap"]["status"] == "UNAVAILABLE"
    assert response["sources"]["imd_cap"]["archive_status"] == "NOT_CREATED"
    assert not archive_path.exists()
