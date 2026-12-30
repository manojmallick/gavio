"""Tests for the isolated Python G5d SDK worker."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
from typing import Any

import pytest
from process_runner import ROOT
from python_worker import _TimedCursor, run_worker


class _FakeCursor:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def __enter__(self) -> Any:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def execute(self, query: str, *_args: object, **_kwargs: object) -> str:
        self.queries.append(query)
        return query


def test_timed_cursor_records_row_lock_sql_only() -> None:
    underlying = _FakeCursor()
    lock_wait_us: list[float] = []
    cursor = _TimedCursor(underlying, lock_wait_us)

    cursor.execute("SELECT 1")
    cursor.execute(
        "SELECT settled_units FROM totals WHERE scope = %s FOR UPDATE", ("x",)
    )

    assert underlying.queries == [
        "SELECT 1",
        "SELECT settled_units FROM totals WHERE scope = %s FOR UPDATE",
    ]
    assert len(lock_wait_us) == 1
    assert lock_wait_us[0] >= 0


def test_shared_budget_worker_requires_an_isolated_postgres_schema(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("GAVIO_TEST_DATABASE_URL", raising=False)
    monkeypatch.delenv("GAVIO_TEST_POSTGRES_SCHEMA", raising=False)

    with pytest.raises(ValueError, match="GAVIO_TEST_DATABASE_URL"):
        asyncio.run(
            run_worker(
                argparse.Namespace(
                    source_tree=str(ROOT),
                    variant="candidate-shared-budget",
                    warmup=0,
                    observations=1,
                    run_dir=str(tmp_path),
                    scope="g5d:test",
                    previous_calls=0,
                )
            )
        )


def test_python_worker_records_provider_and_caller_stream_timings(
    tmp_path: Path,
) -> None:
    result = asyncio.run(
        run_worker(
            argparse.Namespace(
                source_tree=str(ROOT),
                variant="candidate-streaming",
                warmup=1,
                observations=2,
                run_dir=str(tmp_path),
            )
        )
    )

    assert result["checks"]["pass"] is True
    assert result["checks"]["callCount"] == 3
    assert len(result["samples"]["latencyUs"]) == 2
    assert len(result["samples"]["providerFirstChunkUs"]) == 2
    assert len(result["samples"]["firstCallerEventUs"]) == 2
    assert len(result["samples"]["streamCompletionUs"]) == 2
