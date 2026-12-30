"""Preflight and run the complete three-SDK G5d file-journal study."""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from release_runner import ROOT, git_output, reviewed_runtime_matrix, source_tree_info
from validate import SPEC, canonical_json_digest

JAVA_WORKER_SOURCE = ROOT / "benchmarks/g5d/JavaG5dScalingWorker.java"
JAVA_MODULES = ("gavio-core", "gavio-interceptor-governance")
SCALING_SPEC = SPEC["scalingStudy"]


def runner_info() -> dict[str, Any]:
    return {
        "os": platform.system(),
        "arch": platform.machine(),
        "cpuModel": platform.processor() or platform.machine() or "unknown",
        "cpuCount": os.cpu_count() or 1,
    }


def observed_runtime_matrix() -> dict[str, str]:
    node_result = subprocess.run(
        ["node", "--version"], capture_output=True, check=True, text=True
    )
    java_result = subprocess.run(
        ["java", "-version"], capture_output=True, check=True, text=True
    )
    java_text = java_result.stdout + java_result.stderr
    match = re.search(
        r'(?:version\s+"|openjdk\s+)(\d+)(?:[.\-" ])', java_text, re.IGNORECASE
    )
    if match is None:
        raise ValueError(f"could not parse Java runtime version from {java_text!r}")
    return {
        "python": platform.python_version(),
        "javascript": node_result.stdout.strip().removeprefix("v"),
        "java": match.group(1),
    }


def scaling_cases() -> list[tuple[str, int, int]]:
    return [
        (sdk, entries, workers)
        for sdk in SCALING_SPEC["sdks"]
        for entries in SCALING_SPEC["journalEntries"]
        for workers in SCALING_SPEC["workers"]
    ]


def java_classpath(candidate_tree: Path, output_dir: Path) -> str:
    java_root = candidate_tree / "packages/gavio-java"
    module_classes = [java_root / module / "target/classes" for module in JAVA_MODULES]
    missing = [path for path in module_classes if not path.is_dir()]
    if missing:
        raise ValueError(
            "candidate Java modules must be built before G5d scaling: "
            + ", ".join(str(path) for path in missing)
        )
    output_dir.mkdir(parents=True, exist_ok=True)
    classpath = os.pathsep.join(map(str, module_classes))
    command = [
        "javac",
        "--release",
        "17",
        "-cp",
        classpath,
        "-d",
        str(output_dir),
        str(JAVA_WORKER_SOURCE),
    ]
    result = subprocess.run(
        command, cwd=ROOT, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"could not compile Java G5d scaling worker:\n{result.stderr[-5000:]}"
        )
    return os.pathsep.join([str(output_dir), *map(str, module_classes)])


def run_sdk_case(
    sdk: str,
    entries: int,
    workers: int,
    iterations: int,
    run_dir: Path,
    candidate_tree: Path,
    java_cp: str,
    case_timeout_seconds: int,
) -> dict[str, Any]:
    run_dir.mkdir(parents=True, exist_ok=True)
    if sdk == "python":
        command = [
            sys.executable,
            str(candidate_tree / "benchmarks/g5d/scaling.py"),
            "case",
            "--entries",
            str(entries),
            "--workers",
            str(workers),
            "--iterations",
            str(iterations),
            "--run-dir",
            str(run_dir),
        ]
        completed = subprocess.run(
            command,
            cwd=candidate_tree,
            capture_output=True,
            text=True,
            timeout=case_timeout_seconds,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                f"Python scaling condition failed ({entries} entries, {workers} workers):\n"
                f"{(completed.stdout + completed.stderr)[-5000:]}"
            )
        result = json.loads(completed.stdout)
    elif sdk == "javascript":
        command = [
            "node",
            str(ROOT / "benchmarks/g5d/javascript_scaling_worker.mjs"),
            "--entries",
            str(entries),
            "--workers",
            str(workers),
            "--iterations",
            str(iterations),
            "--run-dir",
            str(run_dir),
        ]
        completed = subprocess.run(
            command,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=case_timeout_seconds,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                f"JavaScript scaling condition failed ({entries} entries, {workers} workers):\n"
                f"{(completed.stdout + completed.stderr)[-5000:]}"
            )
        result = json.loads(completed.stdout)
    elif sdk == "java":
        command = [
            "java",
            "-cp",
            java_cp,
            "io.gavio.interceptors.governance.JavaG5dScalingWorker",
            "--entries",
            str(entries),
            "--workers",
            str(workers),
            "--iterations",
            str(iterations),
            "--run-dir",
            str(run_dir),
        ]
        completed = subprocess.run(
            command,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=case_timeout_seconds,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                f"Java scaling condition failed ({entries} entries, {workers} workers):\n"
                f"{(completed.stdout + completed.stderr)[-5000:]}"
            )
        result = json.loads(completed.stdout)
    else:
        raise ValueError(f"unsupported scaling SDK {sdk!r}")
    if (
        result.get("sdk") != sdk
        or result.get("journalEntries") != entries
        or result.get("workers") != workers
        or result.get("iterationsPerWorker") != iterations
        or result.get("sampleCount") != workers * iterations
        or result.get("checks", {}).get("pass") is not True
    ):
        raise RuntimeError(
            f"{sdk} scaling adapter returned an invalid condition result"
        )
    return result


def make_preflight(
    candidate_commit: str,
    runtime_matrix: dict[str, str],
    cases: list[dict[str, Any]],
    *,
    target_seconds: int,
    max_iterations_per_worker: int,
    runner: dict[str, Any],
) -> dict[str, Any]:
    if target_seconds < 1 or max_iterations_per_worker < 1:
        raise ValueError("target seconds and maximum iterations must be positive")
    if (
        max_iterations_per_worker
        > SCALING_SPEC["sampleBudget"]["maximumIterationsPerWorker"]
    ):
        raise ValueError("maximum iterations per worker exceeds the G5d protocol cap")
    expected = set(scaling_cases())
    seen = {
        (case.get("sdk"), case.get("journalEntries"), case.get("workers"))
        for case in cases
    }
    if seen != expected or len(cases) != len(expected):
        raise ValueError("preflight cases must cover the full three-SDK scaling matrix")
    seconds_per_full_iteration = sum(
        float(case["preflightWallSeconds"]) for case in cases
    )
    recommended = min(
        max_iterations_per_worker,
        int(target_seconds / seconds_per_full_iteration)
        if seconds_per_full_iteration > 0
        else max_iterations_per_worker,
    )
    estimated_total_seconds = seconds_per_full_iteration * recommended
    preflight = {
        "schemaVersion": 2,
        "benchmark": "g5d-journal-scaling-preflight",
        "sourceCommit": candidate_commit,
        "workingTreeDirty": False,
        "runner": runner,
        "runtimeMatrix": runtime_matrix,
        "targetSeconds": target_seconds,
        "maxIterationsPerWorker": max_iterations_per_worker,
        "cases": cases,
        "estimatedSecondsPerIterationPerWorker": seconds_per_full_iteration,
        "recommendedIterationsPerWorker": recommended,
        "estimatedTotalSeconds": estimated_total_seconds,
        "sampleBudgetFitsTarget": recommended >= 1
        and estimated_total_seconds <= target_seconds,
    }
    preflight["preflightDigest"] = canonical_json_digest(preflight)
    return preflight


def run_preflight(
    candidate_tree: Path,
    candidate_commit: str,
    runtime_matrix: dict[str, str],
    *,
    target_seconds: int,
    max_iterations_per_worker: int,
    case_timeout_seconds: int,
) -> dict[str, Any]:
    current_runner, runner_commit = source_tree_info(ROOT, "runner/candidate")
    if current_runner != candidate_tree or runner_commit != candidate_commit:
        raise ValueError("run preflight from the same clean, frozen candidate worktree")
    runner = runner_info()
    cases = []
    with tempfile.TemporaryDirectory(prefix="g5d-scaling-preflight-") as temporary:
        temp = Path(temporary)
        with tempfile.TemporaryDirectory(
            prefix="g5d-java-scale-compile-"
        ) as compile_dir:
            cp = java_classpath(candidate_tree, Path(compile_dir))
            for index, (sdk, entries, workers) in enumerate(scaling_cases(), start=1):
                case_started = time.monotonic()
                result = run_sdk_case(
                    sdk,
                    entries,
                    workers,
                    1,
                    temp / f"{sdk}-{entries}-{workers}",
                    candidate_tree,
                    cp,
                    case_timeout_seconds,
                )
                cases.append(
                    {
                        "sdk": sdk,
                        "journalEntries": entries,
                        "workers": workers,
                        "preflightWallSeconds": time.monotonic() - case_started,
                        "recoveryUs": result["recoveryUs"],
                        "preflightSampleCount": result["sampleCount"],
                    }
                )
                print(
                    f"preflight {index}/{len(scaling_cases())} passed for {sdk}, {entries} entries, {workers} workers",
                    file=sys.stderr,
                    flush=True,
                )
    return make_preflight(
        candidate_commit,
        runtime_matrix,
        cases,
        target_seconds=target_seconds,
        max_iterations_per_worker=max_iterations_per_worker,
        runner=runner,
    )


def run_scaling(
    preflight: dict[str, Any],
    candidate_tree: Path,
    candidate_commit: str,
    runtime_matrix: dict[str, str],
    output_dir: Path,
    *,
    case_timeout_seconds: int,
) -> dict[str, Any]:
    claimed_digest = preflight.get("preflightDigest")
    unsigned_preflight = {
        key: value for key, value in preflight.items() if key != "preflightDigest"
    }
    if not isinstance(claimed_digest, str) or claimed_digest != canonical_json_digest(
        unsigned_preflight
    ):
        raise ValueError("scaling preflight checksum does not match its contents")
    if (
        preflight.get("sourceCommit") != candidate_commit
        or preflight.get("workingTreeDirty") is not False
    ):
        raise ValueError("scaling preflight does not match the clean candidate commit")
    if preflight.get("sampleBudgetFitsTarget") is not True:
        raise ValueError(
            "scaling preflight sample budget does not fit its target duration"
        )
    if (
        preflight.get("runtimeMatrix") != runtime_matrix
        or preflight.get("runner") != runner_info()
    ):
        raise ValueError("scaling preflight host or runtime differs from this run")
    iterations = preflight.get("recommendedIterationsPerWorker")
    if (
        not isinstance(iterations, int)
        or isinstance(iterations, bool)
        or iterations < 1
    ):
        raise ValueError("scaling preflight has no positive declared iteration budget")
    maximum = preflight.get("maxIterationsPerWorker")
    if (
        not isinstance(maximum, int)
        or isinstance(maximum, bool)
        or maximum < 1
        or maximum > SCALING_SPEC["sampleBudget"]["maximumIterationsPerWorker"]
        or iterations > maximum
    ):
        raise ValueError(
            "scaling preflight iteration budget is outside the protocol cap"
        )
    target_seconds = preflight.get("targetSeconds")
    estimated_seconds = preflight.get("estimatedSecondsPerIterationPerWorker")
    estimated_total_seconds = preflight.get("estimatedTotalSeconds")
    cases = preflight.get("cases")
    expected_cases = set(scaling_cases())
    if not isinstance(cases, list) or any(not isinstance(case, dict) for case in cases):
        raise ValueError("scaling preflight cases must be an array of objects")
    case_keys = {
        (case.get("sdk"), case.get("journalEntries"), case.get("workers"))
        for case in cases
    }
    if len(cases) != len(expected_cases) or case_keys != expected_cases:
        raise ValueError("scaling preflight does not cover the full case matrix")
    case_wall_seconds = []
    for case in cases:
        entries = case.get("journalEntries")
        workers = case.get("workers")
        sample_count = case.get("preflightSampleCount")
        if (
            not isinstance(entries, int)
            or isinstance(entries, bool)
            or entries < 0
            or not isinstance(workers, int)
            or isinstance(workers, bool)
            or workers < 1
            or not isinstance(sample_count, int)
            or isinstance(sample_count, bool)
        ):
            raise ValueError("scaling preflight case dimensions must be integers")
        wall_seconds = case.get("preflightWallSeconds")
        if (
            not isinstance(wall_seconds, (int, float))
            or isinstance(wall_seconds, bool)
            or not math.isfinite(wall_seconds)
            or wall_seconds <= 0
        ):
            raise ValueError("scaling preflight case wall times must be positive")
        if sample_count != workers:
            raise ValueError("scaling preflight case samples must equal its workers")
        recovery_us = case.get("recoveryUs")
        if (
            not isinstance(recovery_us, (int, float))
            or isinstance(recovery_us, bool)
            or not math.isfinite(recovery_us)
            or recovery_us < 0
        ):
            raise ValueError("scaling preflight recovery times must be non-negative")
        case_wall_seconds.append(float(wall_seconds))
    if (
        not isinstance(target_seconds, int)
        or isinstance(target_seconds, bool)
        or target_seconds < 1
    ):
        raise ValueError("scaling preflight target duration is invalid")
    if (
        not isinstance(estimated_seconds, (int, float))
        or isinstance(estimated_seconds, bool)
        or not math.isfinite(estimated_seconds)
        or estimated_seconds <= 0
        or not isinstance(estimated_total_seconds, (int, float))
        or isinstance(estimated_total_seconds, bool)
        or not math.isfinite(estimated_total_seconds)
        or estimated_total_seconds > target_seconds
        or not math.isclose(
            estimated_total_seconds,
            estimated_seconds * iterations,
            rel_tol=1e-9,
            abs_tol=1e-6,
        )
        or not math.isclose(
            estimated_seconds,
            sum(case_wall_seconds),
            rel_tol=1e-9,
            abs_tol=1e-6,
        )
    ):
        raise ValueError(
            "scaling preflight budget does not match the complete case matrix"
        )

    current_tree, current_commit = source_tree_info(ROOT, "candidate")
    if current_tree != candidate_tree or current_commit != candidate_commit:
        raise ValueError("candidate worktree changed after the scaling preflight")
    output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    with tempfile.TemporaryDirectory(prefix="g5d-java-scale-compile-") as compile_dir:
        cp = java_classpath(candidate_tree, Path(compile_dir))
        for index, (sdk, entries, workers) in enumerate(scaling_cases(), start=1):
            measured = run_sdk_case(
                sdk,
                entries,
                workers,
                iterations,
                output_dir / f"{sdk}-journal-{entries}-workers-{workers}",
                candidate_tree,
                cp,
                case_timeout_seconds,
            )
            measured["preflightDigest"] = claimed_digest
            measured["sampleBudgetPredeclared"] = True
            results.append(measured)
            print(
                f"scaling {index}/{len(scaling_cases())} passed for {sdk}, {entries} entries, {workers} workers",
                file=sys.stderr,
                flush=True,
            )
    return {
        "schemaVersion": 2,
        "benchmark": "g5d-journal-scaling",
        "mode": "release",
        "scalingPreflight": preflight,
        "preflightDigest": claimed_digest,
        "sampleBudgetPredeclared": True,
        "iterationsPerWorker": iterations,
        "estimatedTotalSeconds": preflight["estimatedTotalSeconds"],
        "scalingRuns": results,
    }


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    preflight_parser = subparsers.add_parser(
        "preflight", help="measure the full three-SDK matrix and declare a budget"
    )
    preflight_parser.add_argument("--output", type=Path, required=True)
    preflight_parser.add_argument(
        "--target-seconds",
        type=int,
        default=SCALING_SPEC["sampleBudget"]["defaultWallTimeBudgetSeconds"],
    )
    preflight_parser.add_argument(
        "--max-iterations-per-worker",
        type=int,
        default=SCALING_SPEC["sampleBudget"]["maximumIterationsPerWorker"],
    )
    preflight_parser.add_argument("--case-timeout-seconds", type=int, default=7200)
    smoke_parser = subparsers.add_parser(
        "smoke", help="run one reduced journal condition in each SDK"
    )
    smoke_parser.add_argument("--output-dir", type=Path, required=True)
    smoke_parser.add_argument("--case-timeout-seconds", type=int, default=120)
    run_parser = subparsers.add_parser(
        "run", help="run the full study using a verified preflight budget"
    )
    run_parser.add_argument("--preflight", type=Path, required=True)
    run_parser.add_argument("--output-dir", type=Path, required=True)
    run_parser.add_argument("--output", type=Path, required=True)
    run_parser.add_argument("--case-timeout-seconds", type=int, default=7200)
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        if (
            shutil.which("javac") is None
            or shutil.which("java") is None
            or shutil.which("node") is None
        ):
            raise ValueError("the full scaling run requires Node.js and a JDK")
        if args.command == "smoke":
            candidate_tree = ROOT
            candidate_commit = git_output(ROOT, "rev-parse", "HEAD")
            runtime_matrix = observed_runtime_matrix()
        else:
            candidate_tree, candidate_commit = source_tree_info(ROOT, "candidate")
            runtime_matrix = reviewed_runtime_matrix()
        if args.command == "preflight":
            if args.case_timeout_seconds < 1:
                raise ValueError("case timeout must be positive")
            preflight = run_preflight(
                candidate_tree,
                candidate_commit,
                runtime_matrix,
                target_seconds=args.target_seconds,
                max_iterations_per_worker=args.max_iterations_per_worker,
                case_timeout_seconds=args.case_timeout_seconds,
            )
            write_json(args.output, preflight)
            result = preflight
        elif args.command == "run":
            if args.case_timeout_seconds < 1:
                raise ValueError("case timeout must be positive")
            preflight = json.loads(args.preflight.read_text(encoding="utf-8"))
            result = run_scaling(
                preflight,
                candidate_tree,
                candidate_commit,
                runtime_matrix,
                args.output_dir,
                case_timeout_seconds=args.case_timeout_seconds,
            )
            write_json(args.output, result)
        else:
            if args.case_timeout_seconds < 1:
                raise ValueError("case timeout must be positive")
            smoke_results = []
            with tempfile.TemporaryDirectory(
                prefix="g5d-java-scale-smoke-compile-"
            ) as compile_dir:
                cp = java_classpath(candidate_tree, Path(compile_dir))
                for sdk in SCALING_SPEC["sdks"]:
                    result = run_sdk_case(
                        sdk,
                        3,
                        2,
                        1,
                        args.output_dir / sdk,
                        candidate_tree,
                        cp,
                        args.case_timeout_seconds,
                    )
                    smoke_results.append(
                        {
                            "sdk": sdk,
                            "sampleCount": result["sampleCount"],
                            "checksPass": result["checks"]["pass"],
                        }
                    )
            result = {
                "mode": "smoke",
                "candidateCommit": candidate_commit,
                "runtimeMatrix": runtime_matrix,
                "scalingResults": smoke_results,
            }
    except (
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
        subprocess.SubprocessError,
    ) as error:
        print(f"G5d cross-SDK scaling failed: {error}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                key: value
                for key, value in result.items()
                if key not in {"scalingRuns", "cases"}
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
