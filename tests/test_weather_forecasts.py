import csv
import json
from datetime import datetime
from pathlib import Path

import networkx as nx
import pytest
from fastapi.testclient import TestClient

from src.api import app as api_module
from src.dynamic_risk.weather_forecasts import (
    DEFAULT_DATASET,
    REQUIRED_COLUMNS,
    WeatherForecastDataError,
    _state_exposure,
    load_india_weather_forecasts,
)

NOW_ACTIVE = datetime.fromisoformat("2026-11-20T09:00:00+05:30")


def _record(feed: dict, state: str) -> dict:
    return next(row for row in feed["forecast_warnings"] if row["state_or_ut"] == state)


def _graph() -> nx.DiGraph:
    graph = nx.DiGraph()
    graph.add_node("W:OD", node_type="Warehouse", name="Odisha Warehouse", city="Bhubaneswar")
    graph.add_node("L:OD", node_type="Location", name="Bhubaneswar", city="Bhubaneswar", state="Odisha")
    graph.add_node("P:OD", node_type="Product", name="Board")
    graph.add_node("B:OD", node_type="Brand", name="Board Brand")
    graph.add_node("S:OD", node_type="Supplier", name="Board Supplier")
    graph.add_node("MODEL:OD", node_type="ProductModel", name="Catalog Model")
    graph.add_node("W:KA", node_type="Warehouse", name="Karnataka Warehouse", state="Karnataka", city="Bengaluru")
    graph.add_node("L:KA", node_type="Location", name="Bengaluru", city="Bengaluru", state="Karnataka")
    graph.add_edge("W:OD", "L:OD", relationship="LOCATED_IN", provenance="CURATED_LOCATION")
    graph.add_edge("P:OD", "W:OD", relationship="STORED_AT", provenance="INVENTORY_EDGE")
    graph.add_edge("B:OD", "P:OD", relationship="PRODUCES", provenance="BRAND_PRODUCT_EDGE")
    graph.add_edge("S:OD", "B:OD", relationship="SUPPLIES", provenance="SUPPLIER_BRAND_EDGE")
    graph.add_edge("W:OD", "MODEL:OD", relationship="CATALOG_ASSOCIATED_WITH")
    graph.add_edge("W:KA", "L:KA", relationship="LOCATED_IN")
    return graph


def test_packaged_dataset_has_all_states_categories_and_provenance() -> None:
    feed = load_india_weather_forecasts(DEFAULT_DATASET, now=NOW_ACTIVE)
    records = feed["forecast_warnings"]
    assert len(records) == 36
    assert feed["summary"]["states_uts_covered"] == 36
    assert feed["summary"]["heavy_rain_warning_count"] == 12
    assert feed["summary"]["severe_weather_warning_count"] == 12
    assert feed["summary"]["risk_scores_are_simulated"] is True
    assert feed["summary"]["observations_provided"] is False
    assert feed["summary"]["operational_disruptions_confirmed"] == 0
    assert sum(row["simulated_risk_score_0_100"] is None for row in records) == 12
    assert all(row["measured_weather_observation"] == "NOT_PROVIDED" for row in records)
    assert all(row["observed_at"] is None and row["source_updated_at"] is None for row in records)
    assert all(row["provenance"] == ["SIMULATED", "IMD_FORECAST_REFERENCE", "DEMO_DATASET"] for row in records)
    assert _record(feed, "Odisha")["warning_categories"] == [
        "EXTREMELY_HEAVY_RAIN", "VERY_HEAVY_RAIN", "HEAVY_RAIN",
    ]
    assert "THUNDERSTORM" in _record(feed, "Assam")["warning_categories"]
    assert _record(feed, "Delhi")["warning_category"] == "FOG"
    assert _record(feed, "Goa")["warning_category"] == "NOT_SPECIFIED"


def test_schema_validation_rejects_missing_column(tmp_path: Path) -> None:
    with DEFAULT_DATASET.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    path = tmp_path / "missing-column.csv"
    columns = [column for column in rows[0] if column != "source_url"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows({key: value for key, value in row.items() if key in columns} for row in rows)
    with pytest.raises(WeatherForecastDataError, match="source_url"):
        load_india_weather_forecasts(path, now=NOW_ACTIVE)


def test_schema_validation_rejects_incomplete_state_coverage(tmp_path: Path) -> None:
    with DEFAULT_DATASET.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    path = tmp_path / "missing-state.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows[:-1])
    with pytest.raises(WeatherForecastDataError, match="exactly 36"):
        load_india_weather_forecasts(path, now=NOW_ACTIVE)


def test_forecast_window_controls_status_independently_of_publication_date() -> None:
    feed = load_india_weather_forecasts(DEFAULT_DATASET, now=NOW_ACTIVE)
    row = _record(feed, "Odisha")
    assert row["published_at"].startswith("2026-11-20T05:30")
    assert row["event_start"].startswith("2026-11-20T08:30")
    assert row["event_status"] == "ACTIVE"

    before = load_india_weather_forecasts(
        DEFAULT_DATASET,
        now=datetime.fromisoformat("2026-11-20T07:00:00+05:30"),
    )
    after = load_india_weather_forecasts(
        DEFAULT_DATASET,
        now=datetime.fromisoformat("2026-11-21T09:00:00+05:30"),
    )
    assert _record(before, "Odisha")["event_status"] == "UPCOMING"
    assert _record(before, "Odisha")["exposure"]["warehouse_count"] is None
    assert _record(before, "Odisha")["exposure"]["status"] == "UNAVAILABLE"
    assert _record(after, "Odisha")["event_status"] == "EXPIRED"
    assert _record(after, "Odisha")["exposure"]["warehouse_count"] == 0


def test_graph_exposure_uses_supported_inventory_paths_only() -> None:
    graph = _graph()
    before_edges = list(graph.edges(data=True))
    feed = load_india_weather_forecasts(DEFAULT_DATASET, graph=graph, now=NOW_ACTIVE)
    assert list(graph.edges(data=True)) == before_edges
    odisha = _record(feed, "Odisha")["exposure"]
    assert odisha["warehouse_count"] == 1
    assert odisha["product_count"] == 1
    assert odisha["supplier_count"] == 1
    assert odisha["catalog_only_relationships_used"] is False
    assert [path["relationship"] for path in odisha["graph_evidence"][0]["relationships"]] == [
        "SUPPLIES", "PRODUCES", "STORED_AT",
    ]
    assert [path["relationship"] for path in odisha["weather_location_paths"][0]["relationships"]] == [
        "FORECAST_STATE_MATCH", "STATE_MATCHES_LOCATION_ATTRIBUTE", "LOCATED_IN",
    ]
    assert odisha["warehouses"][0]["scope"] == "STATE_CANDIDATE"
    assert _record(feed, "Karnataka")["exposure"]["warehouse_count"] == 0


def test_warehouse_state_without_a_state_resolved_location_is_not_exposed() -> None:
    graph = _graph()
    graph.nodes["L:KA"].pop("state")
    exposure = _state_exposure(graph, "Karnataka", "FORECAST:KARNATAKA")
    assert exposure["warehouse_count"] == 0
    assert exposure["weather_location_paths"] == []


def test_current_weather_endpoint_preserves_live_payload_and_adds_forecasts(monkeypatch, tmp_path: Path) -> None:
    current_dir = tmp_path / "current"
    current_dir.mkdir()
    (current_dir / "current_weather.json").write_text(
        json.dumps({"cities": {"Chennai": {"temperature_c": 29}}, "fetched_at": "2026-11-20T08:00:00+05:30"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(api_module, "CURRENT_DIR", current_dir)
    monkeypatch.setattr(api_module, "load_current_state", lambda: {"graph": _graph()})

    response = TestClient(api_module.app).get("/current/weather")
    assert response.status_code == 200
    body = response.json()
    assert body["cities"]["Chennai"]["temperature_c"] == 29
    assert len(body["forecast_warnings"]) == 36
    assert body["weather_intelligence_summary"]["states_uts_covered"] == 36
    assert body["weather_forecast_timezone"] == "Asia/Kolkata"
    assert body["forecast_warnings"][0]["provenance"] == [
        "SIMULATED", "IMD_FORECAST_REFERENCE", "DEMO_DATASET",
    ]
    assert TestClient(api_module.app).get("/demo/weather/india").status_code == 404


def test_required_columns_cover_all_source_fields() -> None:
    assert {
        "state_or_ut", "meteorological_area", "forecast_valid_from_ist",
        "forecast_valid_to_ist", "source_issued_at_ist",
        "simulated_risk_score_0_100", "measured_weather_observation",
    } <= REQUIRED_COLUMNS
