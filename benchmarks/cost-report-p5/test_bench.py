"""Protocol and classification tests for the exact-wheel P5 harness."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path
from typing import Any

BENCH_PATH = Path(__file__).with_name("bench.py")
SPEC = importlib.util.spec_from_file_location("cost_report_p5_bench", BENCH_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("could not load the P5 benchmark module")
BENCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BENCH)


def run(
    *,
    p95_flag: bool = False,
    p95_delta: float = 0.0,
    aa_p95_delta: float = 0.0,
    memory_flag: bool = False,
    memory_growth: float = 0.0,
    aa_memory_delta: float = 0.0,
) -> dict[str, Any]:
    return {
        "p95ThresholdExceeded": p95_flag,
        "candidateP95DeltaMs": p95_delta,
        "aaAbsoluteP95DeltaMs": aa_p95_delta,
        "memoryThresholdExceeded": memory_flag,
        "peakRssGrowthPercent": memory_growth,
        "aaPeakRssDeltaPercent": aa_memory_delta,
    }


def cell(*runs: dict[str, Any]) -> dict[str, Any]:
    return {"rows": 100, "missingDimensionsPercent": 50, "runs": list(runs)}


class P5ClassificationTests(unittest.TestCase):
    def test_clean_cells_pass(self) -> None:
        self.assertEqual(BENCH.classify([cell(run(), run())]), ("PASS", []))

    def test_single_threshold_crossing_is_inconclusive(self) -> None:
        result = BENCH.classify([cell(run(p95_flag=True, p95_delta=8, aa_p95_delta=1), run())])
        self.assertEqual(result[0], "INCONCLUSIVE")

    def test_repeated_p95_crossing_beyond_aa_is_regression(self) -> None:
        first = run(p95_flag=True, p95_delta=8, aa_p95_delta=2)
        second = run(p95_flag=True, p95_delta=9, aa_p95_delta=3)
        self.assertEqual(BENCH.classify([cell(first, second)])[0], "REGRESSION")

    def test_p95_crossing_comparable_with_aa_remains_inconclusive(self) -> None:
        first = run(p95_flag=True, p95_delta=8, aa_p95_delta=8)
        second = run(p95_flag=True, p95_delta=9, aa_p95_delta=10)
        self.assertEqual(BENCH.classify([cell(first, second)])[0], "INCONCLUSIVE")

    def test_memory_growth_requires_repeated_exceedance_beyond_aa(self) -> None:
        first = run(memory_flag=True, memory_growth=25, aa_memory_delta=2)
        second = run(memory_flag=True, memory_growth=23, aa_memory_delta=3)
        self.assertEqual(BENCH.classify([cell(first, second)])[0], "REGRESSION")

    def test_memory_growth_comparable_with_aa_is_inconclusive(self) -> None:
        first = run(memory_flag=True, memory_growth=25, aa_memory_delta=30)
        second = run(memory_flag=True, memory_growth=23, aa_memory_delta=24)
        self.assertEqual(BENCH.classify([cell(first, second)])[0], "INCONCLUSIVE")


class P5CoverageTests(unittest.TestCase):
    def test_candidate_warns_for_partial_or_full_missing_dimensions(self) -> None:
        for missing_rows in (50, 100):
            response = {
                "warningLines": 1,
                "validation": {
                    "requests": 100,
                    "costUsd": 0.0001,
                    "groupRequests": 100,
                    "groupCostUsd": 0.0001,
                    "unknownRequests": missing_rows,
                },
            }
            BENCH.validate_response(response, 100, 0.0001, missing_rows, candidate=True)

    def test_baseline_warns_only_when_all_dimensions_are_missing(self) -> None:
        response = {
            "warningLines": 1,
            "validation": {
                "requests": 100,
                "costUsd": 0.0001,
                "groupRequests": 100,
                "groupCostUsd": 0.0001,
                "unknownRequests": 100,
            },
        }
        BENCH.validate_response(response, 100, 0.0001, 100, candidate=False)


if __name__ == "__main__":
    unittest.main()
