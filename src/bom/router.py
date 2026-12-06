from __future__ import annotations

import csv
import io
import json
import os
import re
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from src.bom.service import (
    MAX_FILE_BYTES,
    MAX_GRAPH_LINES,
    analyze_workspace,
    build_workspace_graph,
    confirm_import,
    list_products,
    preview_import,
)
from src.bom.repository import managed_connection

router = APIRouter(prefix="/bom", tags=["customer-bom"])
WORKSPACE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
TEMPLATE_HEADERS = (
    "product_id",
    "product_name",
    "bom_id",
    "bom_version",
    "component_id",
    "component_name",
    "manufacturer",
    "manufacturer_part_number",
    "supplier_id",
    "supplier_name",
    "supplier_location",
    "quantity",
    "unit",
    "reference_designator",
    "criticality",
    "lead_time_days",
    "alternative_component_id",
    "source",
    "effective_date",
)


def _validate_workspace_id(workspace_id: str) -> str:
    if not WORKSPACE_ID_PATTERN.fullmatch(workspace_id):
        raise HTTPException(
            status_code=422,
            detail="Workspace ID must be 1-80 letters, numbers, dots, underscores, or hyphens.",
        )
    return workspace_id


def _write_enabled() -> bool:
    return os.getenv("SUPPLYBEACON_MASTER_WRITE_ENABLED", "false").lower() == "true"


def _require_write() -> None:
    if not _write_enabled():
        raise HTTPException(
            status_code=403,
            detail=(
                "BOM imports are disabled. Enable "
                "SUPPLYBEACON_MASTER_WRITE_ENABLED for local development only."
            ),
        )


@router.get("/status")
def status(workspace_id: str = Query(default="demo")) -> dict[str, Any]:
    workspace_id = _validate_workspace_id(workspace_id)
    with managed_connection() as connection:
        counts = connection.execute(
            """
            SELECT COUNT(DISTINCT product_node_id) AS products,
                   COUNT(DISTINCT component_node_id) AS components,
                   COUNT(*) AS lines
            FROM bom_lines WHERE workspace_id = ?
            """,
            (workspace_id,),
        ).fetchone()
    return {
        "workspace_id": workspace_id,
        "write_enabled": _write_enabled(),
        "counts": dict(counts),
        "supported_file_types": ["csv", "xlsx"],
        "maximum_file_bytes": MAX_FILE_BYTES,
        "maximum_data_rows": 50_000,
        "workspace_isolation": "DATA_PARTITION_ONLY_AUTH_NOT_ENFORCED",
        "provenance": "CUSTOMER_PROVIDED",
    }


@router.get("/template.csv")
def template() -> StreamingResponse:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(TEMPLATE_HEADERS)
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="customer_bom_template.csv"'},
    )


@router.post("/import/preview")
async def import_preview(
    workspace_id: str = Form(...),
    column_mapping: str = Form(default="{}"),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    _require_write()
    workspace_id = _validate_workspace_id(workspace_id)
    if not file.filename:
        raise HTTPException(status_code=422, detail="Choose a CSV or XLSX file.")
    content = await file.read(MAX_FILE_BYTES + 1)
    await file.close()
    try:
        mapping = json.loads(column_mapping)
        if not isinstance(mapping, dict):
            raise ValueError("Column mapping must be a JSON object.")
        return await run_in_threadpool(
            preview_import,
            workspace_id,
            file.filename,
            content,
            mapping,
        )
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/import/{batch_id}/confirm")
def import_confirm(batch_id: str, workspace_id: str = Query(...)) -> dict[str, Any]:
    _require_write()
    workspace_id = _validate_workspace_id(workspace_id)
    try:
        return confirm_import(workspace_id, batch_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/workspaces/{workspace_id}/products")
def products(workspace_id: str) -> dict[str, Any]:
    return list_products(_validate_workspace_id(workspace_id))


@router.get("/workspaces/{workspace_id}/analysis")
def analysis(workspace_id: str) -> dict[str, Any]:
    return analyze_workspace(_validate_workspace_id(workspace_id))


@router.get("/workspaces/{workspace_id}/graph")
def graph(
    workspace_id: str,
    limit: int = Query(default=MAX_GRAPH_LINES, ge=1, le=MAX_GRAPH_LINES),
) -> dict[str, Any]:
    return build_workspace_graph(_validate_workspace_id(workspace_id), limit)
