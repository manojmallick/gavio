"""Unit tests for G5d bundle validation and A/A noise classification."""

from __future__ import annotations

import copy
import unittest

from validate import (
    SPEC,
    EvidenceError,
    canonical_json_digest,
    classify_aa_noise,
    expected_aa_order,
    expected_pair_order,
    nearest_rank,
    raw_samples_digest,
    validate_bundle,
)


def smoke_bundle() -> dict:
    from validate import SPEC

    baseline = "1" * 40
    candidate = "2" * 40
    fixture_digest = "sha256:" + "a" * 64
    output_digest = "sha256:" + "b" * 64
    manifest = {
        "mode": "smoke",
        "baselineTag": SPEC["baselineTag"],
        "baselineCommit": baseline,
        "candidateCommit": candidate,
        "workingTreeDirty": False,
        "fixtureDigest": fixture_digest,
        "randomizedPairOrder": True,
        "runner": {"os": "test", "arch": "test", "cpuModel": "test", "cpuCount": 1},
        "runtimeMatrix": {
            "python": "3.11.4",
            "javascript": "20.2.0",
            "java": "17.0.15",
        },
        "seed": 7,
        "restarts": 1,
        "warmup": 1,
        "observations": 2,
    }
    runs = []
    for sdk in SPEC["sdks"]:
        candidate_variants = [
            variant for variant in SPEC["variants"] if variant["source"] == "candidate"
        ]
        for candidate_variant in candidate_variants:
            pair_id = candidate_variant["id"]
            pair_order = expected_pair_order(7, sdk, pair_id, 1, 1)
            for variant_id, source_commit in (
                ("existing-stable-build", baseline),
                (pair_id, candidate),
            ):
                samples = {
                    "latencyUs": [100.0, 101.0],
                    "throughputPerSecond": 1000.0,
                    "peakRssBytes": 1000000,
                    "cpuTimeUs": 200.0,
                    "errorCount": 0,
                }
                for metric in SPEC["requiredMetrics"].get(variant_id, []):
                    if metric in {
                        "providerFirstChunkUs",
                        "firstCallerEventUs",
                        "streamCompletionUs",
                        "lockWaitUs",
                        "reserveUs",
                        "settleUs",
                    }:
                        samples[metric] = [10.0, 12.0]
                    elif metric == "fsyncEnabled":
                        samples[metric] = True
                    elif metric == "storageBytes":
                        samples[metric] = 1000
                    elif metric == "auditRecords":
                        samples[metric] = 3
                    else:
                        samples[metric] = 0
                checks = {
                    "pass": True,
                    "callCount": 3,
                    "providerDispatches": 3,
                    "outputDigest": output_digest,
                }
                if variant_id == "candidate-shared-budget":
                    checks.update({"reservations": 3, "settlements": 3})
                runs.append(
                    {
                        "sdk": sdk,
                        "variant": variant_id,
                        "pairId": pair_id,
                        "restart": 1,
                        "runSequence": (
                            1
                            if (variant_id == "existing-stable-build")
                            == (pair_order == "baseline-first")
                            else 2
                        ),
                        "sourceCommit": source_commit,
                        "pairOrder": pair_order,
                        "fixtureDigest": fixture_digest,
                        "samples": samples,
                        "checks": checks,
                    }
                )
    aa = [
        {
            "sdk": sdk,
            "restart": 1,
            "binaryCommit": baseline,
            "pairOrder": expected_aa_order(7, sdk, 1, 1),
            "leftUs": [100.0, 101.0],
            "rightUs": [102.0, 101.0],
        }
        for sdk in SPEC["sdks"]
    ]
    bundle = {
        "schemaVersion": SPEC["schemaVersion"],
        "benchmark": SPEC["benchmark"],
        "manifest": manifest,
        "processRuns": runs,
        "aaControls": aa,
        "scalingRuns": [],
    }
    manifest["rawSamplesDigest"] = raw_samples_digest(bundle)
    return bundle


def scaling_preflight() -> dict:
    from validate import SPEC

    cases = [
        {
            "sdk": sdk,
            "journalEntries": entries,
            "workers": workers,
            "preflightWallSeconds": 0.1,
            "recoveryUs": 5.0,
            "preflightSampleCount": workers,
        }
        for sdk in SPEC["scalingStudy"]["sdks"]
        for entries in SPEC["scalingStudy"]["journalEntries"]
        for workers in SPEC["scalingStudy"]["workers"]
    ]
    preflight = {
        "schemaVersion": 2,
        "benchmark": "g5d-journal-scaling-preflight",
        "sourceCommit": "2" * 40,
        "workingTreeDirty": False,
        "runner": {
            "os": "test",
            "arch": "test",
            "cpuModel": "test",
            "cpuCount": 1,
        },
        "runtimeMatrix": {
            "python": "3.11.4",
            "javascript": "20.2.0",
            "java": "17.0.15",
        },
        "targetSeconds": 60,
        "maxIterationsPerWorker": 100,
        "cases": cases,
        "estimatedSecondsPerIterationPerWorker": 3.6,
        "recommendedIterationsPerWorker": 1,
        "estimatedTotalSeconds": 3.6,
        "sampleBudgetFitsTarget": True,
    }
    preflight["preflightDigest"] = canonical_json_digest(preflight)
    return preflight


def scaling_run_matrix(preflight_digest: str) -> list[dict]:
    from validate import SPEC

    runs = []
    for sdk in SPEC["scalingStudy"]["sdks"]:
        for entries in SPEC["scalingStudy"]["journalEntries"]:
            for workers in SPEC["scalingStudy"]["workers"]:
                sample_count = workers
                runs.append(
                    {
                        "sdk": sdk,
                        "journalEntries": entries,
                        "workers": workers,
                        "iterationsPerWorker": 1,
                        "sampleCount": sample_count,
                        "sampleBudgetPredeclared": True,
                        "preflightDigest": preflight_digest,
                        "samples": {
                            "lockWaitUs": [1.0] * (sample_count * 2),
                            "reserveUs": [2.0] * sample_count,
                            "settleUs": [3.0] * sample_count,
                            "tailLatencyUs": [5.0] * sample_count,
                            "recoveryUs": 7.0,
                            "storageBytes": 1000 + entries,
                            "storageGrowthBytes": 32,
                            "throughputPerSecond": 100.0,
                        },
                        "checks": {
                            "pass": True,
                            "seedEntriesRecovered": entries,
                            "completedPairs": sample_count,
                            "reservedUsd": "0.000000000000",
                            "journalSha256": "sha256:" + "d" * 64,
                        },
                    }
                )
    return runs


def full_release_bundle() -> dict:
    from validate import SPEC

    defaults = SPEC["defaultRun"]
    baseline = "1" * 40
    candidate = "2" * 40
    fixture_digest = "sha256:" + "a" * 64
    output_digest = "sha256:" + "b" * 64
    restarts = defaults["restarts"]
    warmup = defaults["warmup"]
    observations = defaults["observations"]
    call_count = warmup + observations
    candidate_variants = [
        variant["id"]
        for variant in SPEC["variants"]
        if variant["source"] == "candidate"
    ]
    process_runs = []
    for sdk in SPEC["sdks"]:
        for pair_id in candidate_variants:
            for restart in range(1, restarts + 1):
                pair_order = expected_pair_order(
                    defaults["seed"], sdk, pair_id, restart, restarts
                )
                for variant_id, source_commit in (
                    ("existing-stable-build", baseline),
                    (pair_id, candidate),
                ):
                    latency = 1000.0
                    if pair_id == "candidate-metadata-only" and variant_id == pair_id:
                        latency = 1050.0
                    samples = {
                        "latencyUs": [latency] * observations,
                        "throughputPerSecond": 1000.0,
                        "peakRssBytes": 1000000,
                        "cpuTimeUs": 2000.0,
                        "errorCount": 0,
                    }
                    for metric in SPEC["requiredMetrics"].get(variant_id, []):
                        if metric in {
                            "providerFirstChunkUs",
                            "firstCallerEventUs",
                            "streamCompletionUs",
                            "lockWaitUs",
                            "reserveUs",
                            "settleUs",
                        }:
                            samples[metric] = [10.0] * observations
                        elif metric == "fsyncEnabled":
                            samples[metric] = True
                        elif metric == "storageBytes":
                            samples[metric] = 1000
                        elif metric == "auditRecords":
                            samples[metric] = call_count
                        else:
                            samples[metric] = 0
                    checks = {
                        "pass": True,
                        "callCount": call_count,
                        "providerDispatches": call_count,
                        "outputDigest": output_digest,
                    }
                    if variant_id == "candidate-shared-budget":
                        checks.update(
                            {"reservations": call_count, "settlements": call_count}
                        )
                    process_runs.append(
                        {
                            "sdk": sdk,
                            "variant": variant_id,
                            "pairId": pair_id,
                            "restart": restart,
                            "runSequence": (
                                1
                                if (variant_id == "existing-stable-build")
                                == (pair_order == "baseline-first")
                                else 2
                            ),
                            "sourceCommit": source_commit,
                            "pairOrder": pair_order,
                            "fixtureDigest": fixture_digest,
                            "samples": samples,
                            "checks": checks,
                        }
                    )
    aa_controls = [
        {
            "sdk": sdk,
            "restart": restart,
            "binaryCommit": baseline,
            "pairOrder": expected_aa_order(defaults["seed"], sdk, restart, restarts),
            "leftUs": [1000.0] * observations,
            "rightUs": [1001.0] * observations,
        }
        for sdk in SPEC["sdks"]
        for restart in range(1, restarts + 1)
    ]
    preflight = scaling_preflight()
    scaling_runs = scaling_run_matrix(preflight["preflightDigest"])
    bundle = {
        "schemaVersion": SPEC["schemaVersion"],
        "benchmark": SPEC["benchmark"],
        "manifest": {
            "mode": "release",
            "candidateName": "v4.2.0-g5d-rc.1",
            "baselineTag": SPEC["baselineTag"],
            "baselineCommit": baseline,
            "candidateCommit": candidate,
            "workingTreeDirty": False,
            "fixtureDigest": fixture_digest,
            "rawSamplesDigest": "",
            "randomizedPairOrder": True,
            "runner": {
                "os": "test",
                "arch": "test",
                "cpuModel": "test",
                "cpuCount": 1,
            },
            "runtimeMatrix": {
                "python": "3.11.4",
                "javascript": "20.2.0",
                "java": "17.0.15",
            },
            "selectedSdks": SPEC["sdks"],
            "selectedVariants": candidate_variants,
            "seed": defaults["seed"],
            "restarts": restarts,
            "warmup": warmup,
            "observations": observations,
        },
        "processRuns": process_runs,
        "aaControls": aa_controls,
        "scalingPreflight": preflight,
        "scalingRuns": scaling_runs,
    }
    bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)
    return bundle


class G5dValidationTests(unittest.TestCase):
    def test_nearest_rank_percentile(self) -> None:
        self.assertEqual(nearest_rank([4, 1, 3, 2], 0.5), 2)

    def test_aa_noise_comparable_to_effect_is_inconclusive(self) -> None:
        self.assertEqual(classify_aa_noise(2.0, [0.0, 2.0]), "inconclusive")
        self.assertEqual(classify_aa_noise(10.0, [0.0, 2.0]), "resolved")
        self.assertEqual(classify_aa_noise(10.0, []), "inconclusive")

    def test_valid_smoke_bundle_is_not_release_evidence(self) -> None:
        bundle = smoke_bundle()
        before = copy.deepcopy(bundle)
        result = validate_bundle(bundle)
        self.assertTrue(result["valid"])
        self.assertTrue(result["processMatrixComplete"])
        self.assertFalse(result["protocolComplete"])
        self.assertFalse(result["releaseEvidenceEligible"])
        self.assertEqual(result["processRuns"], 30)
        self.assertEqual(result["aaControls"], 3)
        self.assertEqual(result["aaP95AbsDeltaUsBySdkAndRestart"]["python"][1], 2.0)
        self.assertEqual(len(result["variantMetrics"]), 30)
        self.assertEqual(len(result["pairedComparisonsToStableBuild"]), 15)
        self.assertEqual(len(result["proposedPerformanceGates"]), 3)
        self.assertEqual(result["releaseDecision"], "not-evaluated")
        self.assertEqual(bundle, before, "validation must not mutate evidence input")

    def test_complete_release_bundle_is_eligible_and_scores_each_sdk(self) -> None:
        result = validate_bundle(full_release_bundle())

        self.assertTrue(result["protocolComplete"])
        self.assertTrue(result["releaseEvidenceEligible"])
        self.assertIsNone(result["releaseEvidenceEligibilityReason"])
        self.assertEqual(result["releaseDecision"], "pass")
        self.assertEqual(
            [
                gate["candidateMetadataGateStatus"]
                for gate in result["proposedPerformanceGates"]
            ],
            ["pass"] * len(SPEC["sdks"]),
        )

    def test_release_evidence_can_be_complete_when_performance_fails(self) -> None:
        bundle = full_release_bundle()
        for run in bundle["processRuns"]:
            if (
                run["pairId"] == "candidate-metadata-only"
                and run["variant"] == run["pairId"]
            ):
                run["samples"]["latencyUs"] = [1200.0] * bundle["manifest"][
                    "observations"
                ]
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)

        result = validate_bundle(bundle)

        self.assertTrue(result["releaseEvidenceEligible"])
        self.assertEqual(result["releaseDecision"], "fail")
        self.assertEqual(
            [
                gate["candidateMetadataGateStatus"]
                for gate in result["proposedPerformanceGates"]
            ],
            ["fail"] * len(SPEC["sdks"]),
        )

    def test_release_result_is_inconclusive_when_aa_noise_is_larger(self) -> None:
        bundle = full_release_bundle()
        for run in bundle["processRuns"]:
            if (
                run["pairId"] == "candidate-metadata-only"
                and run["variant"] == run["pairId"]
            ):
                run["samples"]["latencyUs"] = [1005.0] * bundle["manifest"][
                    "observations"
                ]
        for control in bundle["aaControls"]:
            control["rightUs"] = [1010.0] * bundle["manifest"]["observations"]
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)

        result = validate_bundle(bundle)

        self.assertTrue(result["releaseEvidenceEligible"])
        self.assertEqual(result["releaseDecision"], "inconclusive")
        self.assertEqual(
            [
                gate["candidateMetadataGateStatus"]
                for gate in result["proposedPerformanceGates"]
            ],
            ["inconclusive"] * len(SPEC["sdks"]),
        )

    def test_release_rejects_an_inconsistent_scaling_preflight_budget(self) -> None:
        bundle = full_release_bundle()
        preflight = bundle["scalingPreflight"]
        preflight["estimatedTotalSeconds"] += 1.0
        preflight["preflightDigest"] = canonical_json_digest(
            {key: value for key, value in preflight.items() if key != "preflightDigest"}
        )
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)

        with self.assertRaisesRegex(
            EvidenceError, "does not match its declared iteration budget"
        ):
            validate_bundle(bundle)

    def test_missing_variant_restart_is_rejected(self) -> None:
        bundle = smoke_bundle()
        bundle["processRuns"].pop()
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)
        with self.assertRaisesRegex(
            EvidenceError, "paired process run matrix mismatch"
        ):
            validate_bundle(bundle)

    def test_partial_smoke_matrix_is_valid_but_not_full_or_release_eligible(
        self,
    ) -> None:
        bundle = smoke_bundle()
        selected_variants = [
            "direct-mock",
            "candidate-metadata-only",
            "candidate-durable-local-audit",
            "candidate-streaming",
        ]
        bundle["manifest"]["selectedSdks"] = ["python"]
        bundle["manifest"]["selectedVariants"] = selected_variants
        bundle["manifest"]["runtimeMatrix"] = {"python": "3.11.4"}
        bundle["processRuns"] = [
            run
            for run in bundle["processRuns"]
            if run["sdk"] == "python" and run["pairId"] in selected_variants
        ]
        bundle["aaControls"] = [
            control for control in bundle["aaControls"] if control["sdk"] == "python"
        ]
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)

        result = validate_bundle(bundle)

        self.assertFalse(result["processMatrixComplete"])
        self.assertTrue(result["selectedProcessMatrixComplete"])
        self.assertFalse(result["releaseEvidenceEligible"])
        self.assertEqual(result["selectedSdks"], ["python"])
        self.assertEqual(result["selectedVariants"], selected_variants)
        self.assertEqual(len(result["pairedComparisonsToStableBuild"]), 4)
        self.assertEqual(len(result["proposedPerformanceGates"]), 1)

    def test_release_mode_rejects_partial_sdk_or_variant_selection(self) -> None:
        bundle = smoke_bundle()
        bundle["manifest"]["mode"] = "release"
        bundle["manifest"]["candidateName"] = "v4.2.0-g5d-rc.1"
        bundle["manifest"]["selectedSdks"] = ["python"]
        with self.assertRaisesRegex(
            EvidenceError, "full SDK and candidate-variant matrix"
        ):
            validate_bundle(bundle)

    def test_baseline_and_candidate_must_share_pair_order(self) -> None:
        bundle = smoke_bundle()
        candidate_run = next(
            run for run in bundle["processRuns"] if run["variant"] == "direct-mock"
        )
        candidate_run["pairOrder"] = "candidate-first"
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)
        with self.assertRaisesRegex(
            EvidenceError, "baseline/candidate order does not match"
        ):
            validate_bundle(bundle)

    def test_candidate_run_cannot_claim_another_variant_pair(self) -> None:
        bundle = smoke_bundle()
        run = next(
            run for run in bundle["processRuns"] if run["variant"] == "direct-mock"
        )
        run["pairId"] = "candidate-streaming"
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)
        with self.assertRaisesRegex(
            EvidenceError, "must be the baseline or candidate side"
        ):
            validate_bundle(bundle)

    def test_pair_run_sequence_must_match_declared_order(self) -> None:
        bundle = smoke_bundle()
        run = next(
            run
            for run in bundle["processRuns"]
            if run["sdk"] == "python" and run["variant"] == "direct-mock"
        )
        run["runSequence"] = 1 if run["runSequence"] == 2 else 2
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)
        with self.assertRaisesRegex(
            EvidenceError, "runSequence conflicts with pairOrder"
        ):
            validate_bundle(bundle)

    def test_pair_order_must_follow_seeded_balanced_schedule(self) -> None:
        bundle = smoke_bundle()
        pair_id = "direct-mock"
        wrong_order = (
            "candidate-first"
            if expected_pair_order(7, "python", pair_id, 1, 1) == "baseline-first"
            else "baseline-first"
        )
        for run in bundle["processRuns"]:
            if run["sdk"] == "python" and run["pairId"] == pair_id:
                run["pairOrder"] = wrong_order
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)
        with self.assertRaisesRegex(
            EvidenceError, "pairOrder differs from the seeded schedule"
        ):
            validate_bundle(bundle)

    def test_seeded_release_orders_are_balanced_across_restarts(self) -> None:
        pair_orders = [
            expected_pair_order(271828, "python", "direct-mock", restart, 10)
            for restart in range(1, 11)
        ]
        aa_orders = [
            expected_aa_order(271828, "python", restart, 10) for restart in range(1, 11)
        ]
        self.assertEqual(pair_orders.count("baseline-first"), 5)
        self.assertEqual(pair_orders.count("candidate-first"), 5)
        self.assertEqual(aa_orders.count("left-first"), 5)
        self.assertEqual(aa_orders.count("right-first"), 5)

    def test_aa_order_must_follow_seeded_schedule(self) -> None:
        bundle = smoke_bundle()
        control = next(item for item in bundle["aaControls"] if item["sdk"] == "python")
        control["pairOrder"] = (
            "right-first"
            if expected_aa_order(7, "python", 1, 1) == "left-first"
            else "left-first"
        )
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)
        with self.assertRaisesRegex(
            EvidenceError, "A/A pairOrder differs from the seeded schedule"
        ):
            validate_bundle(bundle)

    def test_durable_audit_requires_fsync_and_no_dropped_records(self) -> None:
        bundle = smoke_bundle()
        run = next(
            run
            for run in bundle["processRuns"]
            if run["variant"] == "candidate-durable-local-audit"
        )
        run["samples"]["fsyncEnabled"] = False
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)
        with self.assertRaisesRegex(EvidenceError, "fsyncEnabled=true"):
            validate_bundle(bundle)

    def test_dirty_source_worktree_is_rejected(self) -> None:
        bundle = copy.deepcopy(smoke_bundle())
        bundle["manifest"]["workingTreeDirty"] = True
        with self.assertRaisesRegex(EvidenceError, "worktrees must be clean"):
            validate_bundle(bundle)

    def test_unreviewed_runtime_is_rejected(self) -> None:
        bundle = smoke_bundle()
        bundle["manifest"]["runtimeMatrix"]["python"] = "3.13.0"
        with self.assertRaisesRegex(EvidenceError, "outside the reviewed matrix"):
            validate_bundle(bundle)

    def test_request_errors_are_rejected(self) -> None:
        bundle = smoke_bundle()
        bundle["processRuns"][0]["samples"]["errorCount"] = 1
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)
        with self.assertRaisesRegex(
            EvidenceError, "contains provider or request errors"
        ):
            validate_bundle(bundle)

    def test_raw_sample_checksum_rejects_modified_samples(self) -> None:
        bundle = smoke_bundle()
        bundle["processRuns"][0]["samples"]["latencyUs"][0] = 999.0
        with self.assertRaisesRegex(EvidenceError, "fail their checksum"):
            validate_bundle(bundle)

    def test_scaling_matrix_requires_predeclared_samples_and_reports_percentiles(
        self,
    ) -> None:
        bundle = smoke_bundle()
        preflight = scaling_preflight()
        bundle["scalingPreflight"] = preflight
        bundle["scalingRuns"] = scaling_run_matrix(preflight["preflightDigest"])
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)
        result = validate_bundle(bundle)
        self.assertTrue(result["scalingMatrixComplete"])
        self.assertFalse(result["protocolComplete"], "smoke data is not a release run")
        self.assertEqual(len(result["scalingMetrics"]), 36)
        self.assertEqual(
            {item["sdk"] for item in result["scalingMetrics"]},
            {"python", "javascript", "java"},
        )
        self.assertEqual(
            result["scalingMetrics"][0]["metrics"]["tailLatencyUs"]["p95"], 5.0
        )

    def test_scaling_run_without_predeclared_budget_is_rejected(self) -> None:
        bundle = smoke_bundle()
        preflight = scaling_preflight()
        bundle["scalingPreflight"] = preflight
        bundle["scalingRuns"] = scaling_run_matrix(preflight["preflightDigest"])
        bundle["scalingRuns"][0]["sampleBudgetPredeclared"] = False
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)
        with self.assertRaisesRegex(EvidenceError, "was not predeclared"):
            validate_bundle(bundle)

    def test_scaling_preflight_requires_clean_candidate_source(self) -> None:
        bundle = smoke_bundle()
        preflight = scaling_preflight()
        preflight["workingTreeDirty"] = True
        preflight["preflightDigest"] = canonical_json_digest(
            {key: value for key, value in preflight.items() if key != "preflightDigest"}
        )
        bundle["scalingPreflight"] = preflight
        bundle["scalingRuns"] = scaling_run_matrix(preflight["preflightDigest"])
        bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)
        with self.assertRaisesRegex(EvidenceError, "source worktree must be clean"):
            validate_bundle(bundle)

    def test_non_object_bundle_is_rejected(self) -> None:
        with self.assertRaisesRegex(EvidenceError, "bundle must be a JSON object"):
            validate_bundle([])  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
