from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from java_process_runner import attach_run_metadata, parse_args


def test_java_runner_defaults_to_all_candidate_variants() -> None:
    args = parse_args(
        [
            "--baseline-tree",
            "/tmp/baseline",
            "--output",
            "/tmp/evidence.json",
        ]
    )

    assert args.variants == [
        "direct-mock",
        "candidate-metadata-only",
        "candidate-durable-local-audit",
        "candidate-shared-budget",
        "candidate-streaming",
    ]
    assert (args.restarts, args.warmup, args.observations) == (2, 1, 2)


def test_java_runner_rejects_repeated_variants() -> None:
    with pytest.raises(SystemExit):
        parse_args(
            [
                "--baseline-tree",
                "/tmp/baseline",
                "--output",
                "/tmp/evidence.json",
                "--variant",
                "direct-mock",
                "--variant",
                "direct-mock",
            ]
        )


def test_java_worker_run_metadata_matches_validator_protocol() -> None:
    payload = {"samples": {"latencyUs": [1.0]}, "checks": {"pass": True}}
    result = attach_run_metadata(
        payload,
        pair_id="candidate-metadata-only",
        variant="candidate-metadata-only",
        restart=1,
        run_sequence=2,
        source_commit="a" * 40,
        pair_order="candidate-first",
        fixture_digest="sha256:" + "b" * 64,
    )

    assert result["sdk"] == "java"
    assert result["pairId"] == "candidate-metadata-only"
    assert result["runSequence"] == 2
    assert result["sourceCommit"] == "a" * 40
