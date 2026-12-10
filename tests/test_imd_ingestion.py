from __future__ import annotations

import threading
from datetime import datetime, timezone
from pathlib import Path

from src.regional_intelligence.alert_archive import (
    backup_archive,
    read_latest_imd_feed,
)
from src.regional_intelligence.imd_cap import (
    DEFAULT_IMD_CAP_FEED_URL,
    _archive_feed_result,
    parse_imd_rss,
)
from src.regional_intelligence.imd_ingestion import run_imd_ingestion_once

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
CAP_URL = "https://cap-sources.s3.amazonaws.com/in-imd-en/test.xml"


def _cap(
    identifier: str = "alert-1",
    *,
    sent: str = "2026-12-05T11:00:00+00:00",
    message_type: str = "Alert",
    references: str = "",
) -> bytes:
    references_tag = f"<references>{references}</references>" if references else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
  <identifier>{identifier}</identifier>
  <sender>imd@example.gov.in</sender>
  <sent>{sent}</sent>{references_tag}
  <status>Actual</status><msgType>{message_type}</msgType><scope>Public</scope>
  <info><category>Met</category><event>Heavy rain</event>
    <severity>Severe</severity><onset>2026-12-05T11:00:00+00:00</onset>
    <expires>2026-12-05T16:00:00+00:00</expires>
    <headline>Heavy rain warning</headline><description>Fixture warning.</description>
    <area><areaDesc>Chennai</areaDesc></area>
  </info>
</alert>""".encode()


def _feed_result(
    *,
    stale: bool = False,
    identifier: str = "alert-1",
    sent: str = "2026-12-05T11:00:00+00:00",
    message_type: str = "Alert",
    references: str = "",
) -> dict:
    build_date = (
        "Sun, 27 Sep 2026 07:56:07 +0000"
        if stale else "Sat, 05 Dec 2026 12:00:00 +0000"
    )
    cap = _cap(
        identifier,
        sent=sent,
        message_type=message_type,
        references=references,
    )
    payload = f"""<rss version="2.0"><channel>
      <lastBuildDate>{build_date}</lastBuildDate><item>
      <title>Heavy rain warning</title><link>{CAP_URL}</link></item>
    </channel></rss>""".encode()
    parsed = parse_imd_rss(
        payload,
        feed_url=DEFAULT_IMD_CAP_FEED_URL,
        fetched_at=NOW,
        now=NOW,
        cap_documents={CAP_URL: cap},
    )
    return _archive_feed_result(parsed, payload, {CAP_URL: cap})


def _configure_archive(monkeypatch, tmp_path: Path) -> Path:
    archive_path = tmp_path / "imd.sqlite3"
    monkeypatch.setenv("SUPPLYBEACON_IMD_CAP_ARCHIVE_PATH", str(archive_path))
    return archive_path


def test_worker_deduplicates_polling_and_records_health(monkeypatch, tmp_path) -> None:
    _configure_archive(monkeypatch, tmp_path)

    first = run_imd_ingestion_once(now=NOW, fetch=lambda now=None: _feed_result())
    second = run_imd_ingestion_once(now=NOW, fetch=lambda now=None: _feed_result())

    assert first["ingestion_run"]["status"] == "SUCCEEDED"
    assert first["new_alert_count"] == 1
    assert second["ingestion_run"]["status"] == "SUCCEEDED"
    assert second["new_alert_count"] == 0
    feed = read_latest_imd_feed(now=NOW)
    health = feed["ingestion_health"]
    assert health["last_attempted_at"]
    assert health["last_successful_at"]
    assert health["freshness"] == "FRESH"
    assert health["new_alert_count"] == 0
    assert health["archive_size_bytes"] > 0
    assert feed["warning_count"] == 1


def test_stale_feed_is_a_successful_retrieval_but_remains_stale(monkeypatch, tmp_path) -> None:
    _configure_archive(monkeypatch, tmp_path)

    result = run_imd_ingestion_once(fetch=lambda now=None: _feed_result(stale=True))
    stored = read_latest_imd_feed()

    assert result["status"] == "STALE"
    assert stored["status"] == "STALE"
    assert stored["freshness"] == "STALE"
    assert stored["warnings"][0]["source_feed_freshness"] == "STALE"
    assert stored["ingestion_health"]["last_successful_at"]


def test_archived_freshness_ages_out_without_another_worker_poll(monkeypatch, tmp_path) -> None:
    _configure_archive(monkeypatch, tmp_path)
    run_imd_ingestion_once(fetch=lambda now=None: _feed_result())

    aged = read_latest_imd_feed(now=NOW.replace(day=7))

    assert aged["status"] == "STALE"
    assert aged["freshness"] == "STALE"
    assert aged["warnings"][0]["source_feed_freshness"] == "STALE"


def test_worker_health_counts_alert_updates_and_cancellations(monkeypatch, tmp_path) -> None:
    _configure_archive(monkeypatch, tmp_path)
    sender = "imd@example.gov.in"
    run_imd_ingestion_once(fetch=lambda now=None: _feed_result())
    updated = run_imd_ingestion_once(fetch=lambda now=None: _feed_result(
        identifier="alert-2",
        sent="2026-12-05T11:30:00+00:00",
        message_type="Update",
        references=f"{sender},alert-1,2026-12-05T11:00:00+00:00",
    ))
    cancelled = run_imd_ingestion_once(fetch=lambda now=None: _feed_result(
        identifier="alert-3",
        sent="2026-12-05T11:45:00+00:00",
        message_type="Cancel",
        references=f"{sender},alert-2,2026-12-05T11:30:00+00:00",
    ))

    health = read_latest_imd_feed()["ingestion_health"]
    assert updated["updated_alert_count"] == 1
    assert cancelled["cancelled_alert_count"] == 1
    assert health["new_alert_count"] == 0
    assert health["updated_alert_count"] == 0
    assert health["cancelled_alert_count"] == 1


def test_network_failure_retries_with_bounded_backoff_and_records_error(
    monkeypatch, tmp_path
) -> None:
    _configure_archive(monkeypatch, tmp_path)
    calls = []
    delays = []

    def retrieve(now=None):
        calls.append(now)
        if len(calls) < 3:
            return {
                "status": "UNAVAILABLE",
                "freshness": "UNKNOWN",
                "errors": ["temporary network failure"],
                "retryable": True,
            }
        return _feed_result()

    result = run_imd_ingestion_once(fetch=retrieve, sleep=delays.append)

    assert result["ingestion_run"]["status"] == "SUCCEEDED"
    assert len(calls) == 3
    assert delays == [1, 2]
    assert read_latest_imd_feed()["ingestion_health"]["last_error"] is None


def test_non_retryable_access_denial_is_not_retried(monkeypatch, tmp_path) -> None:
    _configure_archive(monkeypatch, tmp_path)
    calls = []

    def denied(now=None):
        calls.append(now)
        return {
            "status": "UNAVAILABLE",
            "freshness": "UNKNOWN",
            "errors": ["HTTP 401"],
            "retryable": False,
        }

    result = run_imd_ingestion_once(fetch=denied, sleep=lambda _: None)
    health = read_latest_imd_feed()["ingestion_health"]

    assert result["ingestion_run"]["status"] == "FAILED"
    assert len(calls) == 1
    assert health["last_status"] == "FAILED"
    assert health["last_error"] == "HTTP 401"
    assert health["last_successful_at"] is None


def test_failed_poll_preserves_last_feed_as_noncurrent_evidence(monkeypatch, tmp_path) -> None:
    _configure_archive(monkeypatch, tmp_path)
    run_imd_ingestion_once(fetch=lambda now=None: _feed_result())

    failed = run_imd_ingestion_once(fetch=lambda now=None: {
        "status": "UNAVAILABLE",
        "freshness": "UNKNOWN",
        "errors": ["HTTP 401"],
        "retryable": False,
    })
    retained = read_latest_imd_feed()

    assert failed["ingestion_run"]["status"] == "FAILED"
    assert retained["status"] == "UNAVAILABLE"
    assert retained["freshness"] == "UNKNOWN"
    assert retained["warnings"][0]["source_feed_freshness"] == "UNKNOWN"
    assert retained["ingestion_health"]["last_successful_at"]
    assert retained["ingestion_health"]["last_error"] == "HTTP 401"


def test_cross_process_lease_prevents_overlapping_runs(monkeypatch, tmp_path) -> None:
    _configure_archive(monkeypatch, tmp_path)
    entered_fetch = threading.Event()
    release_fetch = threading.Event()
    first_result = []

    def blocking_fetch(now=None):
        entered_fetch.set()
        assert release_fetch.wait(5)
        return _feed_result()

    worker = threading.Thread(
        target=lambda: first_result.append(
            run_imd_ingestion_once(fetch=blocking_fetch)
        )
    )
    worker.start()
    assert entered_fetch.wait(5)
    overlapping = run_imd_ingestion_once(fetch=lambda now=None: _feed_result())
    release_fetch.set()
    worker.join(5)

    assert not worker.is_alive()
    assert overlapping == {"status": "SKIPPED", "reason": "already_running"}
    assert first_result[0]["ingestion_run"]["status"] == "SUCCEEDED"


def test_consistent_backup_can_be_opened_as_recovery_copy(monkeypatch, tmp_path) -> None:
    archive_path = _configure_archive(monkeypatch, tmp_path)
    run_imd_ingestion_once(fetch=lambda now=None: _feed_result())

    backup_dir = tmp_path / "backups"
    backup_archive(backup_dir=backup_dir, keep=2)
    backup_archive(backup_dir=backup_dir, keep=2)
    backup = backup_archive(backup_dir=backup_dir, keep=2)

    assert backup.is_file()
    assert len(list(backup_dir.glob("imd_cap_archive_*.sqlite3"))) == 2
    monkeypatch.setenv("SUPPLYBEACON_IMD_CAP_ARCHIVE_PATH", str(backup))
    recovered = read_latest_imd_feed()
    assert recovered["warning_count"] == 1
    assert recovered["warnings"][0]["record_id"] == "alert-1"
    assert archive_path.is_file()


def test_regional_reader_does_not_create_archive_or_fetch_feed(monkeypatch, tmp_path) -> None:
    archive_path = tmp_path / "not-created.sqlite3"
    monkeypatch.setenv("SUPPLYBEACON_IMD_CAP_ARCHIVE_PATH", str(archive_path))

    result = read_latest_imd_feed()

    assert result["status"] == "UNAVAILABLE"
    assert result["archive_status"] == "NOT_CREATED"
    assert not archive_path.exists()
