from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone

from src.regional_intelligence.alert_archive import (
    archive_feed_ingestion,
    update_alert_geography_resolution,
)
from src.regional_intelligence.imd_cap import parse_cap_alert

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
FEED_URL = "https://cap-sources.s3.amazonaws.com/in-imd-en/rss.xml"
SENDER = "imd@example.gov.in"


def _cap(
    identifier: str,
    sent: str,
    *,
    message_type: str = "Alert",
    references: str = "",
    cap_status: str = "Actual",
) -> bytes:
    reference_tag = f"<references>{references}</references>" if references else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
  <identifier>{identifier}</identifier>
  <sender>{SENDER}</sender>
  <sent>{sent}</sent>
  {reference_tag}
  <status>{cap_status}</status>
  <msgType>{message_type}</msgType>
  <scope>Public</scope>
  <info>
    <category>Met</category>
    <event>Heavy Rain</event>
    <urgency>Expected</urgency>
    <severity>Severe</severity>
    <certainty>Likely</certainty>
    <onset>2026-12-05T13:00:00+00:00</onset>
    <expires>2026-12-05T16:00:00+00:00</expires>
    <headline>Heavy rain warning</headline>
    <description>Official warning text.</description>
    <area><areaDesc>Chennai</areaDesc></area>
  </info>
</alert>""".encode()


def _ingest(
    monkeypatch,
    tmp_path,
    cap_url: str,
    payload: bytes,
    *,
    feed_payload: bytes | None = None,
) -> dict:
    monkeypatch.setenv("SUPPLYBEACON_IMD_CAP_ARCHIVE_PATH", str(tmp_path / "imd.sqlite3"))
    parsed = parse_cap_alert(
        payload,
        cap_url,
        now=NOW,
        retrieved_at=NOW,
    )
    return archive_feed_ingestion(
        source_url=FEED_URL,
        retrieved_at=NOW.isoformat(),
        last_build_at=NOW.isoformat(),
        freshness="FRESH",
        status="AVAILABLE",
        feed_payload=feed_payload or f"<rss>{cap_url}</rss>".encode(),
        warnings=[parsed],
        cap_payloads={cap_url: payload},
        errors=[],
    )


def _lifecycle(tmp_path, identifier: str, sent_at: str) -> str:
    with sqlite3.connect(tmp_path / "imd.sqlite3") as connection:
        row = connection.execute(
            "SELECT lifecycle_status FROM alert_messages WHERE identifier = ? AND sent_at = ?",
            (identifier, sent_at),
        ).fetchone()
    return row[0]


def test_archive_preserves_exact_source_payload_and_deduplicates_repeated_ingestion(
    monkeypatch, tmp_path
) -> None:
    url = "https://cap-sources.s3.amazonaws.com/in-imd-en/alert.xml"
    payload = _cap("alert-1", "2026-12-05T11:00:00+00:00")
    first = _ingest(monkeypatch, tmp_path, url, payload)
    repeated = _ingest(monkeypatch, tmp_path, url, payload)

    assert first["new_alert_message_count"] == 1
    assert repeated["new_alert_message_count"] == 0
    assert repeated["archived_alert_count"] == 1
    assert repeated["archived_payload_count"] == 2
    assert repeated["alert_lifecycle"][("alert-1", "2026-12-05T11:00:00+00:00")]["lifecycle_status"] == "ACTIVE"

    with sqlite3.connect(tmp_path / "imd.sqlite3") as connection:
        stored = connection.execute(
            "SELECT payload FROM source_payloads WHERE source_url = ?",
            (url,),
        ).fetchone()[0]
        digest = connection.execute(
            "SELECT payload_sha256 FROM source_payloads WHERE source_url = ?",
            (url,),
        ).fetchone()[0]
    assert stored == payload
    assert digest == hashlib.sha256(payload).hexdigest()


def test_update_supersedes_and_cancel_retracts_referenced_alert(monkeypatch, tmp_path) -> None:
    alert_url = "https://cap-sources.s3.amazonaws.com/in-imd-en/alert.xml"
    update_url = "https://cap-sources.s3.amazonaws.com/in-imd-en/update.xml"
    cancel_url = "https://cap-sources.s3.amazonaws.com/in-imd-en/cancel.xml"
    alert_payload = _cap("alert-1", "2026-12-05T11:00:00+00:00")
    update_payload = _cap(
        "alert-2",
        "2026-12-05T11:30:00+00:00",
        message_type="Update",
        references=f"{SENDER},alert-1,2026-12-05T11:00:00+00:00",
    )
    cancel_payload = _cap(
        "alert-3",
        "2026-12-05T11:45:00+00:00",
        message_type="Cancel",
        references=f"{SENDER},alert-2,2026-12-05T11:30:00+00:00",
    )

    _ingest(monkeypatch, tmp_path, alert_url, alert_payload)
    update = _ingest(
        monkeypatch, tmp_path, update_url, update_payload,
    )
    assert _lifecycle(tmp_path, "alert-1", "2026-12-05T11:00:00+00:00") == "SUPERSEDED"
    assert update["alert_lifecycle"][("alert-2", "2026-12-05T11:30:00+00:00")]["lifecycle_status"] == "ACTIVE"

    cancel = _ingest(
        monkeypatch, tmp_path, cancel_url, cancel_payload,
    )
    assert _lifecycle(tmp_path, "alert-2", "2026-12-05T11:30:00+00:00") == "CANCELLED"
    assert cancel["alert_lifecycle"][("alert-3", "2026-12-05T11:45:00+00:00")]["lifecycle_status"] == "CANCELLATION"


def test_archived_message_retains_resolved_geography_without_workspace_data(
    monkeypatch, tmp_path
) -> None:
    url = "https://cap-sources.s3.amazonaws.com/in-imd-en/alert.xml"
    payload = _cap("alert-1", "2026-12-05T11:00:00+00:00")
    _ingest(monkeypatch, tmp_path, url, payload)

    updated = update_alert_geography_resolution(
        identifier="alert-1",
        sent_at="2026-12-05T11:00:00+00:00",
        resolution={
            "matched_lgd_district_codes": ["1"],
            "matching_method": "EXACT_LGD_DISTRICT_CODE",
            "resolution_confidence": "HIGH",
        },
    )
    assert updated is True
    with sqlite3.connect(tmp_path / "imd.sqlite3") as connection:
        stored = connection.execute(
            "SELECT parsed_json FROM alert_messages WHERE identifier = 'alert-1'"
        ).fetchone()[0]
    assert '"matched_lgd_district_codes":["1"]' in stored
    assert "workspace_id" not in stored


def test_out_of_order_update_and_cancel_messages_reconcile_lifecycle(monkeypatch, tmp_path) -> None:
    alert_url = "https://cap-sources.s3.amazonaws.com/in-imd-en/alert.xml"
    update_url = "https://cap-sources.s3.amazonaws.com/in-imd-en/update.xml"
    cancel_url = "https://cap-sources.s3.amazonaws.com/in-imd-en/cancel.xml"
    alert = _cap("alert-1", "2026-12-05T11:00:00+00:00")
    update = _cap(
        "alert-2",
        "2026-12-05T11:30:00+00:00",
        message_type="Update",
        references=f"{SENDER},alert-1,2026-12-05T11:00:00+00:00",
    )
    cancel = _cap(
        "alert-3",
        "2026-12-05T11:45:00+00:00",
        message_type="Cancel",
        references=f"{SENDER},alert-2,2026-12-05T11:30:00+00:00",
    )

    _ingest(monkeypatch, tmp_path, cancel_url, cancel)
    _ingest(monkeypatch, tmp_path, update_url, update)
    _ingest(monkeypatch, tmp_path, alert_url, alert)

    assert _lifecycle(tmp_path, "alert-1", "2026-12-05T11:00:00+00:00") == "SUPERSEDED"
    assert _lifecycle(tmp_path, "alert-2", "2026-12-05T11:30:00+00:00") == "CANCELLED"
    assert _lifecycle(tmp_path, "alert-3", "2026-12-05T11:45:00+00:00") == "CANCELLATION"


def test_test_status_cancel_does_not_cancel_actual_alert(monkeypatch, tmp_path) -> None:
    alert_url = "https://cap-sources.s3.amazonaws.com/in-imd-en/alert.xml"
    cancel_url = "https://cap-sources.s3.amazonaws.com/in-imd-en/cancel-test.xml"
    alert = _cap("alert-1", "2026-12-05T11:00:00+00:00")
    test_cancel = _cap(
        "test-cancel",
        "2026-12-05T11:45:00+00:00",
        message_type="Cancel",
        references=f"{SENDER},alert-1,2026-12-05T11:00:00+00:00",
        cap_status="Test",
    )

    _ingest(monkeypatch, tmp_path, alert_url, alert)
    _ingest(monkeypatch, tmp_path, cancel_url, test_cancel)

    assert _lifecycle(tmp_path, "alert-1", "2026-12-05T11:00:00+00:00") == "ACTIVE"


def test_late_arriving_older_update_does_not_override_a_newer_cancel(
    monkeypatch, tmp_path
) -> None:
    alert_url = "https://cap-sources.s3.amazonaws.com/in-imd-en/alert.xml"
    update_url = "https://cap-sources.s3.amazonaws.com/in-imd-en/update.xml"
    cancel_url = "https://cap-sources.s3.amazonaws.com/in-imd-en/cancel.xml"
    alert = _cap("alert-1", "2026-12-05T11:00:00+00:00")
    update = _cap(
        "alert-2",
        "2026-12-05T11:30:00+00:00",
        message_type="Update",
        references=f"{SENDER},alert-1,2026-12-05T11:00:00+00:00",
    )
    cancel = _cap(
        "alert-3",
        "2026-12-05T11:45:00+00:00",
        message_type="Cancel",
        references=f"{SENDER},alert-1,2026-12-05T11:00:00+00:00",
    )

    _ingest(monkeypatch, tmp_path, alert_url, alert)
    _ingest(monkeypatch, tmp_path, cancel_url, cancel)
    _ingest(monkeypatch, tmp_path, update_url, update)

    assert _lifecycle(tmp_path, "alert-1", "2026-12-05T11:00:00+00:00") == "CANCELLED"
