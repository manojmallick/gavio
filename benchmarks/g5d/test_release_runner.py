"""Tests for the full G5d release runner orchestration."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from release_runner import (
    CANDIDATE_VARIANTS,
    ROOT,
    adapter_command,
    combine_release_bundles,
    parse_args,
)
from test_validate import smoke_bundle
from validate import SPEC, raw_samples_digest


def adapter_bundles() -> dict[str, dict]:
    complete = smoke_bundle()
    result = {}
    for sdk in SPEC["sdks"]:
        bundle = copy.deepcopy(complete)
        bundle["manifest"]["selectedSdks"] = [sdk]
        bundle["manifest"]["selectedVariants"] = CANDIDATE_VARIANTS
        bundle["manifest"]["runtimeMatrix"] = {
            sdk: complete["manifest"]["runtimeMatrix"][sdk]
        }
        bundle["processRuns"] = [
            run for run in complete["processRuns"] if run["sdk"] == sdk
        ]
        bundle["aaControls"] = [
            control for control in complete["aaControls"] if control["sdk"] == sdk
        ]
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)
        result[sdk] = bundle
    return result


def test_release_runner_requires_named_pinned_inputs() -> None:
    args = parse_args(
        [
            "--baseline-tree",
            "/tmp/g5d-baseline",
            "--candidate-tree",
            str(ROOT),
            "--candidate-name",
            "v4.2.0-g5d-rc.1",
            "--scaling-preflight",
            "/tmp/g5d-preflight.json",
            "--output",
            "/tmp/g5d-release.json",
        ]
    )

    assert args.baseline_tree == Path("/tmp/g5d-baseline").resolve()
    assert args.candidate_name == "v4.2.0-g5d-rc.1"
    assert args.worker_timeout_seconds == 120


def test_release_runner_rejects_output_inside_candidate_tree() -> None:
    with pytest.raises(SystemExit):
        parse_args(
            [
                "--baseline-tree",
                "/tmp/g5d-baseline",
                "--candidate-tree",
                str(ROOT),
                "--candidate-name",
                "v4.2.0-g5d-rc.1",
                "--scaling-preflight",
                "/tmp/g5d-preflight.json",
                "--output",
                str(ROOT / "g5d-release.json"),
            ]
        )


@pytest.mark.parametrize("sdk", SPEC["sdks"])
def test_release_adapter_command_uses_full_protocol_matrix(sdk: str) -> None:
    command = adapter_command(
        sdk,
        Path("/tmp/g5d-baseline"),
        ROOT,
        Path("/tmp/sdk.json"),
        seed=SPEC["defaultRun"]["seed"],
        restarts=SPEC["defaultRun"]["restarts"],
        warmup=SPEC["defaultRun"]["warmup"],
        observations=SPEC["defaultRun"]["observations"],
        worker_timeout_seconds=120,
    )

    assert command.count("--variant") == len(CANDIDATE_VARIANTS)
    for value in (
        str(SPEC["defaultRun"]["seed"]),
        str(SPEC["defaultRun"]["restarts"]),
        str(SPEC["defaultRun"]["warmup"]),
        str(SPEC["defaultRun"]["observations"]),
    ):
        assert value in command


def test_release_bundles_merge_without_changing_raw_observations() -> None:
    sdk_bundles = adapter_bundles()
    scaling = {
        "mode": "release",
        "scalingPreflight": {"preflightDigest": "sha256:" + "c" * 64},
        "scalingRuns": [{"sdk": "python", "journalEntries": 0, "workers": 1}],
    }

    bundle = combine_release_bundles(
        "v4.2.0-g5d-rc.1",
        "2" * 40,
        "1" * 40,
        sdk_bundles,
        scaling,
    )

    assert bundle["manifest"]["mode"] == "release"
    assert bundle["manifest"]["candidateName"] == "v4.2.0-g5d-rc.1"
    assert bundle["manifest"]["selectedSdks"] == SPEC["sdks"]
    assert bundle["manifest"]["selectedVariants"] == CANDIDATE_VARIANTS
    assert bundle["manifest"]["runtimeMatrix"] == {
        sdk: sdk_bundles[sdk]["manifest"]["runtimeMatrix"][sdk] for sdk in SPEC["sdks"]
    }
    assert len(bundle["processRuns"]) == sum(
        len(value["processRuns"]) for value in sdk_bundles.values()
    )
    assert len(bundle["aaControls"]) == len(SPEC["sdks"])
    assert bundle["manifest"]["rawSamplesDigest"] == raw_samples_digest(bundle)
