from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from src.dynamic_risk.current_state import load_current_state
from src.dynamic_risk.weather_forecasts import load_india_weather_forecasts
from src.regional_intelligence.geography import GeographyDataError
from src.regional_intelligence.evidence_pack import build_evidence_pack_dry_run
from src.regional_intelligence.alert_archive import AlertArchiveError, read_latest_imd_feed
from src.regional_intelligence.service import build_india_regional_intelligence

router = APIRouter(prefix="/regional", tags=["india-regional-intelligence"])
WORKSPACE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
EVIDENCE_TYPES = {
    "CURRENT_OBSERVATION",
    "FORECAST",
    "OFFICIAL_WARNING",
    "NEWS_REPORT",
    "OPERATIONAL_EVENT_CANDIDATE",
    "CONFIRMED_OPERATIONAL_DISRUPTION",
}


@router.get("/india/evidence-pack")
def india_evidence_pack_dry_run() -> dict[str, Any]:
    """Validate the bundled source pack without importing it into risk or customer data."""
    try:
        return build_evidence_pack_dry_run()
    except (OSError, ValueError) as exc:
        raise HTTPException(
            status_code=503,
            detail=f"India evidence pack could not be validated: {exc}",
        ) from exc


@router.get("/india")
def india_regional_intelligence(
    workspace_id: str = Query(default="demo", min_length=1, max_length=80),
    state: str | None = Query(default=None, max_length=100),
    district: str | None = Query(default=None, max_length=100),
    severity: str | None = Query(default=None, max_length=20),
    evidence_type: str | None = Query(default=None, max_length=50),
) -> dict[str, Any]:
    if not WORKSPACE_ID_PATTERN.fullmatch(workspace_id):
        raise HTTPException(status_code=422, detail="Invalid workspace ID.")
    if severity and severity.upper() not in {
        "UNKNOWN", "LOW", "MINOR", "MODERATE", "MEDIUM", "HIGH", "SEVERE", "CRITICAL", "EXTREME",
    }:
        raise HTTPException(status_code=422, detail="Unsupported severity filter.")
    if evidence_type and evidence_type.upper() not in EVIDENCE_TYPES:
        raise HTTPException(status_code=422, detail="Unsupported evidence type filter.")
    try:
        state_data = load_current_state()
        try:
            forecast_feed = load_india_weather_forecasts(graph=None)
        except (FileNotFoundError, ValueError) as exc:
            forecast_feed = {"forecast_warnings": [], "error": str(exc)}
        return build_india_regional_intelligence(
            workspace_id,
            read_latest_imd_feed(),
            state_data,
            forecast_feed=forecast_feed,
            state_filter=state,
            district_filter=district,
            severity_filter=severity,
            evidence_type_filter=evidence_type,
        )
    except GeographyDataError as exc:
        raise HTTPException(status_code=503, detail=f"India geography data is unavailable: {exc}") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=f"Current regional source data is unavailable: {exc}") from exc
    except AlertArchiveError as exc:
        raise HTTPException(status_code=503, detail=f"IMD archive is unavailable: {exc}") from exc
