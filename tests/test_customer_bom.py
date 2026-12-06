from __future__ import annotations

import io
import sqlite3

from fastapi.testclient import TestClient
from openpyxl import Workbook

from src.api.app import app


def _upload(client: TestClient, workspace_id: str, csv_text: str):
    return client.post(
        "/bom/import/preview",
        data={"workspace_id": workspace_id, "column_mapping": "{}"},
        files={"file": ("customer-bom.csv", io.BytesIO(csv_text.encode()), "text/csv")},
    )


def _csv_line(component_id: str, component_name: str, supplier_name: str = "Supplier A") -> str:
    return (
        f"P-1,Controller,BOM-1,Rev-A,{component_id},{component_name},"
        f"{supplier_name},Chennai,2,ea,R1,High,,Source.csv,2000-04-10"
    )


def test_customer_bom_import_is_partitioned_and_replaces_only_matching_version(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("SUPPLYBEACON_MASTER_DB_PATH", str(tmp_path / "master.db"))
    monkeypatch.setenv("SUPPLYBEACON_MASTER_WRITE_ENABLED", "true")
    client = TestClient(app)
    headers = (
        "product_id,product_name,bom_id,bom_version,component_id,component_name,"
        "supplier_name,supplier_location,quantity,unit,reference_designator,criticality,"
        "alternative_component_id,source,effective_date\n"
    )

    preview = _upload(
        client,
        "workspace-a",
        headers + _csv_line("C-1", "Power IC") + "\n" + _csv_line("C-2", "Memory"),
    )
    assert preview.status_code == 200
    assert preview.json()["summary"]["valid_rows"] == 2
    assert client.get("/bom/status?workspace_id=workspace-a").json()["counts"]["lines"] == 0

    first_confirm = client.post(
        f"/bom/import/{preview.json()['batch_id']}/confirm?workspace_id=workspace-a"
    )
    assert first_confirm.status_code == 200
    assert first_confirm.json()["lines_imported"] == 2

    replacement = _upload(client, "workspace-a", headers + _csv_line("C-3", "New Memory"))
    assert replacement.status_code == 200
    assert client.post(
        f"/bom/import/{replacement.json()['batch_id']}/confirm?workspace_id=workspace-a"
    ).status_code == 200

    next_version_csv = headers + _csv_line("C-4", "Next Revision")
    next_version_csv = next_version_csv.replace("BOM-1,Rev-A", "BOM-1,Rev-B")
    next_version = _upload(client, "workspace-a", next_version_csv)
    assert next_version.status_code == 200
    assert client.post(
        f"/bom/import/{next_version.json()['batch_id']}/confirm?workspace_id=workspace-a"
    ).status_code == 200
    future_version_csv = (headers + _csv_line("C-5", "Future Revision")).replace(
        "BOM-1,Rev-A", "BOM-1,Rev-C"
    ).replace("2000-04-10", "2999-04-10")
    future_version = _upload(client, "workspace-a", future_version_csv)
    assert future_version.status_code == 200
    assert client.post(
        f"/bom/import/{future_version.json()['batch_id']}/confirm?workspace_id=workspace-a"
    ).status_code == 200

    status = client.get("/bom/status?workspace_id=workspace-a").json()
    assert status["counts"] == {"products": 1, "components": 3, "lines": 3}
    assert client.get("/bom/status?workspace_id=workspace-b").json()["counts"]["lines"] == 0
    analysis = client.get("/bom/workspaces/workspace-a/analysis").json()
    assert analysis["line_count"] == 1
    assert analysis["active_versions"][0]["bom_version"] == "Rev-B"
    assert analysis["single_sourced_components"]
    assert analysis["supplier_concentration"][0]["evidence_sample"][0]["source_reference"] == "Source.csv"
    assert all(
        candidate["validation_status"] == "UNVERIFIED"
        for candidate in analysis["alternative_candidates"]
    )
    graph = client.get("/bom/workspaces/workspace-a/graph").json()
    assert graph["provenance"] == "CUSTOMER_PROVIDED"
    assert graph["line_count"] == 1
    graph_node_ids = {node["id"] for node in graph["nodes"]}
    assert all(edge["source"] in graph_node_ids and edge["target"] in graph_node_ids for edge in graph["edges"])
    assert all(edge["provenance"] == "CUSTOMER_PROVIDED" for edge in graph["edges"])
    assert all(edge["source_reference"] == "Source.csv" for edge in graph["edges"])


def test_customer_bom_duplicate_rows_block_confirmation(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPPLYBEACON_MASTER_DB_PATH", str(tmp_path / "master.db"))
    monkeypatch.setenv("SUPPLYBEACON_MASTER_WRITE_ENABLED", "true")
    client = TestClient(app)
    headers = "product_id,product_name,bom_id,bom_version,component_id,component_name\n"
    line = "P-1,Controller,BOM-1,Rev-A,C-1,Power IC"
    preview = _upload(client, "workspace-a", headers + line + "\n" + line)

    assert preview.status_code == 200
    assert preview.json()["summary"]["duplicate_rows"] == 1
    assert preview.json()["summary"]["confirmation_blocked"] is True
    confirmation = client.post(
        f"/bom/import/{preview.json()['batch_id']}/confirm?workspace_id=workspace-a"
    )
    assert confirmation.status_code == 409
    assert client.get("/bom/status?workspace_id=workspace-a").json()["counts"]["lines"] == 0


def test_customer_bom_xlsx_preview_maps_headers_and_validates_dates(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPPLYBEACON_MASTER_DB_PATH", str(tmp_path / "master.db"))
    monkeypatch.setenv("SUPPLYBEACON_MASTER_WRITE_ENABLED", "true")
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["Product ID", "Product Name", "BOM ID", "BOM Version", "Component ID", "Component Name", "Effective Date"])
    worksheet.append(["P-1", "Controller", "BOM-1", "Rev-A", "C-1", "Power IC", "2000-04-10"])
    content = io.BytesIO()
    workbook.save(content)
    client = TestClient(app)

    response = client.post(
        "/bom/import/preview",
        data={"workspace_id": "workspace-a", "column_mapping": "{}"},
        files={"file": ("customer-bom.xlsx", content.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["summary"]["valid_rows"] == 1
    assert body["column_mapping"]["product_id"] == "Product ID"


def test_customer_bom_write_gate_and_workspace_id_validation(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPPLYBEACON_MASTER_DB_PATH", str(tmp_path / "master.db"))
    monkeypatch.delenv("SUPPLYBEACON_MASTER_WRITE_ENABLED", raising=False)
    client = TestClient(app)
    blocked = client.post(
        "/bom/import/preview",
        data={"workspace_id": "demo", "column_mapping": "{}"},
        files={"file": ("bom.csv", io.BytesIO(b"a,b\n1,2"), "text/csv")},
    )
    assert blocked.status_code == 403
    invalid_workspace = client.get("/bom/status?workspace_id=../other")
    assert invalid_workspace.status_code == 422


def test_customer_bom_expired_preview_cannot_be_confirmed_and_payload_is_cleared(
    monkeypatch, tmp_path
):
    database = tmp_path / "master.db"
    monkeypatch.setenv("SUPPLYBEACON_MASTER_DB_PATH", str(database))
    monkeypatch.setenv("SUPPLYBEACON_MASTER_WRITE_ENABLED", "true")
    client = TestClient(app)
    headers = "product_id,product_name,bom_id,bom_version,component_id,component_name\n"
    preview = _upload(client, "workspace-a", headers + "P-1,Controller,BOM-1,Rev-A,C-1,Power IC")
    assert preview.status_code == 200
    connection = sqlite3.connect(database)
    connection.execute(
        "UPDATE bom_import_batches SET created_at = ? WHERE id = ?",
        ("2000-01-01T00:00:00+00:00", preview.json()["batch_id"]),
    )
    connection.commit()
    connection.close()

    expired = client.post(
        f"/bom/import/{preview.json()['batch_id']}/confirm?workspace_id=workspace-a"
    )
    assert expired.status_code == 409
    connection = sqlite3.connect(database)
    status, payload = connection.execute(
        "SELECT status, payload FROM bom_import_batches WHERE id = ?",
        (preview.json()["batch_id"],),
    ).fetchone()
    connection.close()
    assert status == "EXPIRED"
    assert payload == "[]"


def test_customer_bom_rejects_non_finite_quantities(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPPLYBEACON_MASTER_DB_PATH", str(tmp_path / "master.db"))
    monkeypatch.setenv("SUPPLYBEACON_MASTER_WRITE_ENABLED", "true")
    client = TestClient(app)
    csv_text = (
        "product_id,product_name,bom_id,bom_version,component_id,component_name,quantity\n"
        "P-1,Controller,BOM-1,Rev-A,C-1,Power IC,NaN\n"
    )
    preview = _upload(client, "workspace-a", csv_text)
    assert preview.status_code == 200
    assert preview.json()["summary"]["invalid_rows"] == 1
    assert "finite and non-negative" in preview.json()["rows"][0]["errors"][0]


def test_customer_bom_validation_reports_physical_source_row_numbers(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPPLYBEACON_MASTER_DB_PATH", str(tmp_path / "master.db"))
    monkeypatch.setenv("SUPPLYBEACON_MASTER_WRITE_ENABLED", "true")
    client = TestClient(app)
    csv_text = (
        "product_id,product_name,bom_id,bom_version,component_id,component_name\n"
        "P-1,Controller,BOM-1,Rev-A,C-1,Power IC\n"
        "\n"
        "P-1,Controller,BOM-1,Rev-A,,\n"
    )
    preview = _upload(client, "workspace-a", csv_text)
    assert preview.status_code == 200
    invalid_row = next(row for row in preview.json()["rows"] if not row["valid"])
    assert invalid_row["row_number"] == 4
    assert "row 4" in invalid_row["errors"][0]
