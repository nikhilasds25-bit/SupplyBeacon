from __future__ import annotations

import argparse
import logging
import os
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable

from src.regional_intelligence.alert_archive import (
    AlertArchiveError,
    IngestionAlreadyRunning,
    begin_ingestion,
    backup_archive,
    finish_ingestion,
)
from src.regional_intelligence.imd_cap import _fetch_feed_uncached

logger = logging.getLogger("uvicorn.error")
DEFAULT_POLL_INTERVAL_SECONDS = 900
MIN_POLL_INTERVAL_SECONDS = 60
MAX_POLL_INTERVAL_SECONDS = 86400
MAX_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = (1, 2)
LOCK_RETRY_SECONDS = 30


def configured_poll_interval() -> int:
    value = os.getenv(
        "SUPPLYBEACON_IMD_POLL_INTERVAL_SECONDS",
        str(DEFAULT_POLL_INTERVAL_SECONDS),
    )
    try:
        interval = int(value)
    except ValueError as exc:
        raise ValueError(
            "SUPPLYBEACON_IMD_POLL_INTERVAL_SECONDS must be an integer."
        ) from exc
    if not MIN_POLL_INTERVAL_SECONDS <= interval <= MAX_POLL_INTERVAL_SECONDS:
        raise ValueError(
            "SUPPLYBEACON_IMD_POLL_INTERVAL_SECONDS must be between "
            f"{MIN_POLL_INTERVAL_SECONDS} and {MAX_POLL_INTERVAL_SECONDS}."
        )
    return interval


def run_imd_ingestion_once(
    *,
    now: datetime | None = None,
    fetch: Callable[..., dict[str, Any]] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Fetch, archive, and record one bounded IMD ingestion run."""
    retrieve = fetch or _fetch_feed_uncached
    wait = sleep or time.sleep
    started_at = datetime.now(timezone.utc)
    try:
        run_id, owner_token = begin_ingestion(started_at=started_at.isoformat())
    except IngestionAlreadyRunning:
        logger.info("imd_cap_ingestion_skipped reason=already_running")
        return {"status": "SKIPPED", "reason": "already_running"}

    result: dict[str, Any] = {}
    error: str | None = None
    succeeded = False
    retry_count = 0
    try:
        for attempt in range(MAX_ATTEMPTS):
            result = retrieve(now=now)
            status = str(result.get("status") or "UNAVAILABLE")
            archive_status = result.get("archive_status")
            if status in {"AVAILABLE", "STALE"} and archive_status != "UNAVAILABLE":
                succeeded = True
                break

            errors = result.get("errors") or ["IMD CAP retrieval was unavailable."]
            error = "; ".join(str(item) for item in errors)
            retryable = bool(result.get("retryable")) or archive_status == "UNAVAILABLE"
            if not retryable or attempt == MAX_ATTEMPTS - 1:
                break
            delay = RETRY_BACKOFF_SECONDS[min(attempt, len(RETRY_BACKOFF_SECONDS) - 1)]
            retry_count += 1
            logger.warning(
                "imd_cap_ingestion_retry attempt=%d max_attempts=%d delay_seconds=%d error=%s",
                attempt + 1,
                MAX_ATTEMPTS,
                delay,
                error,
            )
            wait(delay)

        if succeeded:
            error = None
        elif not error:
            error = "IMD CAP feed retrieval did not produce an archived result."
    except Exception as exc:
        error = f"IMD CAP ingestion failed: {exc}"
        logger.exception("imd_cap_ingestion_run_failed run_id=%s", run_id)
    finally:
        finish_ingestion(
            run_id=run_id,
            owner_token=owner_token,
            completed_at=datetime.now(timezone.utc).isoformat(),
            succeeded=succeeded,
            freshness=str(result.get("freshness") or "UNKNOWN") if succeeded else "UNKNOWN",
            last_build_at=result.get("last_build_at") if succeeded else None,
            retrieval_id=result.get("archive_retrieval_id") if succeeded else None,
            new_alert_count=int(result.get("new_alert_count") or 0) if succeeded else 0,
            updated_alert_count=int(result.get("updated_alert_count") or 0) if succeeded else 0,
            cancelled_alert_count=int(result.get("cancelled_alert_count") or 0) if succeeded else 0,
            retry_count=retry_count,
            error=error,
        )

    result["ingestion_run"] = {
        "run_id": run_id,
        "status": "SUCCEEDED" if succeeded else "FAILED",
        "retry_count": retry_count,
        "last_error": error,
    }
    logger.info(
        "imd_cap_ingestion_completed run_id=%d status=%s freshness=%s retries=%d",
        run_id,
        "SUCCEEDED" if succeeded else "FAILED",
        result.get("freshness", "UNKNOWN"),
        retry_count,
    )
    return result


def run_imd_ingestion_loop(
    *,
    interval_seconds: int | None = None,
    stop_event: threading.Event | None = None,
) -> None:
    interval = (
        configured_poll_interval()
        if interval_seconds is None else interval_seconds
    )
    if not MIN_POLL_INTERVAL_SECONDS <= interval <= MAX_POLL_INTERVAL_SECONDS:
        raise ValueError(
            f"Polling interval must be between {MIN_POLL_INTERVAL_SECONDS} "
            f"and {MAX_POLL_INTERVAL_SECONDS} seconds."
        )
    stopping = stop_event or threading.Event()
    logger.info("imd_cap_worker_started interval_seconds=%d", interval)
    while not stopping.is_set():
        next_delay = interval
        try:
            result = run_imd_ingestion_once()
            if result.get("status") == "SKIPPED":
                next_delay = LOCK_RETRY_SECONDS
        except AlertArchiveError:
            logger.exception("imd_cap_worker_archive_error")
            next_delay = LOCK_RETRY_SECONDS
        stopping.wait(next_delay)


def _backup_keep_count() -> int:
    raw = os.getenv("SUPPLYBEACON_IMD_CAP_BACKUP_KEEP", "7")
    try:
        count = int(raw)
    except ValueError as exc:
        raise ValueError("SUPPLYBEACON_IMD_CAP_BACKUP_KEEP must be an integer.") from exc
    if count < 1:
        raise ValueError("SUPPLYBEACON_IMD_CAP_BACKUP_KEEP must be at least 1.")
    return count


def main() -> int:
    parser = argparse.ArgumentParser(
        description="IMD CAP ingestion maintenance; continuous polling runs in the API service."
    )
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--once", action="store_true", help="Run one ingestion and exit.")
    operation.add_argument("--backup", action="store_true", help="Create and rotate a consistent archive backup.")
    args = parser.parse_args()
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

    if args.backup:
        destination = backup_archive(keep=_backup_keep_count())
        logger.info("imd_cap_backup_created path=%s", destination)
        return 0
    if args.once:
        result = run_imd_ingestion_once()
        return 1 if result.get("ingestion_run", {}).get("status") == "FAILED" else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
