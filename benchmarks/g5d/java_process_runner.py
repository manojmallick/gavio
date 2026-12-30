"""Run paired G5d process smoke pairs for the Java SDK."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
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
    validate_bundle,
)

ROOT = Path(__file__).resolve().parents[2]
WORKER_SOURCE = Path(__file__).with_name("JavaG5dWorker.java")
WORKER_CLASS = "io.gavio.g5d.JavaG5dWorker"
JAVA_MODULES = (
    "gavio-core",
    "gavio-interceptor-audit",
    "gavio-interceptor-governance",
)
SMOKE_VARIANTS = [
    "direct-mock",
    "candidate-metadata-only",
    "candidate-durable-local-audit",
    "candidate-shared-budget",
    "candidate-streaming",
]
MESSAGES = [{"role": "user", "content": "g5d fixed input"}]
MODEL = "gpt-4o-mini"
RESPONSE = "g5d fixed response"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-tree", required=True)
    parser.add_argument("--candidate-tree", default=str(ROOT))
    parser.add_argument("--output", required=True)
    parser.add_argument("--seed", type=int, default=SPEC["defaultRun"]["seed"])
    parser.add_argument("--restarts", type=int, default=2)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--observations", type=int, default=2)
    parser.add_argument("--timeout-seconds", type=int, default=120)
    parser.add_argument(
        "--variant", choices=SMOKE_VARIANTS, action="append", dest="variants"
    )
    args = parser.parse_args(argv)
    args.baseline_tree = Path(args.baseline_tree).expanduser().resolve()
    args.candidate_tree = Path(args.candidate_tree).expanduser().resolve()
    args.output = Path(args.output).expanduser().resolve()
    args.variants = args.variants or list(SMOKE_VARIANTS)
    if len(set(args.variants)) != len(args.variants):
        parser.error("each --variant may be selected only once")
    if args.restarts < 1 or args.warmup < 0 or args.observations < 1:
        parser.error(
            "restarts and observations must be positive, warmup cannot be negative"
        )
    if args.timeout_seconds < 1:
        parser.error("timeout-seconds must be positive")
    return args


def git_output(tree: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(tree), *args], check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def source_tree_info(tree: Path, label: str) -> tuple[Path, str]:
    resolved = tree.expanduser().resolve()
    if not resolved.is_dir():
        raise ValueError(f"{label} source tree is not a directory: {resolved}")
    commit = git_output(resolved, "rev-parse", "HEAD")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError(f"{label} source tree did not resolve to a full commit")
    if git_output(resolved, "status", "--porcelain", "--untracked-files=all"):
        raise ValueError(f"{label} source tree must be clean before G5d smoke runs")
    return resolved, commit


def java_version() -> str:
    result = subprocess.run(
        ["java", "-version"], check=False, capture_output=True, text=True
    )
    if result.returncode != 0:
        raise RuntimeError(f"java -version failed: {result.stderr}")
    text = result.stdout + result.stderr
    match = re.search(
        r'(?:version\s+"|openjdk\s+)(\d+)(?:[.\-" ])', text, re.IGNORECASE
    )
    if match is None:
        raise RuntimeError(f"could not parse Java runtime version from {text!r}")
    return match.group(1)


def maven_postgres_driver() -> Path:
    candidates = [
        Path.home()
        / ".m2/repository/org/postgresql/postgresql/42.7.15/postgresql-42.7.15.jar",
        Path.home()
        / ".m2/repository/org/postgresql/postgresql/42.7.13/postgresql-42.7.13.jar",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ValueError(
        "PostgreSQL JDBC driver is missing from the Maven cache. Build the governance module first."
    )


def compile_worker(tree: Path, output_dir: Path, postgres_driver: Path) -> str:
    java_root = tree / "packages" / "gavio-java"
    module_classes = [
        java_root / module / "target" / "classes" for module in JAVA_MODULES
    ]
    missing = [path for path in module_classes if not path.is_dir()]
    if missing:
        raise ValueError(
            f"{tree} Java modules need to be built before G5d smoke: "
            + ", ".join(str(path) for path in missing)
        )
    output_dir.mkdir(parents=True, exist_ok=True)
    classpath_entries = [*module_classes, postgres_driver]
    classpath = os.pathsep.join(str(path) for path in classpath_entries)
    command = [
        "javac",
        "--release",
        "17",
        "-cp",
        classpath,
        "-d",
        str(output_dir),
        str(WORKER_SOURCE),
    ]
    result = subprocess.run(command, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"could not compile Java G5d worker against {tree}:\n{result.stderr[-5000:]}"
        )
    return os.pathsep.join([str(output_dir), *map(str, classpath_entries)])


def baseline_classpath(tree: Path, worker_classes: Path, postgres_driver: Path) -> str:
    java_root = tree / "packages" / "gavio-java"
    module_classes = [
        java_root / module / "target" / "classes" for module in JAVA_MODULES
    ]
    missing = [path for path in module_classes if not path.is_dir()]
    if missing:
        raise ValueError(
            f"{tree} Java modules need to be built before G5d smoke: "
            + ", ".join(str(path) for path in missing)
        )
    return os.pathsep.join(
        [str(worker_classes), *map(str, module_classes), str(postgres_driver)]
    )


def run_worker(
    classpath: str,
    variant: str,
    args: argparse.Namespace,
    run_dir: Path,
    *,
    scope: str | None = None,
    previous_calls: int = 0,
) -> dict[str, Any]:
    run_dir.mkdir(parents=True, exist_ok=True)
    command = [
        "java",
        "-cp",
        classpath,
        WORKER_CLASS,
        "--variant",
        variant,
        "--warmup",
        str(args.warmup),
        "--observations",
        str(args.observations),
        "--run-dir",
        str(run_dir),
    ]
    if scope is not None:
        command.extend(("--scope", scope, "--previous-calls", str(previous_calls)))
    completed = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        timeout=args.timeout_seconds,
        cwd=ROOT,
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
    call_count = args.warmup + args.observations
    checks = payload.get("checks")
    if (
        not isinstance(checks, dict)
        or checks.get("pass") is not True
        or checks.get("callCount") != call_count
        or checks.get("providerDispatches") != call_count
    ):
        raise RuntimeError(f"{variant} worker failed its call-count self-check")
    samples = payload.get("samples", {})
    if len(samples.get("latencyUs", [])) != args.observations:
        raise RuntimeError(f"{variant} worker returned incomplete latency samples")
    if variant == "candidate-shared-budget":
        for metric in ("lockWaitUs", "reserveUs", "settleUs"):
            if len(samples.get(metric, [])) != args.observations:
                raise RuntimeError(
                    f"{variant} worker returned incomplete {metric} samples"
                )
        if (
            checks.get("reservations") != call_count
            or checks.get("settlements") != call_count
        ):
            raise RuntimeError(
                f"{variant} worker failed its reservation lifecycle check"
            )
    return payload


def attach_run_metadata(
    payload: dict[str, Any],
    *,
    pair_id: str,
    variant: str,
    restart: int,
    run_sequence: int,
    source_commit: str,
    pair_order: str,
    fixture_digest: str,
) -> dict[str, Any]:
    return {
        **payload,
        "sdk": "java",
        "variant": variant,
        "pairId": pair_id,
        "restart": restart,
        "runSequence": run_sequence,
        "sourceCommit": source_commit,
        "pairOrder": pair_order,
        "fixtureDigest": fixture_digest,
    }


def run_smoke(args: argparse.Namespace) -> dict[str, Any]:
    baseline_tree, baseline_commit = source_tree_info(args.baseline_tree, "baseline")
    candidate_tree, candidate_commit = source_tree_info(
        args.candidate_tree, "candidate"
    )
    baseline_tag = git_output(
        candidate_tree, "rev-parse", f"{SPEC['baselineTag']}^{{commit}}"
    )
    if baseline_commit != baseline_tag:
        raise ValueError(
            f"baseline tree is {baseline_commit}, expected {SPEC['baselineTag']} at {baseline_tag}"
        )
    if baseline_commit == candidate_commit:
        raise ValueError("baseline and candidate trees must use different commits")

    scope = f"g5d:java:{uuid4().hex}"
    fixture_digest = canonical_json_digest(
        {
            "model": MODEL,
            "messages": MESSAGES,
            "response": RESPONSE,
            "mockDelayMs": 0,
            "variants": args.variants,
            "sharedBudget": SPEC["sharedBudgetFixture"],
        }
    )
    process_runs: list[dict[str, Any]] = []
    aa_controls: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="g5d-java-worker-") as temp_dir:
        temp = Path(temp_dir)
        driver = maven_postgres_driver()
        worker_classes = temp / "worker-classes"
        candidate_cp = compile_worker(candidate_tree, worker_classes, driver)
        baseline_cp = baseline_classpath(baseline_tree, worker_classes, driver)

        for restart in range(1, args.restarts + 1):
            for pair_id in args.variants:
                pair_order = expected_pair_order(
                    args.seed, "java", pair_id, restart, args.restarts
                )
                run_root = temp / f"pair-{restart}-{pair_id}"
                previous_calls = (restart - 1) * (args.warmup + args.observations)
                if pair_order == "baseline-first":
                    baseline_result = run_worker(
                        baseline_cp,
                        "existing-stable-build",
                        args,
                        run_root / "baseline",
                    )
                    candidate_result = run_worker(
                        candidate_cp,
                        pair_id,
                        args,
                        run_root / "candidate",
                        scope=scope if pair_id == "candidate-shared-budget" else None,
                        previous_calls=previous_calls
                        if pair_id == "candidate-shared-budget"
                        else 0,
                    )
                else:
                    candidate_result = run_worker(
                        candidate_cp,
                        pair_id,
                        args,
                        run_root / "candidate",
                        scope=scope if pair_id == "candidate-shared-budget" else None,
                        previous_calls=previous_calls
                        if pair_id == "candidate-shared-budget"
                        else 0,
                    )
                    baseline_result = run_worker(
                        baseline_cp,
                        "existing-stable-build",
                        args,
                        run_root / "baseline",
                    )
                process_runs.extend(
                    [
                        attach_run_metadata(
                            baseline_result,
                            pair_id=pair_id,
                            variant="existing-stable-build",
                            restart=restart,
                            run_sequence=1 if pair_order == "baseline-first" else 2,
                            source_commit=baseline_commit,
                            pair_order=pair_order,
                            fixture_digest=fixture_digest,
                        ),
                        attach_run_metadata(
                            candidate_result,
                            pair_id=pair_id,
                            variant=pair_id,
                            restart=restart,
                            run_sequence=2 if pair_order == "baseline-first" else 1,
                            source_commit=candidate_commit,
                            pair_order=pair_order,
                            fixture_digest=fixture_digest,
                        ),
                    ]
                )

            aa_order = expected_aa_order(args.seed, "java", restart, args.restarts)
            aa_root = temp / f"aa-{restart}"
            if aa_order == "left-first":
                left = run_worker(
                    baseline_cp, "existing-stable-build", args, aa_root / "left"
                )
                right = run_worker(
                    baseline_cp, "existing-stable-build", args, aa_root / "right"
                )
            else:
                right = run_worker(
                    baseline_cp, "existing-stable-build", args, aa_root / "right"
                )
                left = run_worker(
                    baseline_cp, "existing-stable-build", args, aa_root / "left"
                )
            aa_controls.append(
                {
                    "sdk": "java",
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
                "cpuModel": platform.processor() or platform.machine() or "unknown",
                "cpuCount": os.cpu_count() or 1,
            },
            "runtimeMatrix": {"java": java_version()},
            "selectedSdks": ["java"],
            "selectedVariants": args.variants,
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
    args = parse_args(argv)
    try:
        bundle = run_smoke(args)
        report = validate_bundle(bundle)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(bundle, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"G5d Java smoke failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
