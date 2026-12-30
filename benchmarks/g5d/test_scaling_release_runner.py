"""Tests for the cross-SDK G5d scaling orchestrator."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from scaling_release_runner import make_preflight, scaling_cases
from validate import SPEC, canonical_json_digest


def preflight_cases() -> list[dict[str, object]]:
    return [
        {
            "sdk": sdk,
            "journalEntries": entries,
            "workers": workers,
            "preflightWallSeconds": 1.0,
            "recoveryUs": 10.0,
            "preflightSampleCount": workers,
        }
        for sdk, entries, workers in scaling_cases()
    ]


def test_scaling_matrix_covers_three_sdks_and_all_journal_worker_sizes() -> None:
    assert len(scaling_cases()) == 36
    assert {sdk for sdk, _, _ in scaling_cases()} == {
        "python",
        "javascript",
        "java",
    }


def test_preflight_pins_host_runtime_source_and_declared_budget() -> None:
    preflight = make_preflight(
        "a" * 40,
        {sdk: SPEC["reviewedRuntimes"][sdk][0] for sdk in SPEC["scalingStudy"]["sdks"]},
        preflight_cases(),
        target_seconds=360,
        max_iterations_per_worker=2,
        runner={"os": "test", "arch": "test", "cpuModel": "test", "cpuCount": 1},
    )

    assert preflight["schemaVersion"] == 2
    assert preflight["recommendedIterationsPerWorker"] == 2
    assert preflight["sampleBudgetFitsTarget"] is True
    assert preflight["preflightDigest"] == canonical_json_digest(
        {key: value for key, value in preflight.items() if key != "preflightDigest"}
    )


def test_preflight_rejects_an_incomplete_sdk_matrix() -> None:
    with pytest.raises(ValueError, match="full three-SDK scaling matrix"):
        make_preflight(
            "a" * 40,
            {
                sdk: SPEC["reviewedRuntimes"][sdk][0]
                for sdk in SPEC["scalingStudy"]["sdks"]
            },
            preflight_cases()[:-1],
            target_seconds=360,
            max_iterations_per_worker=1,
            runner={"os": "test", "arch": "test", "cpuModel": "test", "cpuCount": 1},
        )


def test_preflight_rejects_a_budget_above_the_protocol_cap() -> None:
    with pytest.raises(ValueError, match="protocol cap"):
        make_preflight(
            "a" * 40,
            {
                sdk: SPEC["reviewedRuntimes"][sdk][0]
                for sdk in SPEC["scalingStudy"]["sdks"]
            },
            preflight_cases(),
            target_seconds=360,
            max_iterations_per_worker=SPEC["scalingStudy"]["sampleBudget"][
                "maximumIterationsPerWorker"
            ]
            + 1,
            runner={"os": "test", "arch": "test", "cpuModel": "test", "cpuCount": 1},
        )
