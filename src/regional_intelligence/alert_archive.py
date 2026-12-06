from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from contextlib import closing
from pathlib import Path
from typing import Any
from uuid import uuid4


BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_ARCHIVE_PATH = BASE_DIR / "data" / "persistent" / "imd_cap_archive.sqlite3"
FEED_STALE_AFTER = timedelta(hours=24)
_ARCHIVE_LOCK = threading.RLock()


class AlertArchiveError(RuntimeError):
    """Source evidence could not be preserved in the local IMD archive."""


class IngestionAlreadyRunning(RuntimeError):
    """Another process currently owns the IMD ingestion lease."""


def _archive_path() -> Path:
    return Path(
        os.getenv("SUPPLYBEACON_IMD_CAP_ARCHIVE_PATH", str(DEFAULT_ARCHIVE_PATH))
    ).expanduser()


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS source_payloads (
            source_url TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL,
            payload_type TEXT NOT NULL,
            content_type TEXT NOT NULL,
            payload BLOB NOT NULL,
            first_retrieved_at TEXT NOT NULL,
            last_retrieved_at TEXT NOT NULL,
            retrieval_count INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY (source_url, payload_sha256)
        );
        CREATE TABLE IF NOT EXISTS payload_retrievals (
            retrieval_id INTEGER NOT NULL,
            source_url TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL,
            payload_type TEXT NOT NULL,
            retrieved_at TEXT NOT NULL,
            PRIMARY KEY (retrieval_id, source_url, payload_sha256)
        );
        CREATE TABLE IF NOT EXISTS feed_retrievals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_url TEXT NOT NULL,
            retrieved_at TEXT NOT NULL,
            last_build_at TEXT,
            freshness TEXT NOT NULL,
            status TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL,
            warning_count INTEGER NOT NULL,
            errors_json TEXT NOT NULL,
            FOREIGN KEY (source_url, payload_sha256)
                REFERENCES source_payloads(source_url, payload_sha256)
        );
        CREATE TABLE IF NOT EXISTS alert_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            identifier TEXT NOT NULL,
            sender TEXT,
            sent_at TEXT NOT NULL,
            message_type TEXT NOT NULL,
            cap_status TEXT NOT NULL,
            scope TEXT NOT NULL,
            source_url TEXT NOT NULL,
            retrieved_at TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL,
            references_json TEXT NOT NULL,
            parsed_json TEXT NOT NULL,
            lifecycle_status TEXT NOT NULL,
            lifecycle_reason TEXT,
            UNIQUE(identifier, sent_at, payload_sha256),
            FOREIGN KEY (source_url, payload_sha256)
                REFERENCES source_payloads(source_url, payload_sha256)
        );
        CREATE INDEX IF NOT EXISTS idx_alert_messages_identifier
            ON alert_messages(identifier, sender, sent_at);
        CREATE TABLE IF NOT EXISTS alert_references (
            message_id INTEGER NOT NULL,
            referenced_identifier TEXT NOT NULL,
            referenced_sender TEXT,
            referenced_sent_at TEXT,
            PRIMARY KEY (
                message_id, referenced_identifier,
                referenced_sender, referenced_sent_at
            ),
            FOREIGN KEY (message_id) REFERENCES alert_messages(id)
        );
        CREATE INDEX IF NOT EXISTS idx_alert_references_target
            ON alert_references(
                referenced_identifier, referenced_sender, referenced_sent_at
            );
        CREATE TABLE IF NOT EXISTS ingestion_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            status TEXT NOT NULL,
            freshness TEXT,
            new_alert_count INTEGER NOT NULL DEFAULT 0,
            updated_alert_count INTEGER NOT NULL DEFAULT 0,
            cancelled_alert_count INTEGER NOT NULL DEFAULT 0,
            retry_count INTEGER NOT NULL DEFAULT 0,
            archive_size_bytes INTEGER NOT NULL DEFAULT 0,
            error TEXT
        );
        CREATE TABLE IF NOT EXISTS ingestion_health (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            last_attempted_at TEXT,
            last_successful_at TEXT,
            last_status TEXT NOT NULL DEFAULT 'NEVER_RUN',
            freshness TEXT NOT NULL DEFAULT 'UNKNOWN',
            last_build_at TEXT,
            new_alert_count INTEGER NOT NULL DEFAULT 0,
            updated_alert_count INTEGER NOT NULL DEFAULT 0,
            cancelled_alert_count INTEGER NOT NULL DEFAULT 0,
            archive_size_bytes INTEGER NOT NULL DEFAULT 0,
            last_error TEXT,
            last_run_id INTEGER,
            last_retrieval_id INTEGER
        );
        CREATE TABLE IF NOT EXISTS ingestion_lock (
            lock_name TEXT PRIMARY KEY,
            owner_token TEXT NOT NULL,
            lease_expires_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS feed_items (
            retrieval_id INTEGER NOT NULL,
            item_index INTEGER NOT NULL,
            parsed_json TEXT NOT NULL,
            message_id INTEGER,
            PRIMARY KEY (retrieval_id, item_index),
            FOREIGN KEY (retrieval_id) REFERENCES feed_retrievals(id),
            FOREIGN KEY (message_id) REFERENCES alert_messages(id)
        );
        """
    )
    return connection


def _archive_size(path: Path) -> int:
    total = 0
    for candidate in (path, Path(f"{path}-wal"), Path(f"{path}-shm")):
        try:
            total += candidate.stat().st_size
        except FileNotFoundError:
            continue
    return total


def begin_ingestion(
    *,
    started_at: str,
    lease_seconds: int = 300,
) -> tuple[int, str]:
    """Atomically acquire the cross-process lease and record an attempt."""
    owner_token = uuid4().hex
    try:
        with closing(_connect(_archive_path())) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            current = connection.execute(
                "SELECT owner_token, lease_expires_at FROM ingestion_lock WHERE lock_name = 'imd_cap'"
            ).fetchone()
            if current is not None:
                try:
                    expires_at = datetime.fromisoformat(
                        str(current["lease_expires_at"]).replace("Z", "+00:00")
                    )
                except ValueError:
                    expires_at = datetime.min.replace(tzinfo=timezone.utc)
                if expires_at > datetime.now(timezone.utc):
                    raise IngestionAlreadyRunning("IMD CAP ingestion is already running.")
            expires_at = datetime.now(timezone.utc) + timedelta(seconds=lease_seconds)
            connection.execute(
                """
                INSERT INTO ingestion_lock (lock_name, owner_token, lease_expires_at)
                VALUES ('imd_cap', ?, ?)
                ON CONFLICT(lock_name) DO UPDATE SET
                    owner_token = excluded.owner_token,
                    lease_expires_at = excluded.lease_expires_at
                """,
                (owner_token, expires_at.isoformat()),
            )
            cursor = connection.execute(
                "INSERT INTO ingestion_runs (started_at, status) VALUES (?, 'RUNNING')",
                (started_at,),
            )
            run_id = int(cursor.lastrowid)
            connection.execute(
                """
                INSERT INTO ingestion_health (id, last_attempted_at, last_status, last_run_id)
                VALUES (1, ?, 'RUNNING', ?)
                ON CONFLICT(id) DO UPDATE SET
                    last_attempted_at = excluded.last_attempted_at,
                    last_status = 'RUNNING',
                    last_run_id = excluded.last_run_id
                """,
                (started_at, run_id),
            )
            return run_id, owner_token
    except IngestionAlreadyRunning:
        raise
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise AlertArchiveError(f"IMD ingestion state could not be recorded: {exc}") from exc


def finish_ingestion(
    *,
    run_id: int,
    owner_token: str,
    completed_at: str,
    succeeded: bool,
    freshness: str = "UNKNOWN",
    last_build_at: str | None = None,
    retrieval_id: int | None = None,
    new_alert_count: int = 0,
    updated_alert_count: int = 0,
    cancelled_alert_count: int = 0,
    retry_count: int = 0,
    error: str | None = None,
) -> None:
    """Persist health metrics and release the lease for a completed run."""
    path = _archive_path()
    status = "SUCCEEDED" if succeeded else "FAILED"
    try:
        size_bytes = _archive_size(path)
        with closing(_connect(path)) as connection, connection:
            connection.execute(
                """
                UPDATE ingestion_runs
                SET completed_at = ?, status = ?, freshness = ?,
                    new_alert_count = ?, updated_alert_count = ?,
                    cancelled_alert_count = ?, retry_count = ?,
                    archive_size_bytes = ?, error = ?
                WHERE id = ?
                """,
                (
                    completed_at, status, freshness, new_alert_count,
                    updated_alert_count, cancelled_alert_count, retry_count,
                    size_bytes, error, run_id,
                ),
            )
            connection.execute(
                """
                UPDATE ingestion_health
                SET last_successful_at = CASE WHEN ? THEN ? ELSE last_successful_at END,
                    last_status = ?, freshness = CASE WHEN ? THEN ? ELSE 'UNKNOWN' END,
                    last_build_at = CASE WHEN ? THEN ? ELSE last_build_at END,
                    new_alert_count = ?, updated_alert_count = ?,
                    cancelled_alert_count = ?, archive_size_bytes = ?,
                    last_error = ?, last_run_id = ?,
                    last_retrieval_id = CASE WHEN ? THEN ? ELSE last_retrieval_id END
                WHERE id = 1 AND last_run_id = ?
                """,
                (
                    int(succeeded), completed_at, status,
                    int(succeeded), freshness,
                    int(succeeded), last_build_at,
                    new_alert_count, updated_alert_count, cancelled_alert_count,
                    size_bytes, error, run_id, int(succeeded), retrieval_id, run_id,
                ),
            )
            connection.execute(
                "DELETE FROM ingestion_lock WHERE lock_name = 'imd_cap' AND owner_token = ?",
                (owner_token,),
            )
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise AlertArchiveError(f"IMD ingestion health could not be recorded: {exc}") from exc


def read_latest_imd_feed(*, now: datetime | None = None) -> dict[str, Any]:
    """Read the latest archived feed and health metrics without creating or changing the archive."""
    path = _archive_path()
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("IMD feed read time must include a timezone.")
    current_time = current_time.astimezone(timezone.utc)
    if not path.is_file():
        return {
            "provider": "IMD_CAP_RSS",
            "source_name": "India Meteorological Department (IMD)",
            "source_url": "https://cap-sources.s3.amazonaws.com/in-imd-en/rss.xml",
            "status": "UNAVAILABLE",
            "freshness": "UNKNOWN",
            "fetched_at": None,
            "last_build_at": None,
            "warning_count": 0,
            "warnings": [],
            "errors": ["Scheduled IMD ingestion has not produced an archived feed yet."],
            "truncated": False,
            "archive_status": "NOT_CREATED",
        }
    try:
        uri = f"file:{path.resolve().as_posix()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as connection:
            connection.row_factory = sqlite3.Row
            tables = {
                row["name"]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            if "feed_retrievals" not in tables:
                raise sqlite3.DatabaseError("IMD archive schema is unavailable.")
            latest = connection.execute(
                "SELECT * FROM feed_retrievals ORDER BY id DESC LIMIT 1"
            ).fetchone()
            health = (
                connection.execute("SELECT * FROM ingestion_health WHERE id = 1").fetchone()
                if "ingestion_health" in tables else None
            )
            if latest is None:
                result: dict[str, Any] = {
                    "provider": "IMD_CAP_RSS",
                    "source_name": "India Meteorological Department (IMD)",
                    "source_url": "https://cap-sources.s3.amazonaws.com/in-imd-en/rss.xml",
                    "status": "UNAVAILABLE",
                    "freshness": "UNKNOWN",
                    "fetched_at": None,
                    "last_build_at": None,
                    "warning_count": 0,
                    "warnings": [],
                    "errors": ["No archived IMD feed retrieval is available."],
                    "truncated": False,
                    "archive_status": "AVAILABLE",
                }
            else:
                freshness = str(latest["freshness"]).upper()
                last_build_at = latest["last_build_at"]
                if last_build_at:
                    try:
                        build_time = datetime.fromisoformat(
                            str(last_build_at).replace("Z", "+00:00")
                        )
                        if build_time.tzinfo is None or build_time.utcoffset() is None:
                            freshness = "UNKNOWN"
                        else:
                            age = current_time - build_time.astimezone(timezone.utc)
                            freshness = (
                                "FRESH"
                                if timedelta(minutes=-5) <= age <= FEED_STALE_AFTER
                                else "STALE"
                            )
                    except ValueError:
                        freshness = "UNKNOWN"
                else:
                    freshness = "UNKNOWN"
                result = {
                    "provider": "IMD_CAP_RSS",
                    "source_name": "India Meteorological Department (IMD)",
                    "source_url": str(latest["source_url"]),
                    "status": "AVAILABLE" if freshness == "FRESH" else freshness,
                    "freshness": freshness,
                    "fetched_at": str(latest["retrieved_at"]),
                    "last_build_at": latest["last_build_at"],
                    "warning_count": int(latest["warning_count"]),
                    "warnings": [],
                    "errors": json.loads(str(latest["errors_json"])),
                    "truncated": False,
                    "archive_status": "AVAILABLE",
                    "archive_retrieval_id": int(latest["id"]),
                    "feed_payload_sha256": str(latest["payload_sha256"]),
                }
                if "feed_items" in tables:
                    rows = connection.execute(
                        """
                        SELECT parsed_json FROM feed_items
                        WHERE retrieval_id = ? ORDER BY item_index
                        """,
                        (int(latest["id"]),),
                    ).fetchall()
                    result["warnings"] = [json.loads(str(row["parsed_json"])) for row in rows]
                elif "alert_messages" in tables and "payload_retrievals" in tables:
                    rows = connection.execute(
                        """
                        SELECT DISTINCT message.parsed_json,
                               message.lifecycle_status,
                               message.lifecycle_reason,
                               message.payload_sha256
                        FROM payload_retrievals AS retrieval
                        JOIN alert_messages AS message
                          ON message.source_url = retrieval.source_url
                         AND message.payload_sha256 = retrieval.payload_sha256
                        WHERE retrieval.retrieval_id = ?
                        ORDER BY message.sent_at
                        """,
                        (int(latest["id"]),),
                    ).fetchall()
                    result["warnings"] = []
                    for row in rows:
                        warning = json.loads(str(row["parsed_json"]))
                        warning.update({
                            "archive_status": "AVAILABLE",
                            "source_payload_archived": True,
                            "source_payload_sha256": str(row["payload_sha256"]),
                            "source_feed_freshness": str(latest["freshness"]),
                            "lifecycle_status": str(row["lifecycle_status"]),
                            "lifecycle_reason": row["lifecycle_reason"],
                        })
                        result["warnings"].append(warning)
                for warning in result["warnings"]:
                    warning["source_feed_freshness"] = freshness
            if health is not None:
                result["ingestion_health"] = {
                    "last_attempted_at": health["last_attempted_at"],
                    "last_successful_at": health["last_successful_at"],
                    "last_status": health["last_status"],
                    "freshness": (
                        result["freshness"]
                        if health["last_status"] != "FAILED"
                        else "UNKNOWN"
                    ),
                    "new_alert_count": int(health["new_alert_count"]),
                    "updated_alert_count": int(health["updated_alert_count"]),
                    "cancelled_alert_count": int(health["cancelled_alert_count"]),
                    "archive_size_bytes": _archive_size(path),
                    "last_error": health["last_error"],
                }
                if health["last_status"] == "FAILED":
                    result.update({
                        "status": "UNAVAILABLE",
                        "freshness": "UNKNOWN",
                        "retrieval_status": "UNAVAILABLE",
                        "last_successful_fetched_at": result.get("fetched_at"),
                        "errors": [health["last_error"] or "IMD ingestion failed."],
                    })
                    for warning in result.get("warnings") or []:
                        warning["source_feed_freshness"] = "UNKNOWN"
            result.setdefault("documentation_url", "https://mausam.imd.gov.in/Forecast/marquee_data/API_doc.pdf")
            result.setdefault("source_page", "https://mausam.imd.gov.in/")
            return result
    except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
        raise AlertArchiveError(f"IMD archive could not be read: {exc}") from exc


def backup_archive(*, backup_dir: Path | None = None, keep: int = 7) -> Path:
    """Create a consistent SQLite backup and retain the newest backup files."""
    if keep < 1:
        raise ValueError("At least one IMD archive backup must be retained.")
    source_path = _archive_path()
    if not source_path.is_file():
        raise AlertArchiveError("IMD archive does not exist; there is nothing to back up.")
    destination_dir = backup_dir or Path(
        os.getenv(
            "SUPPLYBEACON_IMD_CAP_BACKUP_DIR",
            str(source_path.parent / "backups"),
        )
    ).expanduser()
    try:
        destination_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        destination = destination_dir / f"imd_cap_archive_{stamp}.sqlite3"
        if destination.resolve() == source_path.resolve():
            raise ValueError("Backup destination must differ from the active archive.")
        with closing(sqlite3.connect(source_path, timeout=5.0)) as source, closing(
            sqlite3.connect(destination)
        ) as target:
            source.backup(target)
            integrity = target.execute("PRAGMA integrity_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise sqlite3.DatabaseError("SQLite archive backup failed integrity_check.")
        backups = sorted(
            destination_dir.glob("imd_cap_archive_*.sqlite3"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        for obsolete in backups[keep:]:
            obsolete.unlink()
        return destination
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise AlertArchiveError(f"IMD archive backup failed: {exc}") from exc


def _payload_hash(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _store_payload(
    connection: sqlite3.Connection,
    *,
    source_url: str,
    payload: bytes,
    payload_type: str,
    content_type: str,
    retrieved_at: str,
    retrieval_id: int | None,
) -> str:
    digest = _payload_hash(payload)
    connection.execute(
        """
        INSERT INTO source_payloads (
            source_url, payload_sha256, payload_type, content_type, payload,
            first_retrieved_at, last_retrieved_at, retrieval_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 1)
        ON CONFLICT(source_url, payload_sha256) DO UPDATE SET
            last_retrieved_at = excluded.last_retrieved_at,
            retrieval_count = source_payloads.retrieval_count + 1
        """,
        (
            source_url, digest, payload_type, content_type, payload,
            retrieved_at, retrieved_at,
        ),
    )
    if retrieval_id is not None:
        connection.execute(
            """
            INSERT OR IGNORE INTO payload_retrievals (
                retrieval_id, source_url, payload_sha256, payload_type, retrieved_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (retrieval_id, source_url, digest, payload_type, retrieved_at),
        )
    return digest


def _reference_targets(reference: dict[str, Any]) -> tuple[str, str | None, str | None]:
    return (
        str(reference.get("identifier") or ""),
        str(reference.get("sender") or "") or None,
        str(reference.get("sent") or "") or None,
    )


def _reconcile_lifecycle(
    connection: sqlite3.Connection,
    *,
    message_id: int,
    identifier: str,
    sender: str | None,
    sent_at: str,
) -> None:
    referenced_by = connection.execute(
        """
        SELECT message.message_type
        FROM alert_references AS reference
        JOIN alert_messages AS message ON message.id = reference.message_id
        WHERE reference.referenced_identifier = ?
          AND (reference.referenced_sender IS NULL OR reference.referenced_sender = ?)
          AND (reference.referenced_sent_at IS NULL OR reference.referenced_sent_at = ?)
          AND message.cap_status = 'ACTUAL'
          AND message.scope = 'PUBLIC'
          AND message.message_type IN ('UPDATE', 'CANCEL')
          AND message.sent_at >= ?
          AND message.id != ?
        ORDER BY message.sent_at DESC, message.id DESC
        LIMIT 1
        """,
        (identifier, sender, sent_at, sent_at, message_id),
    ).fetchone()
    if referenced_by is None:
        return
    is_cancelled = str(referenced_by["message_type"]).upper() == "CANCEL"
    connection.execute(
        """
        UPDATE alert_messages
        SET lifecycle_status = ?, lifecycle_reason = ?
        WHERE id = ?
        """,
        (
            "CANCELLED" if is_cancelled else "SUPERSEDED",
            "A later CAP message references this alert.",
            message_id,
        ),
    )


def _apply_lifecycle(
    connection: sqlite3.Connection,
    *,
    message_id: int,
    warning: dict[str, Any],
) -> None:
    message_type = str(warning.get("message_type") or "").upper()
    cap_status = str(warning.get("cap_status") or "").casefold()
    scope = str(warning.get("scope") or "").casefold()
    event_status = str(warning.get("event_status") or "").upper()
    eligible = (
        cap_status == "actual"
        and scope == "public"
        and event_status in {"ACTIVE", "UPCOMING"}
    )
    references = warning.get("references") or []
    lifecycle_message = (
        cap_status == "actual"
        and scope == "public"
        and message_type in {"UPDATE", "CANCEL"}
    )

    if lifecycle_message:
        for reference in references:
            if not isinstance(reference, dict):
                continue
            identifier, sender, sent_at = _reference_targets(reference)
            if identifier:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO alert_references (
                        message_id, referenced_identifier,
                        referenced_sender, referenced_sent_at
                    ) VALUES (?, ?, ?, ?)
                    """,
                    (message_id, identifier, sender, sent_at),
                )

    if lifecycle_message:
        for reference in references:
            if not isinstance(reference, dict):
                continue
            identifier, sender, sent_at = _reference_targets(reference)
            if not identifier:
                continue
            target_rows = connection.execute(
                """
                SELECT id, identifier, sender, sent_at
                FROM alert_messages
                WHERE identifier = ?
                  AND (? IS NULL OR sender = ?)
                  AND (? IS NULL OR sent_at = ?)
                  AND id != ?
                """,
                (identifier, sender, sender, sent_at, sent_at, message_id),
            ).fetchall()
            for target in target_rows:
                _reconcile_lifecycle(
                    connection,
                    message_id=int(target["id"]),
                    identifier=str(target["identifier"]),
                    sender=target["sender"],
                    sent_at=str(target["sent_at"]),
                )

    connection.execute(
        """
        UPDATE alert_messages
        SET lifecycle_status = 'SUPERSEDED',
            lifecycle_reason = 'A different payload was received for the same CAP identifier and sent time.'
        WHERE identifier = ?
          AND sent_at = ?
          AND id != ?
        """,
        (
            str(warning.get("source_alert_identifier") or warning.get("record_id") or ""),
            str(warning.get("published_at") or ""),
            message_id,
        ),
    )

    if message_type == "CANCEL" and lifecycle_message:
        lifecycle, reason = "CANCELLATION", "CAP cancellation message."
    elif eligible:
        lifecycle, reason = "ACTIVE", None
    elif event_status == "EXPIRED":
        lifecycle, reason = "EXPIRED", "CAP validity window has expired."
    else:
        lifecycle, reason = "NOT_CURRENTLY_ELIGIBLE", "CAP status, scope, or validity is not eligible."
    connection.execute(
        "UPDATE alert_messages SET lifecycle_status = ?, lifecycle_reason = ? WHERE id = ?",
        (lifecycle, reason, message_id),
    )
    _reconcile_lifecycle(
        connection,
        message_id=message_id,
        identifier=str(warning.get("source_alert_identifier") or warning.get("record_id") or ""),
        sender=warning.get("sender"),
        sent_at=str(warning.get("published_at") or ""),
    )


def archive_feed_ingestion(
    *,
    source_url: str,
    retrieved_at: str,
    last_build_at: str | None,
    freshness: str,
    status: str,
    feed_payload: bytes,
    warnings: list[dict[str, Any]],
    cap_payloads: dict[str, bytes],
    errors: list[str],
) -> dict[str, Any]:
    """Store exact RSS/CAP payloads and deduplicated CAP message revisions."""
    try:
        with _ARCHIVE_LOCK:
            with closing(_connect(_archive_path())) as connection, connection:
                feed_digest = _store_payload(
                    connection,
                    source_url=source_url,
                    payload=feed_payload,
                    payload_type="IMD_CAP_RSS",
                    content_type="application/rss+xml",
                    retrieved_at=retrieved_at,
                    retrieval_id=None,
                )
                cursor = connection.execute(
                    """
                    INSERT INTO feed_retrievals (
                        source_url, retrieved_at, last_build_at, freshness, status,
                        payload_sha256, warning_count, errors_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        source_url, retrieved_at, last_build_at, freshness, status,
                        feed_digest, len(warnings),
                        json.dumps(errors, ensure_ascii=False, separators=(",", ":")),
                    ),
                )
                retrieval_id = int(cursor.lastrowid)
                connection.execute(
                    """
                    INSERT OR IGNORE INTO payload_retrievals (
                        retrieval_id, source_url, payload_sha256, payload_type, retrieved_at
                    ) VALUES (?, ?, ?, 'IMD_CAP_RSS', ?)
                    """,
                    (retrieval_id, source_url, feed_digest, retrieved_at),
                )

                payload_hashes: dict[str, str] = {}
                for cap_url, payload in cap_payloads.items():
                    payload_hashes[cap_url] = _store_payload(
                        connection,
                        source_url=cap_url,
                        payload=payload,
                        payload_type="IMD_CAP_ALERT",
                        content_type="application/xml",
                        retrieved_at=retrieved_at,
                        retrieval_id=retrieval_id,
                    )

                inserted_messages = 0
                new_alert_count = 0
                updated_alert_count = 0
                cancelled_alert_count = 0
                ordered_warnings = sorted(
                    warnings,
                    key=lambda warning: str(warning.get("published_at") or ""),
                )
                for warning in ordered_warnings:
                    alert_id = str(
                        warning.get("source_alert_identifier")
                        or warning.get("record_id")
                        or ""
                    )
                    sent_at = str(warning.get("published_at") or "")
                    source_ref = str(warning.get("source_url") or "")
                    payload_hash = payload_hashes.get(source_ref)
                    if (
                        not alert_id
                        or not payload_hash
                        or not warning.get("message_type")
                    ):
                        continue
                    message_cursor = connection.execute(
                        """
                        INSERT OR IGNORE INTO alert_messages (
                            identifier, sender, sent_at, message_type, cap_status,
                            scope, source_url, retrieved_at, payload_sha256,
                            references_json, parsed_json, lifecycle_status
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING')
                        """,
                        (
                            alert_id,
                            warning.get("sender"),
                            sent_at,
                            str(warning.get("message_type") or "UNKNOWN").upper(),
                            str(warning.get("cap_status") or "UNKNOWN").upper(),
                            str(warning.get("scope") or "UNKNOWN").upper(),
                            source_ref,
                            retrieved_at,
                            payload_hash,
                            json.dumps(warning.get("references") or [], ensure_ascii=False),
                            json.dumps(warning, ensure_ascii=False, separators=(",", ":")),
                        ),
                    )
                    if message_cursor.rowcount:
                        inserted_messages += 1
                        message_type = str(
                            warning.get("message_type") or ""
                        ).upper()
                        if message_type == "ALERT":
                            new_alert_count += 1
                        elif message_type == "UPDATE":
                            updated_alert_count += 1
                        elif message_type == "CANCEL":
                            cancelled_alert_count += 1
                        _apply_lifecycle(
                            connection,
                            message_id=int(message_cursor.lastrowid),
                            warning=warning,
                        )

                message_count = int(
                    connection.execute("SELECT COUNT(*) FROM alert_messages").fetchone()[0]
                )
                payload_count = int(
                    connection.execute("SELECT COUNT(*) FROM source_payloads").fetchone()[0]
                )
                lifecycle: dict[tuple[str, str], dict[str, str | None]] = {}
                for warning in ordered_warnings:
                    identifier = str(
                        warning.get("source_alert_identifier")
                        or warning.get("record_id")
                        or ""
                    )
                    sent_at = str(warning.get("published_at") or "")
                    if not identifier:
                        continue
                    row = connection.execute(
                        """
                        SELECT lifecycle_status, lifecycle_reason
                        FROM alert_messages
                        WHERE identifier = ? AND sent_at = ?
                        ORDER BY id DESC LIMIT 1
                        """,
                        (identifier, sent_at),
                    ).fetchone()
                    if row is not None:
                        lifecycle[(identifier, sent_at)] = {
                            "lifecycle_status": str(row["lifecycle_status"]),
                            "lifecycle_reason": row["lifecycle_reason"],
                        }
                for item_index, warning in enumerate(warnings):
                    warning_item = dict(warning)
                    source_ref = str(warning.get("source_url") or "")
                    source_hash = payload_hashes.get(source_ref)
                    warning_item["archive_status"] = "AVAILABLE"
                    warning_item["source_payload_archived"] = source_hash is not None
                    warning_item["source_payload_sha256"] = source_hash
                    identifier = str(
                        warning.get("source_alert_identifier")
                        or warning.get("record_id")
                        or ""
                    )
                    sent_at = str(warning.get("published_at") or "")
                    message_id = None
                    if identifier and sent_at and source_hash:
                        message = connection.execute(
                            """
                            SELECT id, lifecycle_status, lifecycle_reason
                            FROM alert_messages
                            WHERE identifier = ? AND sent_at = ?
                              AND source_url = ? AND payload_sha256 = ?
                            ORDER BY id DESC LIMIT 1
                            """,
                            (identifier, sent_at, source_ref, source_hash),
                        ).fetchone()
                        if message is not None:
                            message_id = int(message["id"])
                            warning_item["lifecycle_status"] = str(message["lifecycle_status"])
                            warning_item["lifecycle_reason"] = message["lifecycle_reason"]
                    connection.execute(
                        """
                        INSERT INTO feed_items (
                            retrieval_id, item_index, parsed_json, message_id
                        ) VALUES (?, ?, ?, ?)
                        """,
                        (
                            retrieval_id,
                            item_index,
                            json.dumps(
                                warning_item,
                                ensure_ascii=False,
                                separators=(",", ":"),
                            ),
                            message_id,
                        ),
                    )
                return {
                    "archive_status": "AVAILABLE",
                    "archive_retrieval_id": retrieval_id,
                    "archived_alert_count": message_count,
                    "archived_payload_count": payload_count,
                    "new_alert_message_count": inserted_messages,
                    "new_alert_count": new_alert_count,
                    "updated_alert_count": updated_alert_count,
                    "cancelled_alert_count": cancelled_alert_count,
                    "feed_payload_sha256": feed_digest,
                    "source_payload_hashes": payload_hashes,
                    "alert_lifecycle": lifecycle,
                }
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise AlertArchiveError(f"IMD CAP source evidence could not be archived: {exc}") from exc


def update_alert_geography_resolution(
    *,
    identifier: str,
    sent_at: str,
    resolution: dict[str, Any],
) -> bool:
    """Persist only public alert geography resolution, never workspace graph data."""
    try:
        with _ARCHIVE_LOCK:
            with closing(_connect(_archive_path())) as connection, connection:
                row = connection.execute(
                    """
                    SELECT id, parsed_json FROM alert_messages
                    WHERE identifier = ? AND sent_at = ?
                    ORDER BY id DESC LIMIT 1
                    """,
                    (identifier, sent_at),
                ).fetchone()
                if row is None:
                    return False
                parsed = json.loads(row["parsed_json"])
                parsed.update(resolution)
                connection.execute(
                    "UPDATE alert_messages SET parsed_json = ? WHERE id = ?",
                    (
                        json.dumps(parsed, ensure_ascii=False, separators=(",", ":")),
                        int(row["id"]),
                    ),
                )
                return True
    except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
        raise AlertArchiveError(
            f"Resolved IMD CAP geography could not be recorded: {exc}"
        ) from exc
