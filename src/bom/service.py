from __future__ import annotations

import csv
import hashlib
import io
import itertools
import json
import math
import re
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

import networkx as nx
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from src.bom.repository import batch_dict, connect, managed_connection

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_ROWS = 50_000
MAX_XLSX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_XLSX_MEMBERS = 2_000
MAX_GRAPH_LINES = 10_000
MAX_ANALYSIS_ITEMS = 500
EVIDENCE_SAMPLE_SIZE = 5
PREVIEW_ROWS = 50
PREVIEW_TTL = timedelta(hours=24)

FIELD_ALIASES = {
    "product_id": ("product id", "product_id", "product code", "customer product id"),
    "product_name": ("product name", "product_name", "finished good", "product"),
    "bom_id": ("bom id", "bom_id", "bill of materials id"),
    "bom_version": ("bom version", "bom_version", "version", "revision"),
    "component_id": ("component id", "component_id", "internal component id"),
    "component_name": ("component name", "component_name", "component", "part name"),
    "manufacturer": ("manufacturer", "component manufacturer", "oem"),
    "manufacturer_part_number": (
        "manufacturer part number",
        "manufacturer_part_number",
        "mpn",
        "part number",
    ),
    "supplier_id": ("supplier id", "supplier_id", "vendor id"),
    "supplier_name": ("supplier name", "supplier_name", "supplier", "vendor"),
    "supplier_location": ("supplier location", "supplier_location", "site", "supplier site"),
    "quantity": ("quantity", "qty", "quantity per"),
    "unit": ("unit", "uom", "unit of measure"),
    "reference_designator": ("reference designator", "reference_designator", "refdes"),
    "criticality": ("criticality", "component criticality"),
    "lead_time_days": ("lead time days", "lead_time_days", "lead time"),
    "alternative_component_id": (
        "alternative component id",
        "alternative_component_id",
        "alternate part number",
        "alternate component",
    ),
    "source": ("source", "source reference", "source document"),
    "effective_date": ("effective date", "effective_date", "valid from"),
}
CANONICAL_FIELDS = tuple(FIELD_ALIASES)
def _normalize_header(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").strip().lower()).strip()


def stable_node_id(kind: str, workspace_id: str, source_key: str) -> str:
    value = f"{workspace_id}\x1f{kind}\x1f{source_key.strip().casefold()}"
    return f"{kind}:{hashlib.sha256(value.encode('utf-8')).hexdigest()[:24]}"


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _read_file(filename: str, content: bytes) -> tuple[list[str], list[tuple[int, dict[str, Any]]]]:
    suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if suffix == "csv":
        try:
            reader = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""))
            rows = list(itertools.islice(reader, MAX_ROWS + 2))
        except (UnicodeDecodeError, csv.Error) as exc:
            raise ValueError(f"Could not read the CSV file: {exc}") from exc
        if len(rows) > MAX_ROWS + 1:
            raise ValueError(f"Files may contain at most {MAX_ROWS:,} data rows.")
        if not rows:
            raise ValueError("The uploaded file is empty.")
        headers = [_cell_text(value) for value in rows[0]]
        records = [
            (
                row_number,
                {
                    headers[index]: _cell_text(values[index]) if index < len(values) else ""
                    for index in range(len(headers))
                },
            )
            for row_number, values in enumerate(rows[1:], start=2)
            if any(_cell_text(value) for value in values)
        ]
    elif suffix == "xlsx":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                members = archive.infolist()
                if len(members) > MAX_XLSX_MEMBERS:
                    raise ValueError("The XLSX file contains too many internal entries.")
                if sum(member.file_size for member in members) > MAX_XLSX_UNCOMPRESSED_BYTES:
                    raise ValueError("The XLSX file expands beyond the allowed size.")
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            try:
                worksheet = workbook.worksheets[0]
                rows = list(itertools.islice(worksheet.iter_rows(values_only=True), MAX_ROWS + 2))
            finally:
                workbook.close()
        except (zipfile.BadZipFile, InvalidFileException, OSError, ValueError) as exc:
            raise ValueError(f"Could not read the XLSX file: {exc}") from exc
        if len(rows) > MAX_ROWS + 1:
            raise ValueError(f"Files may contain at most {MAX_ROWS:,} data rows.")
        if not rows:
            raise ValueError("The uploaded file is empty.")
        headers = [_cell_text(value) for value in rows[0]]
        records = [
            (
                row_number,
                {
                    headers[index]: _cell_text(values[index]) if index < len(values) else ""
                    for index in range(len(headers))
                },
            )
            for row_number, values in enumerate(rows[1:], start=2)
            if any(_cell_text(value) for value in values)
        ]
    else:
        raise ValueError("Choose a .csv or .xlsx file. Legacy .xls files are not supported.")

    if not headers or not any(headers):
        raise ValueError("The first row must contain column headers.")
    normalized_headers = [_normalize_header(header) for header in headers]
    if len(set(normalized_headers)) != len(normalized_headers):
        raise ValueError("Column headers must be unique after normalization.")
    return headers, records


def _resolve_mapping(
    headers: list[str], requested: dict[str, Any] | None
) -> dict[str, str]:
    requested = requested or {}
    unknown_fields = set(requested) - set(CANONICAL_FIELDS)
    if unknown_fields:
        raise ValueError(f"Unknown column mapping fields: {', '.join(sorted(unknown_fields))}.")
    available = {_normalize_header(header): header for header in headers}
    aliases = {
        field: {_normalize_header(alias) for alias in values}
        for field, values in FIELD_ALIASES.items()
    }
    mapping: dict[str, str] = {}
    for field in CANONICAL_FIELDS:
        if field in requested and requested[field] == "":
            continue
        source = requested.get(field)
        if source:
            if source not in headers:
                raise ValueError(f"Mapped column for {field} is not present in the file.")
            mapping[field] = source
            continue
        match = next(
            (header for normalized, header in available.items() if normalized in aliases[field]),
            None,
        )
        if match:
            mapping[field] = match
    return mapping


def _parse_number(value: str, field: str, row_number: int, errors: list[str]) -> float | None:
    if not value:
        return None
    try:
        parsed = float(value)
    except ValueError:
        errors.append(f"{field} must be a number (row {row_number}).")
        return None
    if not math.isfinite(parsed) or parsed < 0:
        errors.append(f"{field} must be finite and non-negative (row {row_number}).")
        return None
    return parsed


def _normalize_row(
    source: dict[str, Any],
    mapping: dict[str, str],
    workspace_id: str,
    row_number: int,
) -> tuple[dict[str, Any] | None, list[str]]:
    values = {
        field: _cell_text(source.get(column, "")) if column else ""
        for field, column in mapping.items()
    }
    errors: list[str] = []
    product_key = values.get("product_id") or values.get("product_name")
    component_key = (
        values.get("component_id")
        or values.get("manufacturer_part_number")
        or values.get("component_name")
    )
    if not product_key:
        errors.append(f"Product ID or product name is required (row {row_number}).")
    if not component_key:
        errors.append(
            "Component ID, manufacturer part number, or component name is required "
            f"(row {row_number})."
        )
    if not values.get("bom_id"):
        errors.append(f"BOM ID is required (row {row_number}).")
    if not values.get("bom_version"):
        errors.append(f"BOM version is required (row {row_number}).")
    quantity = _parse_number(values.get("quantity", ""), "Quantity", row_number, errors)
    lead_time_value = values.get("lead_time_days", "")
    lead_time_days: int | None = None
    if lead_time_value:
        try:
            lead_time_number = float(lead_time_value)
            if not math.isfinite(lead_time_number) or not lead_time_number.is_integer() or lead_time_number < 0:
                raise ValueError
            lead_time_days = int(lead_time_number)
        except ValueError:
            errors.append(f"Lead time days must be a non-negative whole number (row {row_number}).")
    effective_date = values.get("effective_date") or None
    if effective_date:
        try:
            date.fromisoformat(effective_date)
        except ValueError:
            errors.append(f"Effective date must use YYYY-MM-DD format (row {row_number}).")
    if errors:
        return None, errors

    product_id = values.get("product_id") or None
    product_name = values.get("product_name") or None
    component_id = values.get("component_id") or None
    component_name = values.get("component_name") or None
    manufacturer_part_number = values.get("manufacturer_part_number") or None
    bom_id = values["bom_id"]
    bom_version = values["bom_version"]
    supplier_id = values.get("supplier_id") or None
    supplier_name = values.get("supplier_name") or None
    manufacturer = values.get("manufacturer") or None
    return {
        "row_number": row_number,
        "bom_id": bom_id,
        "bom_version": bom_version,
        "product_id": product_id,
        "product_name": product_name,
        "product_node_id": stable_node_id("CUSTOMER_PRODUCT", workspace_id, product_key),
        "component_id": component_id,
        "component_name": component_name,
        "component_node_id": stable_node_id("CUSTOMER_COMPONENT", workspace_id, component_key),
        "manufacturer": manufacturer,
        "manufacturer_node_id": stable_node_id(
            "MANUFACTURER", workspace_id, manufacturer
        ) if manufacturer else None,
        "manufacturer_part_number": manufacturer_part_number,
        "supplier_id": supplier_id,
        "supplier_name": supplier_name,
        "supplier_node_id": stable_node_id(
            "SUPPLIER", workspace_id, supplier_id or supplier_name
        ) if supplier_id or supplier_name else None,
        "supplier_location": values.get("supplier_location") or None,
        "supplier_location_node_id": stable_node_id(
            "SUPPLIER_LOCATION",
            workspace_id,
            f"{supplier_id or supplier_name}\x1f{values.get('supplier_location')}",
        ) if values.get("supplier_location") and (supplier_id or supplier_name) else None,
        "quantity": quantity,
        "unit": values.get("unit") or None,
        "reference_designator": values.get("reference_designator") or None,
        "criticality": values.get("criticality") or None,
        "lead_time_days": lead_time_days,
        "alternative_component_id": values.get("alternative_component_id") or None,
        "source": values.get("source") or None,
        "effective_date": effective_date,
        "provenance": "CUSTOMER_PROVIDED",
    }, []


def preview_import(
    workspace_id: str,
    filename: str,
    content: bytes,
    requested_mapping: dict[str, Any] | None,
) -> dict[str, Any]:
    if len(content) > MAX_FILE_BYTES:
        raise ValueError(f"Files may not exceed {MAX_FILE_BYTES // (1024 * 1024)} MB.")
    headers, records = _read_file(filename, content)
    mapping = _resolve_mapping(headers, requested_mapping)
    if not mapping:
        raise ValueError("No BOM columns were recognized. Map columns before previewing.")

    group_products: dict[tuple[str, str], str] = {}
    group_effective_dates: dict[tuple[str, str], str | None] = {}
    seen_rows: dict[str, int] = {}
    results: list[dict[str, Any]] = []
    valid_rows: list[dict[str, Any]] = []
    duplicate_count = 0
    for row_number, source in records:
        row, errors = _normalize_row(source, mapping, workspace_id, row_number)
        if row:
            group_key = (row["bom_id"], row["bom_version"])
            product_key = row["product_node_id"]
            previous_product = group_products.get(group_key)
            if previous_product and previous_product != product_key:
                errors.append(
                    f"BOM {row['bom_id']} version {row['bom_version']} contains multiple "
                    f"products (row {row_number})."
                )
            else:
                group_products[group_key] = product_key
            if group_key in group_effective_dates and group_effective_dates[group_key] != row["effective_date"]:
                errors.append(
                    f"BOM {row['bom_id']} version {row['bom_version']} has inconsistent "
                    f"effective dates (row {row_number})."
                )
            else:
                group_effective_dates[group_key] = row["effective_date"]
            signature = json.dumps(
                {key: value for key, value in row.items() if key != "row_number"},
                sort_keys=True,
                separators=(",", ":"),
            )
            previous_row = seen_rows.get(signature)
            if previous_row:
                duplicate_count += 1
                errors.append(f"Exact duplicate of row {previous_row} (row {row_number}).")
            else:
                seen_rows[signature] = row_number
            if not errors:
                valid_rows.append(row)
        results.append({
            "row_number": row_number,
            "valid": not errors,
            "errors": errors,
            "values": row,
        })

    summary = {
        "file_rows": len(records),
        "valid_rows": len(valid_rows),
        "invalid_rows": len(records) - len(valid_rows),
        "duplicate_rows": duplicate_count,
        "bom_versions": len({(row["bom_id"], row["bom_version"]) for row in valid_rows}),
        "confirmation_blocked": len(records) == 0 or len(valid_rows) != len(records),
    }
    created_at = datetime.now(timezone.utc)
    batch_id = hashlib.sha256(
        f"{workspace_id}\x1f{filename}\x1f{created_at.isoformat()}".encode()
    ).hexdigest()
    with managed_connection() as connection:
        connection.execute(
            "DELETE FROM bom_import_batches WHERE status = 'PREVIEW' AND created_at < ?",
            ((created_at - PREVIEW_TTL).isoformat(),),
        )
        connection.execute(
            """
            INSERT INTO bom_import_batches
              (id, workspace_id, status, filename_type, column_mapping, summary, payload, created_at)
            VALUES (?, ?, 'PREVIEW', ?, ?, ?, ?, ?)
            """,
            (
                batch_id,
                workspace_id,
                filename.rsplit(".", 1)[-1].lower(),
                json.dumps(mapping),
                json.dumps(summary),
                json.dumps(valid_rows, separators=(",", ":")),
                created_at.isoformat(),
            ),
        )
        connection.commit()
    return {
        "batch_id": batch_id,
        "workspace_id": workspace_id,
        "file_type": filename.rsplit(".", 1)[-1].lower(),
        "headers": headers,
        "column_mapping": mapping,
        "summary": summary,
        "rows": results[:PREVIEW_ROWS],
        "preview_truncated": len(results) > PREVIEW_ROWS,
    }


def confirm_import(workspace_id: str, batch_id: str) -> dict[str, Any]:
    connection = connect()
    try:
        connection.execute("BEGIN IMMEDIATE")
        record = connection.execute(
            """
            SELECT * FROM bom_import_batches
            WHERE id = ? AND workspace_id = ?
            """,
            (batch_id, workspace_id),
        ).fetchone()
        if record is None:
            connection.rollback()
            raise LookupError("Import preview was not found in this workspace.")
        batch = batch_dict(record)
        if batch["status"] != "PREVIEW":
            connection.rollback()
            raise ValueError("This import preview has already been confirmed.")
        if datetime.fromisoformat(batch["created_at"]) < datetime.now(timezone.utc) - PREVIEW_TTL:
            connection.execute(
                """
                UPDATE bom_import_batches SET status = 'EXPIRED', payload = '[]'
                WHERE id = ? AND workspace_id = ?
                """,
                (batch_id, workspace_id),
            )
            connection.commit()
            raise ValueError("This import preview expired after 24 hours. Upload the file again.")
        if batch["summary"]["confirmation_blocked"]:
            connection.rollback()
            raise ValueError("Correct all invalid or duplicate rows before confirming.")

        payload = json.loads(batch["payload"])
        grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for row in payload:
            grouped[(row["bom_id"], row["bom_version"])].append(row)
        imported_at = datetime.now(timezone.utc).isoformat()
        for (bom_id, bom_version), rows in grouped.items():
            first = rows[0]
            connection.execute(
                """
                INSERT INTO bom_versions
                  (workspace_id, bom_id, bom_version, product_node_id, product_id,
                   product_name, effective_date, source, provenance, imported_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'CUSTOMER_PROVIDED', ?)
                ON CONFLICT(workspace_id, bom_id, bom_version) DO UPDATE SET
                  product_node_id = excluded.product_node_id,
                  product_id = excluded.product_id,
                  product_name = excluded.product_name,
                  effective_date = excluded.effective_date,
                  source = excluded.source,
                  provenance = excluded.provenance,
                  imported_at = excluded.imported_at
                """,
                (
                    workspace_id,
                    bom_id,
                    bom_version,
                    first["product_node_id"],
                    first["product_id"],
                    first["product_name"],
                    first["effective_date"],
                    first["source"],
                    imported_at,
                ),
            )
            connection.execute(
                """
                DELETE FROM bom_lines
                WHERE workspace_id = ? AND bom_id = ? AND bom_version = ?
                """,
                (workspace_id, bom_id, bom_version),
            )
            for row in rows:
                line_id = stable_node_id(
                    "BOM_LINE",
                    workspace_id,
                    f"{bom_id}\x1f{bom_version}\x1f{row['row_number']}",
                )
                connection.execute(
                    """
                    INSERT INTO bom_lines (
                      id, workspace_id, bom_id, bom_version, line_number, product_node_id,
                      product_id, product_name, component_node_id, component_id, component_name,
                      manufacturer, manufacturer_part_number, supplier_node_id, supplier_id,
                      supplier_name, supplier_location, quantity, unit, reference_designator,
                      criticality, lead_time_days, alternative_component_id, source,
                      effective_date, provenance
                    ) VALUES (
                      ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                      'CUSTOMER_PROVIDED'
                    )
                    """,
                    (
                        line_id,
                        workspace_id,
                        bom_id,
                        bom_version,
                        row["row_number"],
                        row["product_node_id"],
                        row["product_id"],
                        row["product_name"],
                        row["component_node_id"],
                        row["component_id"],
                        row["component_name"],
                        row["manufacturer"],
                        row["manufacturer_part_number"],
                        row["supplier_node_id"],
                        row["supplier_id"],
                        row["supplier_name"],
                        row["supplier_location"],
                        row["quantity"],
                        row["unit"],
                        row["reference_designator"],
                        row["criticality"],
                        row["lead_time_days"],
                        row["alternative_component_id"],
                        row["source"],
                        row["effective_date"],
                    ),
                )
        connection.execute(
            """
            UPDATE bom_import_batches
            SET status = 'CONFIRMED', confirmed_at = ?, payload = '[]'
            WHERE id = ? AND workspace_id = ?
            """,
            (imported_at, batch_id, workspace_id),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    return {
        "batch_id": batch_id,
        "workspace_id": workspace_id,
        "status": "CONFIRMED",
        "bom_versions_replaced": len(grouped),
        "lines_imported": len(payload),
        "provenance": "CUSTOMER_PROVIDED",
        "warning": "Workspace IDs partition records; application authentication does not enforce tenant authorization.",
    }


def list_products(workspace_id: str) -> dict[str, Any]:
    with managed_connection() as connection:
        rows = connection.execute(
            """
            WITH ranked_versions AS (
              SELECT bom_id, bom_version, product_node_id, product_id, product_name,
                     imported_at, effective_date,
                     ROW_NUMBER() OVER (
                       PARTITION BY bom_id
                       ORDER BY COALESCE(effective_date, '') DESC, imported_at DESC, bom_version DESC
                     ) AS version_rank
              FROM bom_versions
              WHERE workspace_id = ?
                AND (effective_date IS NULL OR date(effective_date) <= date('now'))
            )
            SELECT product_node_id, product_id, product_name, COUNT(DISTINCT bom_id) AS bom_count,
                   MAX(imported_at) AS imported_at
            FROM ranked_versions
            WHERE version_rank = 1
            GROUP BY product_node_id, product_id, product_name
            ORDER BY COALESCE(product_name, product_id, product_node_id)
            """,
            (workspace_id,),
        ).fetchall()
    return {"workspace_id": workspace_id, "products": [dict(row) for row in rows]}


def analyze_workspace(workspace_id: str) -> dict[str, Any]:
    with managed_connection() as connection:
        rows = connection.execute(
            """
            WITH ranked_versions AS (
              SELECT bom_id, bom_version, effective_date, imported_at,
                     ROW_NUMBER() OVER (
                       PARTITION BY bom_id
                       ORDER BY COALESCE(effective_date, '') DESC, imported_at DESC, bom_version DESC
                     ) AS version_rank
              FROM bom_versions
              WHERE workspace_id = ?
                AND (effective_date IS NULL OR date(effective_date) <= date('now'))
            )
            SELECT line.id, line.bom_id, line.bom_version, line.product_node_id,
                   line.product_id, line.product_name, line.component_node_id, line.component_id,
                   line.component_name, line.manufacturer, line.manufacturer_part_number,
                   line.supplier_node_id, line.supplier_id, line.supplier_name,
                   line.supplier_location, line.quantity, line.unit, line.reference_designator,
                   line.criticality, line.lead_time_days, line.alternative_component_id,
                   line.source, line.effective_date, line.provenance
            FROM bom_lines AS line
            JOIN ranked_versions AS version
              ON version.bom_id = line.bom_id AND version.bom_version = line.bom_version
            WHERE line.workspace_id = ? AND version.version_rank = 1
            ORDER BY line.bom_id, line.bom_version, line.line_number
            """,
            (workspace_id, workspace_id),
        ).fetchall()
        active_versions = connection.execute(
            """
            WITH ranked_versions AS (
              SELECT bom_id, bom_version, effective_date, imported_at,
                     ROW_NUMBER() OVER (
                       PARTITION BY bom_id
                       ORDER BY COALESCE(effective_date, '') DESC, imported_at DESC, bom_version DESC
                     ) AS version_rank
              FROM bom_versions
              WHERE workspace_id = ?
                AND (effective_date IS NULL OR date(effective_date) <= date('now'))
            )
            SELECT bom_id, bom_version, effective_date, imported_at
            FROM ranked_versions WHERE version_rank = 1
            ORDER BY bom_id
            """,
            (workspace_id,),
        ).fetchall()
    lines = [dict(row) for row in rows]
    component_suppliers: dict[str, set[str]] = defaultdict(set)
    supplier_components: dict[str, set[str]] = defaultdict(set)
    supplier_labels: dict[str, str] = {}
    component_labels: dict[str, str] = {}
    component_products: dict[str, set[str]] = defaultdict(set)
    criticality_by_component: dict[str, set[str]] = defaultdict(set)
    component_evidence: dict[str, list[dict[str, Any]]] = defaultdict(list)
    supplier_component_evidence: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    alternative_evidence: dict[str, list[dict[str, Any]]] = defaultdict(list)
    criticality_evidence: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in lines:
        component_id = row["component_node_id"]
        evidence = {
            "line_id": row["id"],
            "bom_id": row["bom_id"],
            "bom_version": row["bom_version"],
            "source_reference": row["source"],
            "effective_date": row["effective_date"],
        }
        component_labels[component_id] = (
            row["component_name"] or row["manufacturer_part_number"] or row["component_id"] or component_id
        )
        component_products[component_id].add(row["product_node_id"])
        if len(component_evidence[component_id]) < EVIDENCE_SAMPLE_SIZE:
            component_evidence[component_id].append(evidence)
        if row["criticality"]:
            criticality_by_component[component_id].add(row["criticality"])
            if len(criticality_evidence[component_id]) < EVIDENCE_SAMPLE_SIZE:
                criticality_evidence[component_id].append({
                    **evidence,
                    "criticality": row["criticality"],
                })
        supplier_id = row["supplier_node_id"]
        if supplier_id:
            component_suppliers[component_id].add(supplier_id)
            supplier_components[supplier_id].add(component_id)
            supplier_labels[supplier_id] = row["supplier_name"] or row["supplier_id"] or supplier_id
            pair_evidence = supplier_component_evidence[(supplier_id, component_id)]
            if len(pair_evidence) < EVIDENCE_SAMPLE_SIZE:
                pair_evidence.append({**evidence, "component_node_id": component_id})
        if row["alternative_component_id"]:
            alternative_samples = alternative_evidence[row["alternative_component_id"]]
            if len(alternative_samples) < EVIDENCE_SAMPLE_SIZE:
                alternative_samples.append({**evidence, "component_node_id": component_id})

    known_source_pairs = sum(len(suppliers) for suppliers in component_suppliers.values())
    supplier_concentration = [
        {
            "supplier_node_id": supplier_id,
            "supplier": supplier_labels[supplier_id],
            "component_count": len(component_ids),
            "share_of_known_component_supplier_pairs": (
                len(component_ids) / known_source_pairs if known_source_pairs else None
            ),
            "evidence_sample": [
                evidence
                for component_id in sorted(component_ids)
                for evidence in supplier_component_evidence[(supplier_id, component_id)]
            ][:EVIDENCE_SAMPLE_SIZE],
        }
        for supplier_id, component_ids in supplier_components.items()
    ]
    supplier_concentration.sort(key=lambda item: (-item["component_count"], item["supplier"]))
    single_sourced = [
        {
            "component_node_id": component_id,
            "component": component_labels[component_id],
            "supplier": supplier_labels[next(iter(suppliers))],
            "evidence_sample": supplier_component_evidence[
                (next(iter(suppliers)), component_id)
            ],
        }
        for component_id, suppliers in component_suppliers.items()
        if len(suppliers) == 1
    ]
    shared_components = [
        {
            "component_node_id": component_id,
            "component": component_labels[component_id],
            "product_count": len(products),
            "evidence_sample": component_evidence[component_id],
        }
        for component_id, products in component_products.items()
        if len(products) > 1
    ]
    alternatives = sorted({
        row["alternative_component_id"]
        for row in lines
        if row["alternative_component_id"]
    })
    return {
        "workspace_id": workspace_id,
        "provenance": "CUSTOMER_PROVIDED",
        "version_selection": "MOST_RECENT_EFFECTIVE_VERSION_PER_BOM_ID",
        "active_versions": [dict(row) for row in active_versions[:MAX_ANALYSIS_ITEMS]],
        "active_version_count": len(active_versions),
        "line_count": len(lines),
        "product_count": len({row["product_node_id"] for row in lines}),
        "component_count": len(component_labels),
        "known_supplier_count": len(supplier_labels),
        "components_without_supplier_data": sum(
            1 for component_id in component_labels if component_id not in component_suppliers
        ),
        "supplier_concentration_method": (
            "Share of distinct component-supplier pairs among rows with supplier data; "
            "not a spend, volume, inventory, or risk share."
        ),
        "supplier_concentration_count": len(supplier_concentration),
        "supplier_concentration": supplier_concentration[:MAX_ANALYSIS_ITEMS],
        "single_sourced_component_count": len(single_sourced),
        "single_sourced_components": single_sourced[:MAX_ANALYSIS_ITEMS],
        "shared_component_count": len(shared_components),
        "shared_components": shared_components[:MAX_ANALYSIS_ITEMS],
        "alternative_candidate_count": len(alternatives),
        "alternative_candidates": [
            {
                "candidate_component_id": component_id,
                "validation_status": "UNVERIFIED",
                "provenance": "CUSTOMER_PROVIDED",
                "evidence_sample": alternative_evidence[component_id],
            }
            for component_id in alternatives[:MAX_ANALYSIS_ITEMS]
        ],
        "criticality_label_count": len(criticality_by_component),
        "criticality_labels": [
            {
                "component_node_id": component_id,
                "component": component_labels[component_id],
                "source_labels": sorted(labels),
                "evidence_sample": criticality_evidence[component_id],
            }
            for component_id, labels in itertools.islice(
                criticality_by_component.items(), MAX_ANALYSIS_ITEMS
            )
        ],
        "truncated_lists": {
            "active_versions": len(active_versions) > MAX_ANALYSIS_ITEMS,
            "supplier_concentration": len(supplier_concentration) > MAX_ANALYSIS_ITEMS,
            "single_sourced_components": len(single_sourced) > MAX_ANALYSIS_ITEMS,
            "shared_components": len(shared_components) > MAX_ANALYSIS_ITEMS,
            "alternative_candidates": len(alternatives) > MAX_ANALYSIS_ITEMS,
            "criticality_labels": len(criticality_by_component) > MAX_ANALYSIS_ITEMS,
        },
        "limitations": [
            "No inventory, demand, spend, compatibility, or operational risk is inferred from BOM data.",
            "Alternative component IDs are customer-provided candidates, not verified substitutes.",
            "A missing supplier is reported as unknown, not as a supplier or sourcing relationship.",
        ],
    }


def list_workspace_versions(workspace_id: str) -> dict[str, Any]:
    with managed_connection() as connection:
        rows = connection.execute(
            """
            SELECT bom_id, bom_version, effective_date, imported_at
            FROM bom_versions
            WHERE workspace_id = ?
              AND (effective_date IS NULL OR date(effective_date) <= date('now'))
            ORDER BY bom_id, COALESCE(effective_date, '') DESC, imported_at DESC, bom_version DESC
            """,
            (workspace_id,),
        ).fetchall()
    versions = [dict(row) for row in rows]
    return {
        "workspace_id": workspace_id,
        "versions": versions,
        "version_count": len(versions),
        "provenance": "CUSTOMER_PROVIDED",
    }


def build_workspace_graph(
    workspace_id: str,
    limit: int = MAX_GRAPH_LINES,
    *,
    bom_id: str | None = None,
    bom_version: str | None = None,
) -> dict[str, Any]:
    if (bom_id is None) != (bom_version is None):
        raise ValueError("BOM ID and version must be provided together.")
    with managed_connection() as connection:
        if bom_id is not None and bom_version is not None:
            rows = connection.execute(
                """
                SELECT line.* FROM bom_lines AS line
                JOIN bom_versions AS version
                  ON version.workspace_id = line.workspace_id
                 AND version.bom_id = line.bom_id
                 AND version.bom_version = line.bom_version
                WHERE line.workspace_id = ?
                  AND line.bom_id = ?
                  AND line.bom_version = ?
                  AND (version.effective_date IS NULL OR date(version.effective_date) <= date('now'))
                ORDER BY line.bom_id, line.bom_version, line.line_number
                LIMIT ?
                """,
                (workspace_id, bom_id, bom_version, limit + 1),
            ).fetchall()
        else:
            rows = connection.execute(
                """
            WITH ranked_versions AS (
              SELECT bom_id, bom_version, effective_date, imported_at,
                     ROW_NUMBER() OVER (
                       PARTITION BY bom_id
                       ORDER BY COALESCE(effective_date, '') DESC, imported_at DESC, bom_version DESC
                     ) AS version_rank
              FROM bom_versions
              WHERE workspace_id = ?
                AND (effective_date IS NULL OR date(effective_date) <= date('now'))
            )
            SELECT line.* FROM bom_lines AS line
            JOIN ranked_versions AS version
              ON version.bom_id = line.bom_id AND version.bom_version = line.bom_version
            WHERE line.workspace_id = ? AND version.version_rank = 1
            ORDER BY line.bom_id, line.bom_version, line.line_number
            LIMIT ?
            """,
                (workspace_id, workspace_id, limit + 1),
            ).fetchall()
    truncated = len(rows) > limit
    graph_rows = [dict(row) for row in rows[:limit]]
    graph = nx.MultiDiGraph(workspace_id=workspace_id, provenance="CUSTOMER_PROVIDED")
    for row in graph_rows:
        product_id = row["product_node_id"]
        component_id = row["component_node_id"]
        line_id = row["id"]
        graph.add_node(
            product_id,
            node_type="CUSTOMER_PRODUCT",
            name=row["product_name"] or row["product_id"] or product_id,
            provenance=row["provenance"],
        )
        graph.add_node(
            component_id,
            node_type="CUSTOMER_COMPONENT",
            name=(
                row["component_name"]
                or row["manufacturer_part_number"]
                or row["component_id"]
                or component_id
            ),
            manufacturer_part_number=row["manufacturer_part_number"],
            provenance=row["provenance"],
        )
        graph.add_node(
            line_id,
            node_type="BOM_LINE",
            name=f"{row['bom_id']} {row['bom_version']} line {row['line_number']}",
            line_id=line_id,
            bom_id=row["bom_id"],
            bom_version=row["bom_version"],
            line_number=row["line_number"],
            source_reference=row["source"],
            effective_date=row["effective_date"],
            quantity=row["quantity"],
            unit=row["unit"],
            criticality=row["criticality"],
            lead_time_days=row["lead_time_days"],
            alternative_component_id=row["alternative_component_id"],
            provenance=row["provenance"],
        )
        graph.add_edge(
            product_id,
            component_id,
            key=line_id,
            relation_type="CONTAINS_COMPONENT",
            bom_id=row["bom_id"],
            bom_version=row["bom_version"],
            line_id=line_id,
            quantity=row["quantity"],
            unit=row["unit"],
            reference_designator=row["reference_designator"],
            criticality=row["criticality"],
            effective_date=row["effective_date"],
            source_reference=row["source"],
            provenance=row["provenance"],
        )
        graph.add_edge(
            product_id,
            line_id,
            key=f"{line_id}:product-line",
            relation_type="HAS_BOM_LINE",
            line_id=line_id,
            source_reference=row["source"],
            effective_date=row["effective_date"],
            provenance=row["provenance"],
        )
        graph.add_edge(
            line_id,
            component_id,
            key=f"{line_id}:line-component",
            relation_type="SPECIFIES_COMPONENT",
            line_id=line_id,
            source_reference=row["source"],
            effective_date=row["effective_date"],
            provenance=row["provenance"],
        )
        if row["manufacturer"]:
            manufacturer_id = stable_node_id("MANUFACTURER", workspace_id, row["manufacturer"])
            graph.add_node(
                manufacturer_id,
                node_type="MANUFACTURER",
                name=row["manufacturer"],
                provenance=row["provenance"],
            )
            graph.add_edge(
                component_id,
                manufacturer_id,
                key=f"{row['id']}:manufactured-by",
                relation_type="MANUFACTURED_BY",
                line_id=row["id"],
                source_reference=row["source"],
                effective_date=row["effective_date"],
                provenance=row["provenance"],
            )
        if row["supplier_node_id"]:
            supplier_id = row["supplier_node_id"]
            graph.add_node(
                supplier_id,
                node_type="SUPPLIER",
                name=row["supplier_name"] or row["supplier_id"] or supplier_id,
                provenance=row["provenance"],
            )
            graph.add_edge(
                component_id,
                supplier_id,
                key=f"{row['id']}:supplied-by",
                relation_type="SUPPLIED_BY",
                line_id=row["id"],
                source_system="CUSTOMER_PROVIDED",
                source_reference=row["source"],
                effective_date=row["effective_date"],
                provenance=row["provenance"],
            )
        if row["supplier_location"] and row["supplier_node_id"]:
            location_id = stable_node_id(
                "SUPPLIER_LOCATION",
                workspace_id,
                f"{row['supplier_id'] or row['supplier_name']}\x1f{row['supplier_location']}",
            )
            graph.add_node(
                location_id,
                node_type="SUPPLIER_LOCATION",
                name=row["supplier_location"],
                provenance=row["provenance"],
            )
            graph.add_edge(
                row["supplier_node_id"],
                location_id,
                key=f"{row['id']}:operates-at",
                relation_type="OPERATES_AT",
                line_id=row["id"],
                source_reference=row["source"],
                effective_date=row["effective_date"],
                provenance=row["provenance"],
            )
        if row["alternative_component_id"]:
            candidate_id = stable_node_id(
                "ALTERNATIVE_CANDIDATE", workspace_id, row["alternative_component_id"]
            )
            graph.add_node(
                candidate_id,
                node_type="ALTERNATIVE_CANDIDATE",
                name=row["alternative_component_id"],
                validation_status="UNVERIFIED",
                provenance=row["provenance"],
            )
            graph.add_edge(
                component_id,
                candidate_id,
                key=f"{row['id']}:alternative-candidate",
                relation_type="ALTERNATIVE_CANDIDATE",
                line_id=row["id"],
                validation_status="UNVERIFIED",
                source_reference=row["source"],
                effective_date=row["effective_date"],
                provenance=row["provenance"],
            )
    return {
        "workspace_id": workspace_id,
        "node_count": graph.number_of_nodes(),
        "edge_count": graph.number_of_edges(),
        "line_count": len(graph_rows),
        "truncated": truncated,
        "version_selection": (
            "EXPLICIT_BOM_VERSION" if bom_id is not None
            else "MOST_RECENT_EFFECTIVE_VERSION_PER_BOM_ID"
        ),
        "nodes": [{"id": node_id, **attributes} for node_id, attributes in graph.nodes(data=True)],
        "edges": [
            {**attributes, "source": source, "target": target}
            for source, target, attributes in graph.edges(data=True)
        ],
        "provenance": "CUSTOMER_PROVIDED",
        "limitations": [
            "This customer BOM graph is isolated from the shared base knowledge graph.",
            "Catalogue associations are not inventory; supplier and component links reflect only uploaded rows.",
            "Alternative candidate edges do not assert compatibility.",
        ],
    }
