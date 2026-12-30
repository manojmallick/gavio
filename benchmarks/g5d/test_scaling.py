"""Tests for the G5d local journal scaling study."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from scaling import make_preflight, run_case, run_predeclared_scaling


class G5dScalingTests(unittest.TestCase):
    def test_seeded_journal_recovers_and_measured_pairs_settle(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            result = run_case(3, 2, 1, Path(temporary))

        self.assertEqual(result["checks"]["seedEntriesRecovered"], 3)
        self.assertEqual(result["checks"]["completedPairs"], 2)
        self.assertEqual(result["sampleCount"], 2)
        self.assertEqual(len(result["samples"]["lockWaitUs"]), 4)
        self.assertEqual(len(result["samples"]["reserveUs"]), 2)
        self.assertEqual(len(result["samples"]["settleUs"]), 2)
        self.assertEqual(len(result["samples"]["tailLatencyUs"]), 2)
        self.assertGreater(result["storageGrowthBytes"], 0)
        self.assertTrue(result["checks"]["pass"])

    def test_preflight_budget_is_hashed_and_used_for_full_case_matrix(self) -> None:
        preflight = make_preflight(
            target_seconds=60,
            max_iterations_per_worker=2,
            journal_sizes=[0, 1],
            worker_counts=[1],
        )
        self.assertGreaterEqual(preflight["recommendedIterationsPerWorker"], 1)
        self.assertTrue(preflight["sampleBudgetFitsTarget"])

        with tempfile.TemporaryDirectory() as temporary:
            result = run_predeclared_scaling(
                preflight,
                Path(temporary),
                journal_sizes=[0, 1],
                worker_counts=[1],
            )

        self.assertTrue(result["sampleBudgetPredeclared"])
        self.assertEqual(result["preflightDigest"], preflight["preflightDigest"])
        self.assertEqual(result["scalingPreflight"], preflight)
        self.assertEqual(len(result["scalingRuns"]), 2)

    def test_preflight_checksum_rejects_modified_budget(self) -> None:
        preflight = make_preflight(
            target_seconds=60,
            max_iterations_per_worker=1,
            journal_sizes=[0],
            worker_counts=[1],
        )
        tampered = copy.deepcopy(preflight)
        tampered["recommendedIterationsPerWorker"] += 1
        with (
            tempfile.TemporaryDirectory() as temporary,
            self.assertRaisesRegex(ValueError, "checksum"),
        ):
            run_predeclared_scaling(
                tampered,
                Path(temporary),
                journal_sizes=[0],
                worker_counts=[1],
            )

    def test_preflight_respects_protocol_iteration_cap(self) -> None:
        with self.assertRaisesRegex(ValueError, "protocol cap"):
            make_preflight(
                target_seconds=60,
                max_iterations_per_worker=1001,
                journal_sizes=[0],
                worker_counts=[1],
            )


if __name__ == "__main__":
    unittest.main()
