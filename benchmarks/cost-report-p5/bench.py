#!/usr/bin/env python3
"""Paired exact-wheel benchmark for the v4.0.1 cost-report warning patch."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASELINE_SHA256 = "66c453e1e89f5717486ec8c45654176cf4bea20ebfb1eec23c26f377b8573c9f"
ROW_COUNTS = (100, 1_000, 10_000)
MISSING_PERCENTAGES = (0, 50, 100)
REPORT_WORKER = r'''
import contextlib
import hashlib
import io
import json
import resource
import sys
from argparse import Namespace

from gavio.cli import _cost_report

def max_rss_bytes():
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value if sys.platform == "darwin" else value * 1024)

for line in sys.stdin:
    request = json.loads(line)
    if request.get("stop"):
        break
    stdout = io.StringIO()
    stderr = io.StringIO()
    args = Namespace(
        audit=request["audit"],
        events=None,
        group_by="tenant",
        since=None,
        budget_policy=[],
        usage_elapsed_ratio=1.0,
        pretty=False,
    )
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = _cost_report(args)
    text = stdout.getvalue()
    response = {
        "code": code,
        "reportSha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "warningLines": stderr.getvalue().count("warning:"),
        "maxRssBytes": max_rss_bytes(),
    }
    if request.get("validate"):
        report = json.loads(text)
        groups = report.get("groups", {})
        response["validation"] = {
            "requests": report["total"]["requests"],
            "costUsd": report["total"]["costUsd"],
            "groupRequests": sum(group["requests"] for group in groups.values()),
            "groupCostUsd": round(sum(group["costUsd"] for group in groups.values()), 8),
            "unknownRequests": groups.get("unknown", {}).get("requests", 0),
        }
    print(json.dumps(response, sort_keys=True), flush=True)
'''


class Worker:
    """A persistent installed-wheel process, excluding process startup from timings."""

    def __init__(self, site_dir: Path):
        env = os.environ.copy()
        env["PYTHONPATH"] = str(site_dir)
        env["PYTHONNOUSERSITE"] = "1"
        self.process = subprocess.Popen(
            [sys.executable, "-c", REPORT_WORKER],
            cwd=site_dir.parent,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

    def report(self, audit_path: Path, *, validate: bool = False) -> tuple[float, dict[str, Any]]:
        if self.process.stdin is None or self.process.stdout is None:
            raise RuntimeError("benchmark worker pipes were not created")
        request = json.dumps({"audit": str(audit_path), "validate": validate})
        started = time.perf_counter_ns()
        self.process.stdin.write(request + "\n")
        self.process.stdin.flush()
        response_line = self.process.stdout.readline()
        elapsed_ms = (time.perf_counter_ns() - started) / 1_000_000
        if not response_line:
            stderr = self.process.stderr.read() if self.process.stderr else ""
            raise RuntimeError(f"benchmark worker exited without a response: {stderr}")
        response = json.loads(response_line)
        if response.get("code") != 0:
            raise RuntimeError(f"cost report failed in benchmark worker: {response}")
        return elapsed_ms, response

    def close(self) -> None:
        if self.process.stdin and self.process.poll() is None:
            self.process.stdin.write('{"stop":true}\n')
            self.process.stdin.flush()
            self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)

    def __enter__(self) -> Any:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def install_wheel(wheel: Path, site_dir: Path) -> None:
    site_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-deps",
            "--target",
            str(site_dir),
            str(wheel),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )


def make_input(path: Path, rows: int, missing_percent: int) -> tuple[str, float, int]:
    missing_rows = rows * missing_percent // 100
    cost_per_row = 0.000001
    total_cost = round(rows * cost_per_row, 8)
    with path.open("w", encoding="utf-8", newline="\n") as output:
        for index in range(rows):
            dimensions = {} if index < missing_rows else {"tenant": f"tenant-{index % 5}"}
            record = {
                "trace_id": f"trace-{index:05d}",
                "timestamp_utc": "2026-12-01T00:00:00Z",
                "cost_usd": cost_per_row,
                "token_usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                },
                "cost_dimensions": dimensions,
            }
            output.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
    return sha256_file(path), total_cost, missing_rows


def nearest_rank(values: list[float], percentile: int) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("cannot calculate a percentile from an empty sample")
    rank = max(1, math.ceil(percentile / 100 * len(ordered)))
    return ordered[rank - 1]


def validate_response(
    response: dict[str, Any], rows: int, expected_cost: float, missing_rows: int, *, candidate: bool
) -> None:
    validation = response.get("validation")
    if not isinstance(validation, dict):
        raise TypeError("warmup response did not contain validation fields")
    expected_warnings = int(missing_rows > 0) if candidate else int(missing_rows == rows)
    if response.get("warningLines") != expected_warnings:
        raise AssertionError(
            f"unexpected warning count for {'candidate' if candidate else 'baseline'}: "
            f"expected {expected_warnings}, got {response.get('warningLines')}"
        )
    expected = {
        "requests": rows,
        "costUsd": expected_cost,
        "groupRequests": rows,
        "groupCostUsd": expected_cost,
        "unknownRequests": missing_rows,
    }
    for key, value in expected.items():
        if validation.get(key) != value:
            raise AssertionError(f"{key} mismatch: expected {value}, got {validation.get(key)}")


def run_cell(
    baseline_site: Path,
    candidate_site: Path,
    audit_path: Path,
    *,
    rows: int,
    missing_percent: int,
    expected_cost: float,
    missing_rows: int,
    warmups: int,
    blocks: int,
    repeats: int,
) -> dict[str, Any]:
    run_results: list[dict[str, Any]] = []
    input_hash = sha256_file(audit_path)
    for run_index in range(repeats):
        with Worker(baseline_site) as baseline, Worker(candidate_site) as candidate, Worker(
            baseline_site
        ) as aa_left, Worker(baseline_site) as aa_right:
            base_response: dict[str, Any] | None = None
            candidate_response: dict[str, Any] | None = None
            for warmup_index in range(warmups):
                if warmup_index % 2 == 0:
                    _, base_response = baseline.report(audit_path, validate=warmup_index == 0)
                    _, candidate_response = candidate.report(
                        audit_path, validate=warmup_index == 0
                    )
                else:
                    _, candidate_response = candidate.report(audit_path)
                    _, base_response = baseline.report(audit_path)
                _, aa_left_response = aa_left.report(audit_path, validate=warmup_index == 0)
                _, aa_right_response = aa_right.report(audit_path, validate=warmup_index == 0)
                if warmup_index == 0:
                    validate_response(
                        base_response, rows, expected_cost, missing_rows, candidate=False
                    )
                    validate_response(
                        candidate_response, rows, expected_cost, missing_rows, candidate=True
                    )
                    if base_response["reportSha256"] != candidate_response["reportSha256"]:
                        raise AssertionError("baseline and candidate JSON reports differ")
                    if aa_left_response["reportSha256"] != aa_right_response["reportSha256"]:
                        raise AssertionError("identical-build A/A reports differ")

            baseline_ms: list[float] = []
            candidate_ms: list[float] = []
            baseline_hashes: list[str] = []
            candidate_hashes: list[str] = []
            aa_left_ms: list[float] = []
            aa_right_ms: list[float] = []
            baseline_rss: list[int] = [int(base_response["maxRssBytes"])]
            candidate_rss: list[int] = [int(candidate_response["maxRssBytes"])]
            aa_left_rss: list[int] = [int(aa_left_response["maxRssBytes"])]
            aa_right_rss: list[int] = [int(aa_right_response["maxRssBytes"])]
            aa_hashes_match = True
            for block in range(blocks):
                if block % 2 == 0:
                    b_ms, b_response = baseline.report(audit_path)
                    c_ms, c_response = candidate.report(audit_path)
                else:
                    c_ms, c_response = candidate.report(audit_path)
                    b_ms, b_response = baseline.report(audit_path)
                baseline_ms.append(b_ms)
                candidate_ms.append(c_ms)
                baseline_rss.append(int(b_response["maxRssBytes"]))
                candidate_rss.append(int(c_response["maxRssBytes"]))
                baseline_hashes.append(b_response["reportSha256"])
                candidate_hashes.append(c_response["reportSha256"])
                if block % 2 == 0:
                    a_ms, a_response = aa_left.report(audit_path)
                    b_aa_ms, b_aa_response = aa_right.report(audit_path)
                else:
                    b_aa_ms, b_aa_response = aa_right.report(audit_path)
                    a_ms, a_response = aa_left.report(audit_path)
                aa_left_ms.append(a_ms)
                aa_right_ms.append(b_aa_ms)
                aa_left_rss.append(int(a_response["maxRssBytes"]))
                aa_right_rss.append(int(b_aa_response["maxRssBytes"]))
                aa_hashes_match = aa_hashes_match and (
                    a_response["reportSha256"] == b_aa_response["reportSha256"]
                )

            if baseline_hashes != candidate_hashes:
                raise AssertionError("baseline and candidate report hashes differ in timed blocks")
            if not aa_hashes_match:
                raise AssertionError("identical-build A/A report hashes differ")
            base_p50 = nearest_rank(baseline_ms, 50)
            candidate_p50 = nearest_rank(candidate_ms, 50)
            base_p95 = nearest_rank(baseline_ms, 95)
            candidate_p95 = nearest_rank(candidate_ms, 95)
            delta_ms = candidate_p95 - base_p95
            delta_pct = delta_ms / base_p95 * 100 if base_p95 else 0.0
            aa_abs_p95 = nearest_rank(
                [abs(left - right) for left, right in zip(aa_left_ms, aa_right_ms)], 95
            )
            base_rss = max(baseline_rss)
            candidate_peak_rss = max(candidate_rss)
            memory_growth_pct = (
                (candidate_peak_rss - base_rss) / base_rss * 100 if base_rss else 0.0
            )
            aa_base_rss = max(aa_left_rss)
            aa_repeat_rss = max(aa_right_rss)
            aa_memory_delta_pct = (
                abs(aa_repeat_rss - aa_base_rss) / aa_base_rss * 100 if aa_base_rss else 0.0
            )
            run_results.append(
                {
                    "run": run_index + 1,
                    "warmupsPerBuild": warmups,
                    "pairedBlocks": blocks,
                    "baselineP50Ms": round(base_p50, 3),
                    "candidateP50Ms": round(candidate_p50, 3),
                    "baselineP95Ms": round(base_p95, 3),
                    "candidateP95Ms": round(candidate_p95, 3),
                    "baselineWarningLines": int(base_response["warningLines"]),
                    "candidateWarningLines": int(candidate_response["warningLines"]),
                    "candidateP95DeltaMs": round(delta_ms, 3),
                    "candidateP95DeltaPercent": round(delta_pct, 3),
                    "aaAbsoluteP95DeltaMs": round(aa_abs_p95, 3),
                    "baselinePeakRssBytes": base_rss,
                    "candidatePeakRssBytes": candidate_peak_rss,
                    "peakRssGrowthPercent": round(memory_growth_pct, 3),
                    "aaPeakRssDeltaPercent": round(aa_memory_delta_pct, 3),
                    "p95ThresholdExceeded": delta_ms > 5 and delta_pct > 10,
                    "memoryThresholdExceeded": memory_growth_pct > 20,
                    "candidateReportHashesMatchBaseline": True,
                    "aaReportHashesMatch": aa_hashes_match,
                }
            )
    return {
        "rows": rows,
        "missingDimensionsPercent": missing_percent,
        "inputSha256": input_hash,
        "missingRows": missing_rows,
        "malformedRows": 0,
        "providerDispatches": 0,
        "expectedCostUsd": expected_cost,
        "runs": run_results,
    }


def classify(cells: list[dict[str, Any]]) -> tuple[str, list[str]]:
    flagged: list[str] = []
    confirmed: list[str] = []
    memory_flagged: list[str] = []
    for cell in cells:
        label = f"rows={cell['rows']} missing={cell['missingDimensionsPercent']}%"
        runs = cell["runs"]
        p95_flag = any(run["p95ThresholdExceeded"] for run in runs)
        memory_flag = any(run["memoryThresholdExceeded"] for run in runs)
        if p95_flag:
            flagged.append(label)
        if memory_flag:
            memory_flagged.append(label)
        p95_confirmed = len(runs) >= 2 and all(
            run["p95ThresholdExceeded"]
            and run["candidateP95DeltaMs"] > run["aaAbsoluteP95DeltaMs"]
            for run in runs
        )
        memory_confirmed = len(runs) >= 2 and all(
            run["memoryThresholdExceeded"]
            and run["peakRssGrowthPercent"] > run["aaPeakRssDeltaPercent"]
            for run in runs
        )
        if p95_confirmed or memory_confirmed:
            confirmed.append(label)
    if confirmed:
        return "REGRESSION", confirmed
    if flagged or memory_flagged:
        return "INCONCLUSIVE", flagged + memory_flagged
    return "PASS", []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-wheel", type=Path, required=True)
    parser.add_argument("--candidate-wheel", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--warmups", type=int, default=5)
    parser.add_argument("--blocks", type=int, default=30)
    parser.add_argument("--repeats", type=int, default=2)
    args = parser.parse_args()

    baseline_wheel = args.baseline_wheel.resolve()
    candidate_wheel = args.candidate_wheel.resolve()
    if sha256_file(baseline_wheel) != BASELINE_SHA256:
        raise SystemExit("baseline wheel SHA-256 does not match the pinned PyPI v4.0.0 artifact")
    if min(args.warmups, args.blocks, args.repeats) < 1:
        raise SystemExit("warmups, blocks and repeats must be positive integers")

    with tempfile.TemporaryDirectory(prefix="gavio-cost-report-p5-") as temp_dir:
        root = Path(temp_dir)
        baseline_site = root / "baseline-site"
        candidate_site = root / "candidate-site"
        install_wheel(baseline_wheel, baseline_site)
        install_wheel(candidate_wheel, candidate_site)
        cells: list[dict[str, Any]] = []
        for rows in ROW_COUNTS:
            for missing_percent in MISSING_PERCENTAGES:
                audit_path = root / f"audit-{rows}-{missing_percent}.jsonl"
                input_hash, expected_cost, missing_rows = make_input(
                    audit_path, rows, missing_percent
                )
                cell = run_cell(
                    baseline_site,
                    candidate_site,
                    audit_path,
                    rows=rows,
                    missing_percent=missing_percent,
                    expected_cost=expected_cost,
                    missing_rows=missing_rows,
                    warmups=args.warmups,
                    blocks=args.blocks,
                    repeats=args.repeats,
                )
                if cell["inputSha256"] != input_hash:
                    raise AssertionError("audit input changed during benchmark")
                cells.append(cell)

    verdict, flagged_cells = classify(cells)
    result = {
        "schemaVersion": 1,
        "classification": verdict,
        "flaggedCells": flagged_cells,
        "baseline": {"file": baseline_wheel.name, "sha256": sha256_file(baseline_wheel)},
        "candidate": {"file": candidate_wheel.name, "sha256": sha256_file(candidate_wheel)},
        "host": {
            "platform": platform.platform(),
            "architecture": platform.machine(),
            "processor": platform.processor(),
            "cpuCount": os.cpu_count(),
            "python": platform.python_version(),
        },
        "protocol": {
            "rows": ROW_COUNTS,
            "missingDimensionsPercent": MISSING_PERCENTAGES,
            "warmupsPerBuild": args.warmups,
            "pairedBlocks": args.blocks,
            "fullRuns": args.repeats,
            "p95DeltaThresholdMs": 5,
            "p95DeltaThresholdPercent": 10,
            "peakRssGrowthThresholdPercent": 20,
            "memoryComparedWithIdenticalBuildControl": True,
            "nearestRankPercentiles": [50, 95],
            "processStartupExcluded": True,
        },
        "cells": cells,
        "createdUtc": datetime.now(timezone.utc).isoformat(),  # noqa: UP017 -- Python 3.10 support
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"P5 classification: {verdict}")
    print(f"P5 results: {args.out}")
    if flagged_cells:
        print("P5 flagged cells: " + ", ".join(flagged_cells))
    return 1 if verdict == "REGRESSION" else 0


if __name__ == "__main__":
    raise SystemExit(main())
