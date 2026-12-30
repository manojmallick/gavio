"""Tests for the isolated Python G5d SDK worker."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from process_runner import ROOT
from python_worker import run_worker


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
