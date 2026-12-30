"""Preflight and run the local file-journal scaling study for G5d."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from threading import Barrier, local
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "gavio-py"))

from gavio.interceptors.governance import FileStrictBudgetStore, StrictBudgetLimit
from gavio.interceptors.governance.strict_budget import (
    StrictBudgetReservationRecord,
    _encode_record,
)

SPEC = json.loads((Path(__file__).parent / "spec.json").read_text(encoding="utf-8"))
SCALE_SPEC = SPEC["scalingStudy"]
SCOPE = "tenant:g5d-journal-scaling"
LIMIT = StrictBudgetLimit(SCOPE, "1000000000.000000000000")
UPPER_USD = "0.010000000000"
ACTUAL_USD = "0.005000000000"


def canonical_digest(value: Any) -> str:
    encoded = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


class TimedFileStrictBudgetStore(FileStrictBudgetStore):
    """Measure time spent waiting for the SDK's real journal lock."""

    def __init__(self, path: Path) -> None:
        super().__init__(path, lock_timeout_seconds=3600)
        self._timing = local()

    @contextmanager
    def _lock(self) -> Iterator[None]:
        started = time.perf_counter_ns()
        with super()._lock():
            self._timing.wait_us = (time.perf_counter_ns() - started) / 1000.0
            yield

    def consume_lock_wait_us(self) -> float:
        value = getattr(self._timing, "wait_us", 0.0)
        self._timing.wait_us = 0.0
        return value


def seed_journal(path: Path, entry_count: int) -> None:
    """Write valid prior reservation transitions using the SDK record encoder."""
    if entry_count < 0:
        raise ValueError("entry_count must be non-negative")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for index in range(entry_count):
            reservation_id = f"g5d-seed-{index:06d}"
            reserved = StrictBudgetReservationRecord(
                reservation_id=reservation_id,
                status="reserved",
                request_upper_bound_usd=UPPER_USD,
                actual_usd=None,
                scopes=(LIMIT,),
                reason=None,
            )
            settled = StrictBudgetReservationRecord(
                reservation_id=reservation_id,
                status="settled",
                request_upper_bound_usd=UPPER_USD,
                actual_usd=ACTUAL_USD,
                scopes=(LIMIT,),
                reason=None,
            )
            stream.write(_encode_record(reserved) + "\n")
            stream.write(_encode_record(settled) + "\n")


def expected_settled_usd(prior_entries: int, measured_pairs: int) -> str:
    value = Decimal(ACTUAL_USD) * (prior_entries + measured_pairs)
    return f"{value:.12f}"


def run_case(
    journal_entries: int,
    workers: int,
    iterations_per_worker: int,
    run_dir: Path,
) -> dict[str, Any]:
    if journal_entries < 0 or workers < 1 or iterations_per_worker < 1:
        raise ValueError(
            "journal entries must be >= 0 and workers/iterations must be positive"
        )

    run_dir.mkdir(parents=True, exist_ok=True)
    journal_path = run_dir / "strict-budget.journal"
    seed_journal(journal_path, journal_entries)
    initial_storage_bytes = journal_path.stat().st_size
    store = TimedFileStrictBudgetStore(journal_path)

    recovery_started = time.perf_counter_ns()
    recovered_totals = store.totals(SCOPE)
    recovery_us = (time.perf_counter_ns() - recovery_started) / 1000.0
    if recovered_totals.settled_usd != expected_settled_usd(journal_entries, 0):
        raise RuntimeError("recovered journal totals differ from the seeded fixture")

    barrier = Barrier(workers)

    def worker(worker_index: int) -> dict[str, list[float]]:
        reserve_samples: list[float] = []
        settle_samples: list[float] = []
        lock_wait_samples: list[float] = []
        tail_samples: list[float] = []
        barrier.wait(timeout=60)
        for iteration in range(iterations_per_worker):
            reservation_id = (
                f"g5d-run-{journal_entries}-{workers}-{worker_index}-{iteration}"
            )
            pair_started = time.perf_counter_ns()

            operation_started = time.perf_counter_ns()
            reserve_result = store.reserve(reservation_id, (LIMIT,), UPPER_USD)
            reserve_elapsed = (time.perf_counter_ns() - operation_started) / 1000.0
            reserve_wait = store.consume_lock_wait_us()
            reserve_samples.append(max(0.0, reserve_elapsed - reserve_wait))
            lock_wait_samples.append(reserve_wait)

            if not reserve_result.accepted:
                raise RuntimeError(
                    f"reservation denied for {reservation_id}: {reserve_result.reason}"
                )

            operation_started = time.perf_counter_ns()
            settle_result = store.settle(reservation_id, ACTUAL_USD)
            settle_elapsed = (time.perf_counter_ns() - operation_started) / 1000.0
            settle_wait = store.consume_lock_wait_us()
            settle_samples.append(max(0.0, settle_elapsed - settle_wait))
            lock_wait_samples.append(settle_wait)
            if settle_result.status != "settled":
                raise RuntimeError(
                    f"settlement failed for {reservation_id}: {settle_result.status}"
                )

            tail_samples.append((time.perf_counter_ns() - pair_started) / 1000.0)
        return {
            "lockWaitUs": lock_wait_samples,
            "reserveUs": reserve_samples,
            "settleUs": settle_samples,
            "tailLatencyUs": tail_samples,
        }

    run_started = time.perf_counter_ns()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        worker_results = list(pool.map(worker, range(workers)))
    elapsed_seconds = (time.perf_counter_ns() - run_started) / 1_000_000_000

    samples = {
        metric: [value for result in worker_results for value in result[metric]]
        for metric in ("lockWaitUs", "reserveUs", "settleUs", "tailLatencyUs")
    }
    measured_pairs = workers * iterations_per_worker
    final_totals = store.totals(SCOPE)
    expected_total = expected_settled_usd(journal_entries, measured_pairs)
    if final_totals.settled_usd != expected_total:
        raise RuntimeError(
            f"settled total mismatch, expected={expected_total}, actual={final_totals.settled_usd}"
        )
    if final_totals.reserved_usd != "0.000000000000":
        raise RuntimeError("journal contains outstanding benchmark reservations")

    storage_bytes = journal_path.stat().st_size
    sample_report = {
        **samples,
        "recoveryUs": recovery_us,
        "storageBytes": storage_bytes,
        "storageGrowthBytes": storage_bytes - initial_storage_bytes,
        "throughputPerSecond": measured_pairs / elapsed_seconds
        if elapsed_seconds
        else 0.0,
    }
    return {
        "sdk": "python",
        "journalEntries": journal_entries,
        "workers": workers,
        "iterationsPerWorker": iterations_per_worker,
        "sampleCount": measured_pairs,
        "recoveryUs": recovery_us,
        "storageBytes": storage_bytes,
        "storageGrowthBytes": storage_bytes - initial_storage_bytes,
        "throughputPerSecond": measured_pairs / elapsed_seconds
        if elapsed_seconds
        else 0.0,
        "wallSeconds": elapsed_seconds,
        "samples": sample_report,
        "checks": {
            "pass": True,
            "seedEntriesRecovered": journal_entries,
            "completedPairs": measured_pairs,
            "settledUsd": final_totals.settled_usd,
            "reservedUsd": final_totals.reserved_usd,
            "journalSha256": "sha256:"
            + hashlib.sha256(journal_path.read_bytes()).hexdigest(),
        },
    }


def scaling_cases(
    journal_sizes: list[int] | None = None, worker_counts: list[int] | None = None
) -> list[tuple[int, int]]:
    sizes = journal_sizes or SCALE_SPEC["journalEntries"]
    workers = worker_counts or SCALE_SPEC["workers"]
    return [(entries, count) for entries in sizes for count in workers]


def runner_info() -> dict[str, Any]:
    return {
        "os": platform.system(),
        "arch": platform.machine(),
        "cpuModel": platform.processor() or "unknown",
        "cpuCount": os.cpu_count(),
        "python": platform.python_version(),
    }


def source_commit() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def source_worktree_dirty() -> bool:
    result = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return bool(result.stdout.strip())


def require_clean_worktree() -> None:
    if source_worktree_dirty():
        raise ValueError(
            "scaling preflight and release run require a clean source worktree"
        )


def make_preflight(
    target_seconds: int,
    max_iterations_per_worker: int,
    journal_sizes: list[int] | None = None,
    worker_counts: list[int] | None = None,
) -> dict[str, Any]:
    if target_seconds < 1 or max_iterations_per_worker < 1:
        raise ValueError("target seconds and max iterations must be positive")
    if (
        max_iterations_per_worker
        > SCALE_SPEC["sampleBudget"]["maximumIterationsPerWorker"]
    ):
        raise ValueError("maximum iterations per worker exceeds the G5d protocol cap")
    runner = runner_info()
    samples = []
    with tempfile.TemporaryDirectory(prefix="g5d-preflight-") as temporary:
        root = Path(temporary)
        cases = scaling_cases(journal_sizes, worker_counts)
        for index, (journal_entries, workers) in enumerate(cases):
            measured = run_case(journal_entries, workers, 1, root / f"case-{index:02d}")
            print(
                f"preflight {index + 1}/{len(cases)} passed for {journal_entries} entries, {workers} workers",
                file=sys.stderr,
            )
            samples.append(
                {
                    "journalEntries": journal_entries,
                    "workers": workers,
                    "preflightWallSeconds": measured["wallSeconds"],
                    "recoveryUs": measured["recoveryUs"],
                    "preflightSampleCount": measured["sampleCount"],
                }
            )

    seconds_per_full_iteration = sum(item["preflightWallSeconds"] for item in samples)
    recommended = min(
        max_iterations_per_worker,
        int(target_seconds / seconds_per_full_iteration)
        if seconds_per_full_iteration > 0
        else max_iterations_per_worker,
    )
    preflight = {
        "schemaVersion": 1,
        "benchmark": "g5d-journal-scaling-preflight",
        "sourceCommit": source_commit(),
        "workingTreeDirty": source_worktree_dirty(),
        "runner": runner,
        "targetSeconds": target_seconds,
        "maxIterationsPerWorker": max_iterations_per_worker,
        "cases": samples,
        "estimatedSecondsPerIterationPerWorker": seconds_per_full_iteration,
        "recommendedIterationsPerWorker": recommended,
        "estimatedTotalSeconds": seconds_per_full_iteration * recommended,
        "sampleBudgetFitsTarget": recommended >= 1,
    }
    preflight["preflightDigest"] = canonical_digest(preflight)
    return preflight


def run_predeclared_scaling(
    preflight: dict[str, Any],
    output_dir: Path,
    journal_sizes: list[int] | None = None,
    worker_counts: list[int] | None = None,
) -> dict[str, Any]:
    if not isinstance(preflight, dict):
        raise TypeError("preflight must be a JSON object")
    claimed_digest = preflight.get("preflightDigest")
    without_digest = {
        key: value for key, value in preflight.items() if key != "preflightDigest"
    }
    if claimed_digest != canonical_digest(without_digest):
        raise ValueError("preflight file checksum does not match its contents")
    if preflight.get("runner") != runner_info():
        raise ValueError("preflight runner does not match the current host and runtime")
    if preflight.get("sourceCommit") != source_commit():
        raise ValueError("preflight source commit does not match the current worktree")
    if preflight.get("workingTreeDirty") is not source_worktree_dirty():
        raise ValueError("preflight worktree state differs from the current source")
    iterations = preflight.get("recommendedIterationsPerWorker")
    if (
        not isinstance(iterations, int)
        or isinstance(iterations, bool)
        or iterations < 1
        or preflight.get("sampleBudgetFitsTarget") is not True
    ):
        raise ValueError("preflight does not contain a valid declared sample budget")
    cases = scaling_cases(journal_sizes, worker_counts)
    preflight_cases = preflight.get("cases")
    if not isinstance(preflight_cases, list):
        raise TypeError("preflight cases must be an array")
    if len(cases) != len(preflight_cases) or any(
        not isinstance(row, dict)
        or (case[0], case[1]) != (row.get("journalEntries"), row.get("workers"))
        for case, row in zip(cases, preflight_cases, strict=True)
    ):
        raise ValueError("scaling matrix differs from the predeclared preflight matrix")

    output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for index, (entries, workers) in enumerate(cases):
        measured = run_case(
            entries,
            workers,
            iterations,
            output_dir / f"journal-{entries}-workers-{workers}",
        )
        measured["preflightDigest"] = claimed_digest
        measured["sampleBudgetPredeclared"] = True
        results.append(measured)
        print(
            f"scaling {index + 1}/{len(cases)} passed for {entries} entries, {workers} workers",
            file=sys.stderr,
        )
    return {
        "schemaVersion": 1,
        "benchmark": "g5d-journal-scaling",
        "mode": "release",
        "scalingPreflight": preflight,
        "preflightDigest": claimed_digest,
        "sampleBudgetPredeclared": True,
        "iterationsPerWorker": iterations,
        "estimatedTotalSeconds": preflight["estimatedTotalSeconds"],
        "scalingRuns": results,
    }


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    case_parser = subparsers.add_parser(
        "case", help="run one scaling condition for the cross-SDK orchestrator"
    )
    case_parser.add_argument("--entries", type=int, required=True)
    case_parser.add_argument("--workers", type=int, required=True)
    case_parser.add_argument("--iterations", type=int, required=True)
    case_parser.add_argument("--run-dir", type=Path, required=True)
    preflight_parser = subparsers.add_parser(
        "preflight", help="measure the full scaling matrix and declare a budget"
    )
    preflight_parser.add_argument("--output", type=Path, required=True)
    preflight_parser.add_argument(
        "--target-seconds",
        type=int,
        default=SCALE_SPEC["sampleBudget"]["defaultWallTimeBudgetSeconds"],
    )
    preflight_parser.add_argument(
        "--max-iterations-per-worker",
        type=int,
        default=SCALE_SPEC["sampleBudget"]["maximumIterationsPerWorker"],
    )
    run_parser = subparsers.add_parser(
        "run", help="run the full study using a verified preflight budget"
    )
    run_parser.add_argument("--preflight", type=Path, required=True)
    run_parser.add_argument("--output-dir", type=Path, required=True)
    run_parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        if args.command == "case":
            result = run_case(args.entries, args.workers, args.iterations, args.run_dir)
        elif args.command == "preflight":
            require_clean_worktree()
            result = make_preflight(args.target_seconds, args.max_iterations_per_worker)
            _write_json(args.output, result)
        else:
            require_clean_worktree()
            preflight = json.loads(args.preflight.read_text(encoding="utf-8"))
            result = run_predeclared_scaling(preflight, args.output_dir)
            _write_json(args.output, result)
    except (OSError, TypeError, ValueError, RuntimeError) as error:
        print(f"G5d scaling study failed: {error}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {key: value for key, value in result.items() if key != "scalingRuns"},
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
