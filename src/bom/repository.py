from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Any

from src.master_data.repository import connect as connect_master_database


def connect():
    connection = connect_master_database()
    connection.executescript("""
    CREATE TABLE IF NOT EXISTS bom_import_batches (
      id TEXT PRIMARY KEY,
      workspace_id TEXT NOT NULL,
      status TEXT NOT NULL,
      filename_type TEXT NOT NULL,
      column_mapping TEXT NOT NULL,
      summary TEXT NOT NULL,
      payload TEXT NOT NULL,
      created_at TEXT NOT NULL,
      confirmed_at TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_bom_batches_workspace
      ON bom_import_batches(workspace_id, created_at);
    CREATE TABLE IF NOT EXISTS bom_versions (
      workspace_id TEXT NOT NULL,
      bom_id TEXT NOT NULL,
      bom_version TEXT NOT NULL,
      product_node_id TEXT NOT NULL,
      product_id TEXT,
      product_name TEXT,
      effective_date TEXT,
      source TEXT,
      provenance TEXT NOT NULL,
      imported_at TEXT NOT NULL,
      PRIMARY KEY(workspace_id, bom_id, bom_version)
    );
    CREATE INDEX IF NOT EXISTS idx_bom_versions_workspace
      ON bom_versions(workspace_id, product_node_id);
    CREATE TABLE IF NOT EXISTS bom_lines (
      id TEXT PRIMARY KEY,
      workspace_id TEXT NOT NULL,
      bom_id TEXT NOT NULL,
      bom_version TEXT NOT NULL,
      line_number INTEGER NOT NULL,
      product_node_id TEXT NOT NULL,
      product_id TEXT,
      product_name TEXT,
      component_node_id TEXT NOT NULL,
      component_id TEXT,
      component_name TEXT,
      manufacturer TEXT,
      manufacturer_part_number TEXT,
      supplier_node_id TEXT,
      supplier_id TEXT,
      supplier_name TEXT,
      supplier_location TEXT,
      quantity REAL,
      unit TEXT,
      reference_designator TEXT,
      criticality TEXT,
      lead_time_days INTEGER,
      alternative_component_id TEXT,
      source TEXT,
      effective_date TEXT,
      provenance TEXT NOT NULL,
      UNIQUE(workspace_id, bom_id, bom_version, line_number)
    );
    CREATE INDEX IF NOT EXISTS idx_bom_lines_workspace
      ON bom_lines(workspace_id, bom_id, bom_version);
    """)
    connection.commit()
    return connection


@contextmanager
def managed_connection():
    connection = connect()
    try:
        yield connection
    finally:
        connection.close()


def batch_dict(row: Any) -> dict[str, Any]:
    result = dict(row)
    result["column_mapping"] = json.loads(result.pop("column_mapping"))
    result["summary"] = json.loads(result.pop("summary"))
    return result
