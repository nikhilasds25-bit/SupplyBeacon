from __future__ import annotations

import asyncio
import sys
import threading

import pytest

from src.api import app as app_module
from src.regional_intelligence.imd_ingestion import (
    main as ingestion_cli,
    run_imd_ingestion_loop,
)


def test_render_api_lifespan_starts_one_worker_and_joins_on_shutdown(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("SUPPLYBEACON_IMD_POLL_INTERVAL_SECONDS", "60")
    monkeypatch.setattr(app_module, "bootstrap_current_data", lambda: None)
    monkeypatch.setattr(app_module, "master_generated_dir", lambda: tmp_path)
    monkeypatch.setattr(
        app_module,
        "connect_master_database",
        lambda: type("Connection", (), {"close": lambda self: None})(),
    )
    started = threading.Event()
    stopped = threading.Event()
    invocations = []

    def worker_loop(*, interval_seconds, stop_event):
        invocations.append(interval_seconds)
        started.set()
        if stop_event.wait(5):
            stopped.set()

    monkeypatch.setattr(app_module, "run_imd_ingestion_loop", worker_loop)

    async def exercise_lifespan() -> None:
        async with app_module.app.router.lifespan_context(app_module.app):
            assert started.wait(5)
            assert invocations == [60]
        assert stopped.is_set()

    asyncio.run(exercise_lifespan())


def test_ingestion_cli_requires_explicit_one_off_operation(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["imd_ingestion"])

    with pytest.raises(SystemExit) as error:
        ingestion_cli()

    assert error.value.code == 2


def test_worker_rechecks_an_existing_lease_before_the_next_poll_interval(monkeypatch):
    class StopAfterWait:
        delays = []

        def is_set(self):
            return bool(self.delays)

        def wait(self, delay):
            self.delays.append(delay)

    stopping = StopAfterWait()
    monkeypatch.setattr(
        "src.regional_intelligence.imd_ingestion.run_imd_ingestion_once",
        lambda: {"status": "SKIPPED", "reason": "already_running"},
    )

    run_imd_ingestion_loop(interval_seconds=900, stop_event=stopping)

    assert stopping.delays == [30]

