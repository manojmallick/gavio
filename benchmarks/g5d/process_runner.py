"""Run the supported Python G5d smoke pairs in fresh SDK processes."""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from uuid import uuid4

from validate import (
    SPEC,
    canonical_json_digest,
    expected_aa_order,
    expected_pair_order,
    raw_samples_digest,
)

ROOT = Path(__file__).resolve().parents[2]
WORKER = Path(__file__).with_name("python_worker.py")
SMOKE_VARIANTS = [
    "direct-mock",
    "candidate-metadata-only",
    "candidate-durable-local-audit",
    "candidate-shared-budget",
    "candidate-streaming",
]
MESSAGES = [{"role": "user", "content": "g5d fixed input"}]
MODEL = "g5d-fixed-mock"
RESPONSE = "g5d fixed response"


def git_output(tree: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(tree), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def source_tree_info(tree: Path, label: str) -> tuple[Path, str]:
    resolved = tree.expanduser().resolve()
    if not resolved.is_dir():
        raise ValueError(f"{label} source tree is not a directory: {resolved}")
    commit = git_output(resolved, "rev-parse", "HEAD")
    if len(commit) != 40:
        raise ValueError(f"{label} source tree did not resolve to a full commit")
    dirty = git_output(resolved, "status", "--porcelain", "--untracked-files=all")
    if dirty:
        raise ValueError(f"{label} source tree must be clean before G5d smoke runs")
    return resolved, commit


def run_worker(
    source_tree: Path,
    variant: str,
    warmup: int,
    observations: int,
    timeout_seconds: int,
    *,
    scope: str | None = None,
    previous_calls: int = 0,
) -> dict[str, Any]:
    package_dir = source_tree / "packages" / "gavio-py"
    if not package_dir.is_dir():
        raise ValueError(f"Python SDK source is missing under {source_tree}")
    with tempfile.TemporaryDirectory(prefix="g5d-python-process-") as run_dir:
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(package_dir)
        command = [
            sys.executable,
            "-B",
            str(WORKER),
            "--source-tree",
            str(source_tree),
            "--variant",
            variant,
            "--warmup",
            str(warmup),
            "--observations",
            str(observations),
            "--run-dir",
            run_dir,
        ]
        if scope is not None:
            command.extend(("--scope", scope))
            command.extend(("--previous-calls", str(previous_calls)))
        completed = subprocess.run(
            command,
            check=False,
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    if completed.returncode != 0:
        raise RuntimeError(
            f"{variant} worker failed with status {completed.returncode}: "
            f"{completed.stderr[-3000:]}"
        )
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError(
            f"{variant} worker returned invalid JSON: {error}"
        ) from error
    checks = payload.get("checks")
    if (
        not isinstance(checks, dict)
        or checks.get("pass") is not True
        or checks.get("callCount") != warmup + observations
        or checks.get("providerDispatches") != warmup + observations
    ):
        raise RuntimeError(f"{variant} worker failed its call-count self-check")
    if len(payload.get("samples", {}).get("latencyUs", [])) != observations:
        raise RuntimeError(f"{variant} worker returned an incomplete sample array")
    if variant == "candidate-shared-budget":
        samples = payload.get("samples", {})
        for metric in ("lockWaitUs", "reserveUs", "settleUs"):
            if len(samples.get(metric, [])) != observations:
                raise RuntimeError(
                    f"{variant} worker returned incomplete {metric} samples"
                )
        checks = payload.get("checks", {})
        if (
            checks.get("reservations") != warmup + observations
            or checks.get("settlements") != warmup + observations
        ):
            raise RuntimeError(
                f"{variant} worker failed its reservation lifecycle check"
            )
    return payload


def attach_run_metadata(
    payload: dict[str, Any],
    *,
    sdk: str,
    variant: str,
    pair_id: str,
    restart: int,
    run_sequence: int,
    source_commit: str,
    pair_order: str,
    fixture_digest: str,
) -> dict[str, Any]:
    return {
        **payload,
        "sdk": sdk,
        "variant": variant,
        "pairId": pair_id,
        "restart": restart,
        "runSequence": run_sequence,
        "sourceCommit": source_commit,
        "pairOrder": pair_order,
        "fixtureDigest": fixture_digest,
    }


def run_smoke(args: argparse.Namespace) -> dict[str, Any]:
    baseline_tree, baseline_commit = source_tree_info(
        Path(args.baseline_tree), "baseline"
    )
    candidate_tree, candidate_commit = source_tree_info(
        Path(args.candidate_tree or ROOT), "candidate"
    )
    baseline_tag_commit = git_output(
        candidate_tree, "rev-parse", f"{SPEC['baselineTag']}^{{commit}}"
    )
    if baseline_commit != baseline_tag_commit:
        raise ValueError(
            f"baseline tree is {baseline_commit}, expected {SPEC['baselineTag']} at {baseline_tag_commit}"
        )
    if baseline_commit == candidate_commit:
        raise ValueError("baseline and candidate trees must use different commits")

    selected_variants = args.variants or SMOKE_VARIANTS
    fixture_digest = canonical_json_digest(
        {
            "model": MODEL,
            "messages": MESSAGES,
            "response": RESPONSE,
            "mockDelayMs": 0,
            "variants": selected_variants,
            "sharedBudget": SPEC["sharedBudgetFixture"],
        }
    )
    shared_budget_scope = f"g5d:{uuid4().hex}"
    process_runs: list[dict[str, Any]] = []
    aa_controls: list[dict[str, Any]] = []

    for restart in range(1, args.restarts + 1):
        for pair_id in selected_variants:
            pair_order = expected_pair_order(
                args.seed, "python", pair_id, restart, args.restarts
            )

            def baseline_worker() -> dict[str, Any]:
                return run_worker(
                    baseline_tree,
                    "existing-stable-build",
                    args.warmup,
                    args.observations,
                    args.timeout_seconds,
                )

            def candidate_worker(
                variant_id: str, previous_calls: int
            ) -> dict[str, Any]:
                return run_worker(
                    candidate_tree,
                    variant_id,
                    args.warmup,
                    args.observations,
                    args.timeout_seconds,
                    scope=(
                        shared_budget_scope
                        if variant_id == "candidate-shared-budget"
                        else None
                    ),
                    previous_calls=(
                        previous_calls if variant_id == "candidate-shared-budget" else 0
                    ),
                )

            if pair_order == "baseline-first":
                baseline_result = baseline_worker()
                candidate_result = candidate_worker(
                    pair_id, (restart - 1) * (args.warmup + args.observations)
                )
            else:
                candidate_result = candidate_worker(
                    pair_id, (restart - 1) * (args.warmup + args.observations)
                )
                baseline_result = baseline_worker()
            process_runs.extend(
                [
                    attach_run_metadata(
                        baseline_result,
                        sdk="python",
                        variant="existing-stable-build",
                        pair_id=pair_id,
                        restart=restart,
                        run_sequence=1 if pair_order == "baseline-first" else 2,
                        source_commit=baseline_commit,
                        pair_order=pair_order,
                        fixture_digest=fixture_digest,
                    ),
                    attach_run_metadata(
                        candidate_result,
                        sdk="python",
                        variant=pair_id,
                        pair_id=pair_id,
                        restart=restart,
                        run_sequence=2 if pair_order == "baseline-first" else 1,
                        source_commit=candidate_commit,
                        pair_order=pair_order,
                        fixture_digest=fixture_digest,
                    ),
                ]
            )

        aa_order = expected_aa_order(args.seed, "python", restart, args.restarts)
        if aa_order == "left-first":
            left = run_worker(
                baseline_tree,
                "existing-stable-build",
                args.warmup,
                args.observations,
                args.timeout_seconds,
            )
            right = run_worker(
                baseline_tree,
                "existing-stable-build",
                args.warmup,
                args.observations,
                args.timeout_seconds,
            )
        else:
            right = run_worker(
                baseline_tree,
                "existing-stable-build",
                args.warmup,
                args.observations,
                args.timeout_seconds,
            )
            left = run_worker(
                baseline_tree,
                "existing-stable-build",
                args.warmup,
                args.observations,
                args.timeout_seconds,
            )
        aa_controls.append(
            {
                "sdk": "python",
                "restart": restart,
                "binaryCommit": baseline_commit,
                "pairOrder": aa_order,
                "leftUs": left["samples"]["latencyUs"],
                "rightUs": right["samples"]["latencyUs"],
            }
        )

    bundle: dict[str, Any] = {
        "schemaVersion": SPEC["schemaVersion"],
        "benchmark": SPEC["benchmark"],
        "manifest": {
            "mode": "smoke",
            "baselineTag": SPEC["baselineTag"],
            "baselineCommit": baseline_commit,
            "candidateCommit": candidate_commit,
            "workingTreeDirty": False,
            "fixtureDigest": fixture_digest,
            "rawSamplesDigest": "",
            "randomizedPairOrder": True,
            "runner": {
                "os": platform.system(),
                "arch": platform.machine(),
                "cpuModel": platform.processor() or "unknown",
                "cpuCount": os.cpu_count() or 1,
            },
            "runtimeMatrix": {"python": platform.python_version()},
            "selectedSdks": ["python"],
            "selectedVariants": selected_variants,
            "seed": args.seed,
            "restarts": args.restarts,
            "warmup": args.warmup,
            "observations": args.observations,
        },
        "processRuns": process_runs,
        "aaControls": aa_controls,
        "scalingRuns": [],
    }
    bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)
    return bundle


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-tree", required=True)
    parser.add_argument("--candidate-tree")
    parser.add_argument("--output", required=True)
    parser.add_argument("--seed", type=int, default=SPEC["defaultRun"]["seed"])
    parser.add_argument("--restarts", type=int, default=2)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--observations", type=int, default=2)
    parser.add_argument("--timeout-seconds", type=int, default=120)
    parser.add_argument(
        "--variant",
        choices=SMOKE_VARIANTS,
        action="append",
        dest="variants",
        help="select one or more candidate variants; defaults to all Python variants",
    )
    args = parser.parse_args(argv)
    if args.variants is not None and len(set(args.variants)) != len(args.variants):
        parser.error("each --variant may be selected only once")
    if args.restarts < 1 or args.warmup < 0 or args.observations < 1:
        parser.error(
            "restarts and observations must be positive, warmup cannot be negative"
        )
    if args.timeout_seconds < 1:
        parser.error("timeout-seconds must be positive")
    try:
        bundle = run_smoke(args)
        from validate import validate_bundle

        report = validate_bundle(bundle)
        output = Path(args.output).expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(bundle, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"G5d Python smoke failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
