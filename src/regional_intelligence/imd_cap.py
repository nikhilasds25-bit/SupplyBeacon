from __future__ import annotations

from copy import deepcopy
import email.utils
import logging
import os
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import httpx

from src.event_extraction.temporal_validity import temporal_status
from src.regional_intelligence.alert_archive import (
    AlertArchiveError,
    FEED_STALE_AFTER,
    archive_feed_ingestion,
)

DEFAULT_IMD_CAP_FEED_URL = "https://cap-sources.s3.amazonaws.com/in-imd-en/rss.xml"
IMD_SOURCE_PAGE = "https://mausam.imd.gov.in/"
IMD_CAP_DOCUMENTATION = "https://mausam.imd.gov.in/Forecast/marquee_data/API_doc.pdf"
ALLOWED_IMD_HOSTS = {
    "cap-sources.s3.amazonaws.com",
    "mausam.imd.gov.in",
    "imd.gov.in",
}
MAX_FEED_BYTES = 2 * 1024 * 1024
MAX_CAP_BYTES = 1024 * 1024
MAX_ALERTS = 10
CACHE_TTL_SECONDS = 300
_cache_lock = threading.Lock()
_fetch_lock = threading.Lock()
_cached_feed: dict[str, Any] | None = None
_cached_at = 0.0
_last_successful_feed: dict[str, Any] | None = None
logger = logging.getLogger("uvicorn.error")


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].casefold()


def _child(parent: ET.Element, name: str) -> ET.Element | None:
    return next((item for item in list(parent) if _local_name(item.tag) == name.casefold()), None)


def _text(parent: ET.Element, name: str) -> str | None:
    child = _child(parent, name)
    value = (child.text or "").strip() if child is not None else ""
    return value or None


def _parse_iso(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc).isoformat()


def _parse_cap_references(value: str | None) -> list[dict[str, str | None]]:
    references: list[dict[str, str | None]] = []
    for token in (value or "").split():
        parts = token.split(",", 2)
        if len(parts) != 3 or not parts[1].strip():
            continue
        references.append({
            "sender": parts[0].strip() or None,
            "identifier": parts[1].strip(),
            "sent": _parse_iso(parts[2]) or parts[2].strip() or None,
        })
    return references


def _parse_rss_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _approved_url(value: str) -> bool:
    parsed = urlparse(value)
    return (
        parsed.scheme == "https"
        and (parsed.hostname or "").casefold() in ALLOWED_IMD_HOSTS
        and not parsed.username
        and not parsed.password
        and not parsed.query
        and not parsed.fragment
    )


def _severity(value: str | None) -> str:
    return {
        "extreme": "CRITICAL",
        "severe": "HIGH",
        "moderate": "MODERATE",
        "minor": "LOW",
    }.get((value or "").strip().casefold(), "UNKNOWN")


def parse_cap_alert(
    document: bytes | str,
    source_url: str,
    *,
    now: datetime | None = None,
    retrieved_at: datetime | None = None,
) -> dict[str, Any]:
    if not _approved_url(source_url):
        raise ValueError("CAP alert source URL is not an approved official IMD host.")
    raw = document.encode("utf-8") if isinstance(document, str) else document
    if len(raw) > MAX_CAP_BYTES:
        raise ValueError("CAP alert document exceeds the 1 MB size limit.")
    root = ET.fromstring(raw)
    info = next((node for node in list(root) if _local_name(node.tag) == "info"), None)
    if info is None:
        raise ValueError("CAP alert document has no info block.")
    categories = [
        (item.text or "").strip()
        for item in list(info)
        if _local_name(item.tag) == "category" and (item.text or "").strip()
    ]
    sent = _parse_iso(_text(root, "sent"))
    event_start = _parse_iso(_text(info, "onset")) or _parse_iso(_text(info, "effective"))
    event_end = _parse_iso(_text(info, "expires"))
    current_time = now or datetime.now(timezone.utc)
    areas: list[dict[str, Any]] = []
    for area in (item for item in list(info) if _local_name(item.tag) == "area"):
        geocodes = []
        for geocode in (item for item in list(area) if _local_name(item.tag) == "geocode"):
            geocodes.append({
                "value_name": _text(geocode, "valueName"),
                "value": _text(geocode, "value"),
            })
        areas.append({
            "area_desc": _text(area, "areaDesc"),
            "geocodes": geocodes,
            "polygon": [
                (item.text or "").strip()
                for item in list(area) if _local_name(item.tag) == "polygon" and item.text
            ],
            "circle": [
                (item.text or "").strip()
                for item in list(area) if _local_name(item.tag) == "circle" and item.text
            ],
        })
    return {
        "evidence_type": "OFFICIAL_WARNING",
        "cap_status": _text(root, "status") or "UNKNOWN",
        "message_type": _text(root, "msgType") or "UNKNOWN",
        "scope": _text(root, "scope") or "UNKNOWN",
        "record_id": _text(root, "identifier") or source_url,
        "source_alert_identifier": _text(root, "identifier"),
        "sender": _text(root, "sender"),
        "references": _parse_cap_references(_text(root, "references")),
        "source_name": "India Meteorological Department (IMD)",
        "source_url": source_url,
        "source_page": IMD_SOURCE_PAGE,
        "event": _text(info, "event"),
        "category": categories,
        "alert_category": categories[0] if categories else None,
        "headline": _text(info, "headline") or _text(info, "event") or "IMD weather warning",
        "description": _text(info, "description"),
        "severity": _severity(_text(info, "severity")),
        "urgency": _text(info, "urgency"),
        "certainty": _text(info, "certainty"),
        "published_at": sent,
        "observed_at": None,
        "source_updated_at": None,
        "retrieved_at": (retrieved_at or current_time).astimezone(timezone.utc).isoformat(),
        "event_start": event_start,
        "event_end": event_end,
        "valid_from": event_start,
        "valid_to": event_end,
        "event_status": temporal_status(event_start, event_end, now=current_time),
        "areas": areas,
        "original_source_geography": deepcopy(areas),
        "operational_disruption_confirmed": False,
        "provenance": ["OFFICIAL_IMD_CAP", "OFFICIAL_WARNING"],
    }


def _rss_item_fallback(
    item: ET.Element,
    feed_url: str,
    *,
    retrieved_at: datetime | None = None,
) -> dict[str, Any]:
    link = _text(item, "link")
    source_url = link if link and _approved_url(link) else feed_url
    return {
        "evidence_type": "OFFICIAL_WARNING",
        "cap_status": None,
        "message_type": None,
        "scope": None,
        "record_id": _text(item, "guid") or source_url,
        "source_name": "India Meteorological Department (IMD)",
        "source_url": source_url,
        "source_page": IMD_SOURCE_PAGE,
        "headline": _text(item, "title") or "IMD CAP feed item",
        "description": _text(item, "description"),
        "severity": "UNKNOWN",
        "published_at": (
            _parse_rss_date(_text(item, "pubDate")).isoformat()
            if _parse_rss_date(_text(item, "pubDate"))
            else None
        ),
        "observed_at": None,
        "source_updated_at": None,
        "retrieved_at": retrieved_at.isoformat() if retrieved_at else None,
        "event_start": None,
        "event_end": None,
        "valid_from": None,
        "valid_to": None,
        "event_status": "UNKNOWN",
        "areas": [],
        "original_source_geography": [],
        "operational_disruption_confirmed": False,
        "provenance": ["OFFICIAL_IMD_CAP", "OFFICIAL_WARNING"],
        "details_status": "CAP_DETAILS_UNAVAILABLE",
    }


def parse_imd_rss(
    content: bytes | str,
    *,
    feed_url: str = DEFAULT_IMD_CAP_FEED_URL,
    fetched_at: datetime | None = None,
    now: datetime | None = None,
    cap_documents: dict[str, bytes | str] | None = None,
) -> dict[str, Any]:
    if not _approved_url(feed_url):
        raise ValueError("IMD CAP feed URL is not an approved official IMD host.")
    raw = content.encode("utf-8") if isinstance(content, str) else content
    if len(raw) > MAX_FEED_BYTES:
        raise ValueError("IMD CAP RSS feed exceeds the 2 MB size limit.")
    root = ET.fromstring(raw)
    channel = next(
        (node for node in root.iter() if _local_name(node.tag) == "channel"),
        root,
    )
    last_build = _parse_rss_date(_text(channel, "lastBuildDate"))
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    fetched = (fetched_at or now_utc).astimezone(timezone.utc)
    freshness = "UNKNOWN"
    if last_build:
        age = now_utc - last_build
        freshness = "FRESH" if timedelta(minutes=-5) <= age <= FEED_STALE_AFTER else "STALE"
    all_items = [
        item for item in list(channel) if _local_name(item.tag) == "item"
    ]
    items = all_items[:MAX_ALERTS]
    warnings: list[dict[str, Any]] = []
    detail_errors: list[str] = []
    for item in items:
        link = _text(item, "link")
        document = (cap_documents or {}).get(link or "")
        if document is not None and link:
            try:
                warnings.append(parse_cap_alert(
                    document,
                    link,
                    now=now_utc,
                    retrieved_at=fetched,
                ))
            except (ET.ParseError, ValueError) as exc:
                detail_errors.append(f"CAP details for RSS item could not be parsed: {exc}")
                warnings.append(_rss_item_fallback(item, feed_url, retrieved_at=fetched))
        else:
            warnings.append(_rss_item_fallback(item, feed_url, retrieved_at=fetched))
    for item, warning in zip(items, warnings):
        warning["source_feed_freshness"] = freshness
        warning["retrieved_at"] = fetched.isoformat()
        rss_published_at = _parse_rss_date(_text(item, "pubDate"))
        if rss_published_at:
            warning["source_updated_at"] = rss_published_at.isoformat()
    return {
        "provider": "IMD_CAP_RSS",
        "source_name": "India Meteorological Department (IMD)",
        "source_url": feed_url,
        "documentation_url": IMD_CAP_DOCUMENTATION,
        "source_page": IMD_SOURCE_PAGE,
        "status": "AVAILABLE" if freshness == "FRESH" else "STALE" if freshness == "STALE" else "UNKNOWN",
        "freshness": freshness,
        "fetched_at": fetched.isoformat(),
        "last_build_at": last_build.isoformat() if last_build else None,
        "warning_count": len(warnings),
        "warnings": warnings,
        "errors": detail_errors,
        "truncated": len(all_items) > MAX_ALERTS,
    }


def _archive_feed_result(
    parsed: dict[str, Any],
    feed_payload: bytes,
    cap_payloads: dict[str, bytes],
) -> dict[str, Any]:
    try:
        archive = archive_feed_ingestion(
            source_url=str(parsed["source_url"]),
            retrieved_at=str(parsed["fetched_at"]),
            last_build_at=parsed.get("last_build_at"),
            freshness=str(parsed["freshness"]),
            status=str(parsed["status"]),
            feed_payload=feed_payload,
            warnings=parsed.get("warnings") or [],
            cap_payloads=cap_payloads,
            errors=parsed.get("errors") or [],
        )
    except AlertArchiveError:
        logger.exception("imd_cap_archive_failed")
        parsed.update({
            "archive_status": "UNAVAILABLE",
            "archive_error": "Source payload archive is unavailable; see backend logs.",
            "archive_retrieval_id": None,
            "archived_alert_count": None,
            "archived_payload_count": None,
            "new_alert_message_count": 0,
        })
        for warning in parsed.get("warnings") or []:
            warning["archive_status"] = "UNAVAILABLE"
            warning["source_payload_archived"] = False
        return parsed

    lifecycle = archive.pop("alert_lifecycle")
    payload_hashes = archive.pop("source_payload_hashes")
    for warning in parsed.get("warnings") or []:
        source_url = str(warning.get("source_url") or "")
        digest = payload_hashes.get(source_url)
        warning["archive_status"] = "AVAILABLE"
        warning["source_payload_archived"] = digest is not None
        warning["source_payload_sha256"] = digest
        key = (str(warning.get("record_id") or ""), str(warning.get("published_at") or ""))
        message_lifecycle = lifecycle.get(key)
        if message_lifecycle:
            warning.update(message_lifecycle)
    parsed.update(archive)
    return parsed


def _fetch_document(url: str) -> bytes:
    if not _approved_url(url):
        raise ValueError("CAP alert link is not an approved official IMD host.")
    response = httpx.get(
        url,
        timeout=httpx.Timeout(4.0, connect=2.0),
        follow_redirects=False,
        headers={"Accept": "application/xml,text/xml,application/rss+xml"},
    )
    response.raise_for_status()
    if len(response.content) > MAX_CAP_BYTES:
        raise ValueError("CAP alert document exceeds the 1 MB size limit.")
    return response.content


def _fetch_feed_uncached(now: datetime | None = None) -> dict[str, Any]:
    feed_url = os.getenv("SUPPLYBEACON_IMD_CAP_FEED_URL", DEFAULT_IMD_CAP_FEED_URL).strip()
    fetched_at = datetime.now(timezone.utc)
    if not _approved_url(feed_url):
        return {
            "provider": "IMD_CAP_RSS",
            "source_name": "India Meteorological Department (IMD)",
            "source_url": DEFAULT_IMD_CAP_FEED_URL,
            "documentation_url": IMD_CAP_DOCUMENTATION,
            "source_page": IMD_SOURCE_PAGE,
            "status": "UNAVAILABLE",
            "freshness": "UNKNOWN",
            "fetched_at": fetched_at.isoformat(),
            "last_build_at": None,
            "warning_count": 0,
            "warnings": [],
            "errors": ["Configured feed URL is not an approved HTTPS IMD/CAP host."],
            "truncated": False,
            "retryable": False,
        }
    try:
        response = httpx.get(
            feed_url,
            timeout=httpx.Timeout(5.0, connect=2.0),
            follow_redirects=False,
            headers={"Accept": "application/rss+xml,application/xml,text/xml"},
        )
        response.raise_for_status()
        if len(response.content) > MAX_FEED_BYTES:
            raise ValueError("IMD CAP RSS feed exceeds the 2 MB size limit.")
        root = ET.fromstring(response.content)
        channel = next(
            (node for node in root.iter() if _local_name(node.tag) == "channel"),
            root,
        )
        items = [
            item for item in list(channel) if _local_name(item.tag) == "item"
        ][:MAX_ALERTS]
        links = {
            _text(item, "link")
            for item in items
            if _text(item, "link") and _approved_url(_text(item, "link") or "")
        }
        documents: dict[str, bytes] = {}
        errors: list[str] = []
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {executor.submit(_fetch_document, link): link for link in links}
            for future in as_completed(futures):
                link = futures[future]
                try:
                    documents[link] = future.result()
                except (httpx.HTTPError, ValueError) as exc:
                    errors.append(f"CAP alert details unavailable for {link}: {exc}")
        parsed = parse_imd_rss(
            response.content,
            feed_url=feed_url,
            fetched_at=fetched_at,
            now=now,
            cap_documents=documents,
        )
        parsed["errors"].extend(errors)
        if errors and parsed["status"] == "AVAILABLE":
            parsed["details_status"] = "PARTIAL"
        _archive_feed_result(
            parsed,
            response.content,
            {
                url: content
                for url, content in documents.items()
            },
        )
        return parsed
    except (httpx.HTTPError, ET.ParseError, ValueError, TimeoutError) as exc:
        retryable = isinstance(exc, (httpx.TimeoutException, httpx.TransportError, TimeoutError))
        if isinstance(exc, httpx.HTTPStatusError):
            retryable = exc.response.status_code == 429 or exc.response.status_code >= 500
        return {
            "provider": "IMD_CAP_RSS",
            "source_name": "India Meteorological Department (IMD)",
            "source_url": feed_url,
            "documentation_url": IMD_CAP_DOCUMENTATION,
            "source_page": IMD_SOURCE_PAGE,
            "status": "UNAVAILABLE",
            "freshness": "UNKNOWN",
            "fetched_at": fetched_at.isoformat(),
            "last_build_at": None,
            "warning_count": 0,
            "warnings": [],
            "errors": [f"IMD CAP feed request failed: {exc}"],
            "truncated": False,
            "retryable": retryable,
        }


def get_imd_warning_feed(*, now: datetime | None = None) -> dict[str, Any]:
    global _cached_feed, _cached_at, _last_successful_feed
    with _cache_lock:
        cached = _cached_feed
        cached_at = _cached_at
    if cached is not None and time.monotonic() - cached_at < CACHE_TTL_SECONDS:
        return cached
    with _fetch_lock:
        with _cache_lock:
            cached = _cached_feed
            cached_at = _cached_at
        if cached is not None and time.monotonic() - cached_at < CACHE_TTL_SECONDS:
            return cached
        result = _fetch_feed_uncached(now=now)
        if result.get("status") in {"AVAILABLE", "STALE"}:
            with _cache_lock:
                _last_successful_feed = deepcopy(result)
        elif result.get("status") == "UNAVAILABLE":
            with _cache_lock:
                last_successful = deepcopy(_last_successful_feed)
            if last_successful is not None:
                last_successful.update({
                    "status": "UNAVAILABLE",
                    "freshness": "UNKNOWN",
                    "retrieval_status": "UNAVAILABLE",
                    "last_successful_fetched_at": last_successful.get("fetched_at"),
                    "fetched_at": result.get("fetched_at"),
                    "errors": list(result.get("errors") or []),
                })
                for warning in last_successful.get("warnings") or []:
                    warning["source_feed_freshness"] = "UNKNOWN"
                result = last_successful
        with _cache_lock:
            _cached_feed = result
            _cached_at = time.monotonic()
        return result


def clear_imd_warning_cache() -> None:
    global _cached_feed, _cached_at, _last_successful_feed
    with _cache_lock:
        _cached_feed = None
        _cached_at = 0.0
        _last_successful_feed = None
