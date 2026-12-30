"""Validate the G5d evidence bundle without external dependencies."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
SPEC = json.loads((HERE / "spec.json").read_text(encoding="utf-8"))
SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
CANDIDATE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+ -]{0,99}$")


class EvidenceError(ValueError):
    """The supplied evidence bundle cannot support the requested claim."""


def nearest_rank(values: list[float], quantile: float) -> float:
    if not values:
        raise EvidenceError("percentiles require at least one observation")
    if not 0 < quantile <= 1:
        raise EvidenceError("quantile must be in the range (0, 1]")
    ordered = sorted(values)
    return ordered[max(0, math.ceil(quantile * len(ordered)) - 1)]


def classify_aa_noise(
    measured_median_delta_us: float, aa_deltas_us: list[float]
) -> str:
    """Mark a measurement inconclusive when A/A noise reaches its effect size."""
    if not aa_deltas_us:
        return "inconclusive"
    aa_p95 = nearest_rank([abs(value) for value in aa_deltas_us], 0.95)
    return "inconclusive" if aa_p95 >= abs(measured_median_delta_us) else "resolved"


def _balanced_order(
    seed: int, domain: str, identity: str, restart: int, restarts: int
) -> int:
    """Return a deterministic, seeded first/second assignment across restarts."""
    schedule = sorted(
        range(1, restarts + 1),
        key=lambda item: (
            hashlib.sha256(
                f"g5d-order-v2\0{domain}\0{seed}\0{identity}\0{item}".encode()
            ).digest(),
            item,
        ),
    )
    return 0 if schedule.index(restart) < (restarts + 1) // 2 else 1


def expected_pair_order(
    seed: int, sdk: str, pair_id: str, restart: int, restarts: int
) -> str:
    side = _balanced_order(
        seed, "baseline-candidate", f"{sdk}\0{pair_id}", restart, restarts
    )
    return "baseline-first" if side == 0 else "candidate-first"


def expected_aa_order(seed: int, sdk: str, restart: int, restarts: int) -> str:
    side = _balanced_order(seed, "identical-binary-aa", sdk, restart, restarts)
    return "left-first" if side == 0 else "right-first"


def _finite_number(value: Any, label: str, *, non_negative: bool = True) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EvidenceError(f"{label} must be a number")
    result = float(value)
    if not math.isfinite(result) or (non_negative and result < 0):
        raise EvidenceError(f"{label} must be finite and non-negative")
    return result


def _require_int(value: Any, label: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise EvidenceError(f"{label} must be an integer >= {minimum}")
    return value


def _validate_sample_array(value: Any, label: str, count: int) -> list[float]:
    if not isinstance(value, list) or len(value) != count:
        raise EvidenceError(f"{label} must contain exactly {count} observations")
    return [
        _finite_number(item, f"{label}[{index}]") for index, item in enumerate(value)
    ]


def _metric_summary(values: list[float]) -> dict[str, float]:
    return {
        "p50": nearest_rank(values, 0.50),
        "p95": nearest_rank(values, 0.95),
        "p99": nearest_rank(values, 0.99),
    }


def canonical_json_digest(value: Any) -> str:
    canonical = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(canonical).hexdigest()


def raw_samples_digest(bundle: dict[str, Any]) -> str:
    """Return a stable digest for all raw G5d process and scaling data."""
    raw_samples = {
        "processRuns": bundle.get("processRuns"),
        "aaControls": bundle.get("aaControls"),
        "scalingRuns": bundle.get("scalingRuns"),
        "scalingPreflight": bundle.get("scalingPreflight"),
    }
    return canonical_json_digest(raw_samples)


def validate_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    """Validate metadata, matrix completeness, raw counts, and self-checks.

    A valid bundle proves protocol shape and emits provisional performance
    diagnostics. It does not establish release eligibility.
    """
    if not isinstance(bundle, dict):
        raise EvidenceError("bundle must be a JSON object")
    if bundle.get("schemaVersion") != SPEC["schemaVersion"]:
        raise EvidenceError("unsupported G5d bundle schemaVersion")
    if bundle.get("benchmark") != SPEC["benchmark"]:
        raise EvidenceError("bundle benchmark does not identify G5d")

    manifest = bundle.get("manifest")
    if not isinstance(manifest, dict):
        raise EvidenceError("manifest is required")
    mode = manifest.get("mode")
    if not isinstance(mode, str) or mode not in {"smoke", "release"}:
        raise EvidenceError("manifest.mode must be 'smoke' or 'release'")
    candidate_name = manifest.get("candidateName")
    if candidate_name is not None and (
        not isinstance(candidate_name, str)
        or not CANDIDATE_NAME_RE.fullmatch(candidate_name)
    ):
        raise EvidenceError(
            "manifest.candidateName must be a short printable release label"
        )
    if mode == "release" and candidate_name is None:
        raise EvidenceError("release mode requires manifest.candidateName")
    variants = {item["id"]: item for item in SPEC["variants"]}
    all_sdks = list(SPEC["sdks"])
    all_candidate_variant_ids = [
        variant_id
        for variant_id, variant in variants.items()
        if variant["source"] == "candidate"
    ]
    selected_sdks = manifest.get("selectedSdks", all_sdks)
    if (
        not isinstance(selected_sdks, list)
        or not selected_sdks
        or any(not isinstance(sdk, str) for sdk in selected_sdks)
        or len(selected_sdks) != len(set(selected_sdks))
        or any(sdk not in all_sdks for sdk in selected_sdks)
    ):
        raise EvidenceError(
            "manifest.selectedSdks must be a non-empty unique SDK subset"
        )
    candidate_variant_ids = manifest.get("selectedVariants", all_candidate_variant_ids)
    if (
        not isinstance(candidate_variant_ids, list)
        or not candidate_variant_ids
        or any(not isinstance(variant_id, str) for variant_id in candidate_variant_ids)
        or len(candidate_variant_ids) != len(set(candidate_variant_ids))
        or any(
            variant_id not in all_candidate_variant_ids
            for variant_id in candidate_variant_ids
        )
    ):
        raise EvidenceError(
            "manifest.selectedVariants must be a non-empty unique candidate-variant subset"
        )
    if mode == "release" and (
        selected_sdks != all_sdks or candidate_variant_ids != all_candidate_variant_ids
    ):
        raise EvidenceError(
            "release mode requires the full SDK and candidate-variant matrix"
        )
    if manifest.get("baselineTag") != SPEC["baselineTag"]:
        raise EvidenceError(f"baselineTag must be {SPEC['baselineTag']}")
    for key in ("baselineCommit", "candidateCommit"):
        if not isinstance(manifest.get(key), str) or not COMMIT_RE.fullmatch(
            manifest[key]
        ):
            raise EvidenceError(
                f"manifest.{key} must be a full 40-character commit SHA"
            )
    if manifest.get("workingTreeDirty") is not False:
        raise EvidenceError("benchmark source worktrees must be clean")
    raw_digest = manifest.get("rawSamplesDigest")
    if not isinstance(raw_digest, str) or not SHA256_RE.fullmatch(raw_digest):
        raise EvidenceError("manifest.rawSamplesDigest must be a sha256 digest")
    try:
        actual_raw_digest = raw_samples_digest(bundle)
    except (TypeError, ValueError) as error:
        raise EvidenceError(
            f"raw samples are not valid canonical JSON: {error}"
        ) from error
    if raw_digest != actual_raw_digest:
        raise EvidenceError("raw process and A/A samples fail their checksum")
    if manifest.get("randomizedPairOrder") is not True:
        raise EvidenceError("manifest.randomizedPairOrder must be true")
    runner = manifest.get("runner")
    if not isinstance(runner, dict):
        raise EvidenceError("manifest.runner is required")
    for key in ("os", "arch", "cpuModel"):
        if not isinstance(runner.get(key), str) or not runner[key].strip():
            raise EvidenceError(f"manifest.runner.{key} must be a non-empty string")
    _require_int(runner.get("cpuCount"), "manifest.runner.cpuCount", 1)
    runtime_matrix = manifest.get("runtimeMatrix")
    if not isinstance(runtime_matrix, dict) or set(runtime_matrix) != set(
        selected_sdks
    ):
        raise EvidenceError(
            "manifest.runtimeMatrix must name exactly manifest.selectedSdks"
        )
    if any(
        not isinstance(value, str) or not value.strip()
        for value in runtime_matrix.values()
    ):
        raise EvidenceError("manifest.runtimeMatrix values must be non-empty strings")
    for sdk, version in runtime_matrix.items():
        parts = version.split(".")
        normalized_version = ".".join(parts[:2]) if sdk == "python" else parts[0]
        if normalized_version not in SPEC["reviewedRuntimes"][sdk]:
            raise EvidenceError(
                f"manifest.runtimeMatrix.{sdk}={version} is outside the reviewed matrix"
            )
    fixture_digest = manifest.get("fixtureDigest")
    if not isinstance(fixture_digest, str) or not SHA256_RE.fullmatch(fixture_digest):
        raise EvidenceError("manifest.fixtureDigest must be a sha256 digest")

    restarts = _require_int(manifest.get("restarts"), "manifest.restarts", 1)
    warmup = _require_int(manifest.get("warmup"), "manifest.warmup")
    observations = _require_int(
        manifest.get("observations"), "manifest.observations", 1
    )
    if mode == "release":
        defaults = SPEC["defaultRun"]
        expected = {
            "restarts": defaults["restarts"],
            "warmup": defaults["warmup"],
            "observations": defaults["observations"],
            "seed": defaults["seed"],
        }
        for key, value in expected.items():
            if manifest.get(key) != value:
                raise EvidenceError(f"release mode requires manifest.{key}={value}")

    call_count = warmup + observations
    seed = _require_int(manifest.get("seed"), "manifest.seed")
    process_runs = bundle.get("processRuns")
    if not isinstance(process_runs, list):
        raise EvidenceError("processRuns must be an array")
    expected_keys = {
        (sdk, pair_id, variant_id, restart)
        for sdk in selected_sdks
        for pair_id in candidate_variant_ids
        for variant_id in ("existing-stable-build", pair_id)
        for restart in range(1, restarts + 1)
    }
    seen_keys: set[tuple[str, str, str, int]] = set()
    runs_by_key: dict[tuple[str, str, str, int], dict[str, Any]] = {}
    pair_orders: dict[tuple[str, str], set[str]] = {}
    pair_order_by_restart: dict[tuple[str, str, int], str] = {}
    output_digests: dict[str, set[str]] = {sdk: set() for sdk in selected_sdks}

    for run in process_runs:
        if not isinstance(run, dict):
            raise EvidenceError("each process run must be an object")
        missing_fields = [
            field
            for field in SPEC["pairedControls"]["processRunFields"]
            if field not in run
        ]
        if missing_fields:
            raise EvidenceError(
                f"process run is missing required fields {missing_fields}"
            )
        sdk = run.get("sdk")
        variant_id = run.get("variant")
        if sdk not in selected_sdks:
            raise EvidenceError(f"unsupported SDK {sdk!r}")
        if not isinstance(variant_id, str) or variant_id not in variants:
            raise EvidenceError(f"unsupported G5d variant {variant_id!r}")
        pair_id = run.get("pairId")
        if not isinstance(pair_id, str) or pair_id not in candidate_variant_ids:
            raise EvidenceError(f"invalid G5d pairId {pair_id!r}")
        if variant_id not in {"existing-stable-build", pair_id}:
            raise EvidenceError(
                f"{variant_id!r} must be the baseline or candidate side named by pairId"
            )
        restart = _require_int(run.get("restart"), "run.restart", 1)
        if restart > restarts:
            raise EvidenceError("run.restart exceeds manifest.restarts")
        key = (sdk, pair_id, variant_id, restart)
        if key in seen_keys:
            raise EvidenceError(f"duplicate process run {key}")
        seen_keys.add(key)
        runs_by_key[key] = run
        if run.get("sourceCommit") != (
            manifest["baselineCommit"]
            if variants[variant_id]["source"] == "baseline"
            else manifest["candidateCommit"]
        ):
            raise EvidenceError(
                f"{key} sourceCommit does not match the declared baseline/candidate"
            )
        pair_order = run.get("pairOrder")
        if not isinstance(pair_order, str) or pair_order not in {
            "baseline-first",
            "candidate-first",
        }:
            raise EvidenceError(f"{key} pairOrder is missing or invalid")
        order_key = (sdk, pair_id, restart)
        prior_order = pair_order_by_restart.setdefault(order_key, pair_order)
        if prior_order != pair_order:
            raise EvidenceError(f"{order_key} baseline/candidate order does not match")
        if pair_order != expected_pair_order(seed, sdk, pair_id, restart, restarts):
            raise EvidenceError(f"{key} pairOrder differs from the seeded schedule")
        run_sequence = _require_int(run.get("runSequence"), f"{key}.runSequence", 1)
        if run_sequence > 2:
            raise EvidenceError(f"{key}.runSequence must be 1 or 2")
        baseline_sequence = 1 if pair_order == "baseline-first" else 2
        expected_sequence = (
            baseline_sequence
            if variant_id == "existing-stable-build"
            else 3 - baseline_sequence
        )
        if run_sequence != expected_sequence:
            raise EvidenceError(f"{key}.runSequence conflicts with pairOrder")
        pair_orders.setdefault((sdk, pair_id), set()).add(pair_order)
        if run.get("fixtureDigest") != fixture_digest:
            raise EvidenceError(f"{key} fixture digest differs from the manifest")

        samples = run.get("samples")
        if not isinstance(samples, dict):
            raise EvidenceError(f"{key} samples must be an object")
        required_metrics = set(SPEC["requiredMetrics"]["all"])
        required_metrics.update(SPEC["requiredMetrics"].get(variant_id, []))
        for metric in required_metrics:
            if metric in {
                "throughputPerSecond",
                "peakRssBytes",
                "cpuTimeUs",
                "errorCount",
                "auditRecords",
                "droppedAuditEvents",
                "queueBacklogMax",
                "shutdownDrainUs",
                "fsyncEnabled",
                "recoveryUs",
                "storageBytes",
            }:
                if metric not in samples:
                    raise EvidenceError(f"{key} is missing metric {metric}")
                if metric == "fsyncEnabled":
                    if samples[metric] is not True:
                        raise EvidenceError(f"{key} must have fsyncEnabled=true")
                elif metric == "errorCount" or metric in {
                    "auditRecords",
                    "droppedAuditEvents",
                    "queueBacklogMax",
                    "storageBytes",
                }:
                    _require_int(samples[metric], f"{key}.{metric}")
                    if metric == "errorCount" and samples[metric] != 0:
                        raise EvidenceError(
                            f"{key} contains provider or request errors"
                        )
                else:
                    _finite_number(samples[metric], f"{key}.{metric}")
            else:
                _validate_sample_array(
                    samples.get(metric), f"{key}.{metric}", observations
                )

        checks = run.get("checks")
        if not isinstance(checks, dict) or checks.get("pass") is not True:
            raise EvidenceError(f"{key} failed its correctness self-check")
        if _require_int(checks.get("callCount"), f"{key}.callCount") != call_count:
            raise EvidenceError(
                f"{key} callCount must include warmups and observations"
            )
        if (
            _require_int(checks.get("providerDispatches"), f"{key}.providerDispatches")
            != call_count
        ):
            raise EvidenceError(f"{key} provider dispatch count does not match calls")
        output_digest = checks.get("outputDigest")
        if not isinstance(output_digest, str) or not SHA256_RE.fullmatch(output_digest):
            raise EvidenceError(f"{key} outputDigest must be a sha256 digest")
        output_digests[sdk].add(output_digest)

        if variant_id == "candidate-durable-local-audit" and (
            samples["auditRecords"] != call_count or samples["droppedAuditEvents"] != 0
        ):
            raise EvidenceError(
                f"{key} audit records were dropped or have an unexpected count"
            )
        if variant_id == "candidate-shared-budget":
            for metric in ("lockWaitUs", "reserveUs", "settleUs"):
                _validate_sample_array(
                    samples.get(metric), f"{key}.{metric}", observations
                )
            if (
                _require_int(checks.get("reservations"), f"{key}.reservations")
                != call_count
            ):
                raise EvidenceError(f"{key} reservation count does not match calls")
            if (
                _require_int(checks.get("settlements"), f"{key}.settlements")
                != call_count
            ):
                raise EvidenceError(f"{key} settlement count does not match calls")

    if seen_keys != expected_keys:
        missing = sorted(expected_keys - seen_keys)
        extra = sorted(seen_keys - expected_keys)
        raise EvidenceError(
            f"paired process run matrix mismatch, missing={missing[:3]}, extra={extra[:3]}"
        )
    if any(len(digests) != 1 for digests in output_digests.values()):
        raise EvidenceError("mock output digest differs across variants within an SDK")
    if mode == "release" and any(len(orders) != 2 for orders in pair_orders.values()):
        raise EvidenceError("release runs must include both paired execution orders")

    aa_controls = bundle.get("aaControls")
    if not isinstance(aa_controls, list):
        raise EvidenceError("aaControls must be an array")
    expected_aa = {
        (sdk, restart) for sdk in selected_sdks for restart in range(1, restarts + 1)
    }
    seen_aa: set[tuple[str, int]] = set()
    aa_orders: dict[str, set[str]] = {}
    aa_p95_abs_delta_us: dict[str, dict[int, float]] = {
        sdk: {} for sdk in selected_sdks
    }
    for control in aa_controls:
        if not isinstance(control, dict):
            raise EvidenceError("each A/A control must be an object")
        sdk = control.get("sdk")
        if sdk not in selected_sdks:
            raise EvidenceError(f"unsupported A/A SDK {sdk!r}")
        restart = _require_int(control.get("restart"), "aaControl.restart", 1)
        if restart > restarts:
            raise EvidenceError("aaControl.restart exceeds manifest.restarts")
        key = (sdk, restart)
        if key in seen_aa:
            raise EvidenceError(f"duplicate A/A control {key}")
        seen_aa.add(key)
        if control.get("binaryCommit") != manifest["baselineCommit"]:
            raise EvidenceError(f"{key} A/A control must use the exact baseline binary")
        left = _validate_sample_array(
            control.get("leftUs"), f"{key}.leftUs", observations
        )
        right = _validate_sample_array(
            control.get("rightUs"), f"{key}.rightUs", observations
        )
        pair_order = control.get("pairOrder")
        if not isinstance(pair_order, str) or pair_order not in {
            "left-first",
            "right-first",
        }:
            raise EvidenceError(f"{key} A/A pairOrder is missing or invalid")
        if pair_order != expected_aa_order(seed, sdk, restart, restarts):
            raise EvidenceError(f"{key} A/A pairOrder differs from the seeded schedule")
        aa_orders.setdefault(sdk, set()).add(pair_order)
        aa_p95_abs_delta_us[sdk][restart] = nearest_rank(
            [abs(a - b) for a, b in zip(left, right, strict=True)], 0.95
        )
    if seen_aa != expected_aa:
        missing = sorted(expected_aa - seen_aa)
        raise EvidenceError(f"A/A control matrix mismatch, missing={missing[:3]}")
    if mode == "release" and any(len(orders) != 2 for orders in aa_orders.values()):
        raise EvidenceError("release A/A controls must include both execution orders")

    scaling_runs = bundle.get("scalingRuns")
    if not isinstance(scaling_runs, list):
        raise EvidenceError("scalingRuns must be an array")
    scaling_spec = SPEC["scalingStudy"]
    scaling_sdks = scaling_spec["sdks"]
    expected_scaling_keys = {
        (sdk, entries, workers)
        for sdk in scaling_sdks
        for entries in scaling_spec["journalEntries"]
        for workers in scaling_spec["workers"]
    }
    seen_scaling_keys: set[tuple[str, int, int]] = set()
    scaling_report: list[dict[str, Any]] = []
    scaling_preflight_digests: set[str] = set()
    scaling_iteration_budgets: set[int] = set()
    scaling_preflight = bundle.get("scalingPreflight")
    if scaling_runs:
        if not isinstance(scaling_preflight, dict):
            raise EvidenceError(
                "scalingPreflight is required when scalingRuns are present"
            )
        preflight_digest = scaling_preflight.get("preflightDigest")
        preflight_without_digest = {
            key: value
            for key, value in scaling_preflight.items()
            if key != "preflightDigest"
        }
        if not isinstance(preflight_digest, str) or not SHA256_RE.fullmatch(
            preflight_digest
        ):
            raise EvidenceError(
                "scalingPreflight.preflightDigest must be a sha256 digest"
            )
        if preflight_digest != canonical_json_digest(preflight_without_digest):
            raise EvidenceError("scalingPreflight checksum does not match its contents")
        if (
            scaling_preflight.get("schemaVersion") != 2
            or scaling_preflight.get("benchmark") != "g5d-journal-scaling-preflight"
        ):
            raise EvidenceError(
                "scalingPreflight has an unsupported schema or benchmark"
            )
        if scaling_preflight.get("sourceCommit") != manifest["candidateCommit"]:
            raise EvidenceError(
                "scaling preflight source commit differs from the candidate"
            )
        if scaling_preflight.get("workingTreeDirty") is not False:
            raise EvidenceError("scaling preflight source worktree must be clean")
        if scaling_preflight.get("sampleBudgetFitsTarget") is not True:
            raise EvidenceError(
                "scaling preflight sample budget exceeds its target duration"
            )
        target_seconds = _require_int(
            scaling_preflight.get("targetSeconds"),
            "scalingPreflight.targetSeconds",
            1,
        )
        max_iterations = _require_int(
            scaling_preflight.get("maxIterationsPerWorker"),
            "scalingPreflight.maxIterationsPerWorker",
            1,
        )
        if max_iterations > scaling_spec["sampleBudget"]["maximumIterationsPerWorker"]:
            raise EvidenceError("scaling preflight exceeds the G5d iteration cap")
        declared_iterations = _require_int(
            scaling_preflight.get("recommendedIterationsPerWorker"),
            "scalingPreflight.recommendedIterationsPerWorker",
            1,
        )
        if declared_iterations > max_iterations:
            raise EvidenceError(
                "scaling preflight exceeds its declared iteration maximum"
            )
        estimated_total_seconds = _finite_number(
            scaling_preflight.get("estimatedTotalSeconds"),
            "scalingPreflight.estimatedTotalSeconds",
        )
        estimated_seconds_per_iteration = _finite_number(
            scaling_preflight.get("estimatedSecondsPerIterationPerWorker"),
            "scalingPreflight.estimatedSecondsPerIterationPerWorker",
        )
        if estimated_total_seconds > target_seconds:
            raise EvidenceError("scaling preflight estimate exceeds target duration")
        preflight_runner = scaling_preflight.get("runner")
        if not isinstance(preflight_runner, dict) or any(
            not isinstance(preflight_runner.get(field), str)
            or not preflight_runner[field].strip()
            for field in ("os", "arch", "cpuModel")
        ):
            raise EvidenceError("scalingPreflight.runner is incomplete")
        _require_int(
            preflight_runner.get("cpuCount"),
            "scalingPreflight.runner.cpuCount",
            1,
        )
        preflight_runtime_matrix = scaling_preflight.get("runtimeMatrix")
        if not isinstance(preflight_runtime_matrix, dict) or set(
            preflight_runtime_matrix
        ) != set(scaling_sdks):
            raise EvidenceError(
                "scalingPreflight.runtimeMatrix must name exactly the scaling SDKs"
            )
        if any(
            not isinstance(version, str) or not version.strip()
            for version in preflight_runtime_matrix.values()
        ):
            raise EvidenceError(
                "scalingPreflight runtime versions must be non-empty strings"
            )
        for sdk, version in preflight_runtime_matrix.items():
            parts = version.split(".")
            normalized = ".".join(parts[:2]) if sdk == "python" else parts[0]
            if normalized not in SPEC["reviewedRuntimes"][sdk]:
                raise EvidenceError(
                    f"scalingPreflight.runtimeMatrix.{sdk}={version} is outside the reviewed matrix"
                )
            if manifest["runtimeMatrix"].get(sdk) != version:
                raise EvidenceError(
                    f"scaling preflight runtime for {sdk} differs from the release run"
                )
        preflight_cases = scaling_preflight.get("cases")
        if not isinstance(preflight_cases, list):
            raise EvidenceError("scalingPreflight.cases must be an array")
        expected_case_keys = {
            (sdk, entries, workers)
            for sdk in scaling_sdks
            for entries in scaling_spec["journalEntries"]
            for workers in scaling_spec["workers"]
        }
        seen_case_keys: set[tuple[str, int, int]] = set()
        for case in preflight_cases:
            if not isinstance(case, dict):
                raise EvidenceError("each scaling preflight case must be an object")
            sdk = case.get("sdk")
            if sdk not in scaling_sdks:
                raise EvidenceError(f"unsupported scaling preflight SDK {sdk!r}")
            entries = _require_int(
                case.get("journalEntries"), "preflight.journalEntries"
            )
            workers = _require_int(case.get("workers"), "preflight.workers", 1)
            case_key = (sdk, entries, workers)
            if case_key in seen_case_keys:
                raise EvidenceError(f"duplicate scaling preflight case {case_key}")
            seen_case_keys.add(case_key)
            if (
                _finite_number(
                    case.get("preflightWallSeconds"),
                    f"{case_key}.preflightWallSeconds",
                )
                <= 0
            ):
                raise EvidenceError(f"{case_key} preflight wall time must be positive")
            _finite_number(case.get("recoveryUs"), f"{case_key}.recoveryUs")
            if (
                _require_int(
                    case.get("preflightSampleCount"),
                    f"{case_key}.preflightSampleCount",
                    1,
                )
                != workers
            ):
                raise EvidenceError(
                    f"{case_key} preflight sample count must equal workers"
                )
        if seen_case_keys != expected_case_keys:
            raise EvidenceError(
                "scaling preflight does not cover the full journal/worker matrix"
            )
        measured_preflight_seconds = sum(
            case["preflightWallSeconds"] for case in preflight_cases
        )
        if not math.isclose(
            estimated_seconds_per_iteration,
            measured_preflight_seconds,
            rel_tol=1e-9,
            abs_tol=1e-6,
        ):
            raise EvidenceError(
                "scaling preflight estimate does not equal its case timings"
            )
        if not math.isclose(
            estimated_total_seconds,
            estimated_seconds_per_iteration * declared_iterations,
            rel_tol=1e-9,
            abs_tol=1e-6,
        ):
            raise EvidenceError(
                "scaling preflight total does not match its declared iteration budget"
            )
    for scaling_run in scaling_runs:
        if not isinstance(scaling_run, dict):
            raise EvidenceError("each scaling run must be an object")
        sdk = scaling_run.get("sdk")
        if sdk not in scaling_sdks:
            raise EvidenceError(f"unsupported scaling SDK {sdk!r}")
        entries = _require_int(
            scaling_run.get("journalEntries"), "scalingRun.journalEntries"
        )
        workers = _require_int(scaling_run.get("workers"), "scalingRun.workers", 1)
        key = (sdk, entries, workers)
        if key in seen_scaling_keys:
            raise EvidenceError(f"duplicate scaling run {key}")
        seen_scaling_keys.add(key)
        if (
            entries not in scaling_spec["journalEntries"]
            or workers not in scaling_spec["workers"]
        ):
            raise EvidenceError(f"unsupported journal scaling condition {key}")
        iterations_per_worker = _require_int(
            scaling_run.get("iterationsPerWorker"),
            f"{key}.iterationsPerWorker",
            1,
        )
        scaling_iteration_budgets.add(iterations_per_worker)
        sample_count = workers * iterations_per_worker
        if (
            _require_int(scaling_run.get("sampleCount"), f"{key}.sampleCount", 1)
            != sample_count
        ):
            raise EvidenceError(
                f"{key} sampleCount differs from workers times iterations"
            )
        if scaling_run.get("sampleBudgetPredeclared") is not True:
            raise EvidenceError(f"{key} sample budget was not predeclared")
        if scaling_runs and iterations_per_worker != declared_iterations:
            raise EvidenceError(f"{key} sample budget differs from scaling preflight")
        preflight_digest = scaling_run.get("preflightDigest")
        if not isinstance(preflight_digest, str) or not SHA256_RE.fullmatch(
            preflight_digest
        ):
            raise EvidenceError(f"{key} preflightDigest must be a sha256 digest")
        scaling_preflight_digests.add(preflight_digest)

        samples = scaling_run.get("samples")
        if not isinstance(samples, dict):
            raise EvidenceError(f"{key} samples must be an object")
        for metric in ("reserveUs", "settleUs", "tailLatencyUs"):
            _validate_sample_array(samples.get(metric), f"{key}.{metric}", sample_count)
        _validate_sample_array(
            samples.get("lockWaitUs"), f"{key}.lockWaitUs", sample_count * 2
        )
        recovery_us = _finite_number(samples.get("recoveryUs"), f"{key}.recoveryUs")
        storage_bytes = _require_int(samples.get("storageBytes"), f"{key}.storageBytes")
        storage_growth_bytes = _require_int(
            samples.get("storageGrowthBytes"), f"{key}.storageGrowthBytes"
        )
        throughput = _finite_number(
            samples.get("throughputPerSecond"), f"{key}.throughputPerSecond"
        )
        checks = scaling_run.get("checks")
        if not isinstance(checks, dict) or checks.get("pass") is not True:
            raise EvidenceError(f"{key} failed its correctness self-check")
        if (
            _require_int(
                checks.get("seedEntriesRecovered"), f"{key}.seedEntriesRecovered"
            )
            != entries
        ):
            raise EvidenceError(
                f"{key} recovered entry count differs from the seeded journal"
            )
        if (
            _require_int(checks.get("completedPairs"), f"{key}.completedPairs")
            != sample_count
        ):
            raise EvidenceError(f"{key} completed pair count differs from sampleCount")
        if checks.get("reservedUsd") != "0.000000000000":
            raise EvidenceError(f"{key} leaves outstanding budget reservations")
        if not isinstance(checks.get("journalSha256"), str) or not SHA256_RE.fullmatch(
            checks["journalSha256"]
        ):
            raise EvidenceError(f"{key} journalSha256 must be a sha256 digest")
        scaling_report.append(
            {
                "sdk": sdk,
                "journalEntries": entries,
                "workers": workers,
                "iterationsPerWorker": iterations_per_worker,
                "sampleCount": sample_count,
                "metrics": {
                    metric: _metric_summary(samples[metric])
                    for metric in (
                        "lockWaitUs",
                        "reserveUs",
                        "settleUs",
                        "tailLatencyUs",
                    )
                }
                | {
                    "recoveryUs": recovery_us,
                    "storageBytes": storage_bytes,
                    "storageGrowthBytes": storage_growth_bytes,
                    "throughputPerSecond": throughput,
                },
            }
        )
    if mode == "release" and seen_scaling_keys != expected_scaling_keys:
        missing = sorted(expected_scaling_keys - seen_scaling_keys)
        extra = sorted(seen_scaling_keys - expected_scaling_keys)
        raise EvidenceError(
            f"scaling matrix mismatch, missing={missing[:3]}, extra={extra[:3]}"
        )
    if len(scaling_preflight_digests) > 1:
        raise EvidenceError("scaling runs use different preflight declarations")
    if scaling_runs and scaling_preflight_digests != {
        scaling_preflight["preflightDigest"]
    }:
        raise EvidenceError(
            "scaling runs do not match the retained preflight declaration"
        )
    if len(scaling_iteration_budgets) > 1:
        raise EvidenceError("scaling runs use different predeclared sample budgets")
    scaling_matrix_complete = seen_scaling_keys == expected_scaling_keys
    full_expected_keys = {
        (sdk, pair_id, variant_id, restart)
        for sdk in all_sdks
        for pair_id in all_candidate_variant_ids
        for variant_id in ("existing-stable-build", pair_id)
        for restart in range(1, restarts + 1)
    }
    selected_process_matrix_complete = seen_keys == expected_keys
    full_process_matrix_complete = (
        selected_sdks == all_sdks
        and candidate_variant_ids == all_candidate_variant_ids
        and seen_keys == full_expected_keys
    )
    protocol_complete = (
        mode == "release" and full_process_matrix_complete and scaling_matrix_complete
    )

    variant_report: list[dict[str, Any]] = []
    for sdk in selected_sdks:
        for pair_id in candidate_variant_ids:
            for variant_id in ("existing-stable-build", pair_id):
                restart_summaries = []
                metric_names = set(SPEC["requiredMetrics"]["all"])
                metric_names.update(SPEC["requiredMetrics"].get(variant_id, []))
                for restart in range(1, restarts + 1):
                    samples = runs_by_key[(sdk, pair_id, variant_id, restart)][
                        "samples"
                    ]
                    metric_summary: dict[str, Any] = {}
                    for metric in metric_names:
                        value = samples[metric]
                        if isinstance(value, list):
                            metric_summary[metric] = _metric_summary(value)
                        elif metric != "fsyncEnabled":
                            metric_summary[metric] = value
                    restart_summaries.append(
                        {"restart": restart, "metrics": metric_summary}
                    )
                variant_report.append(
                    {
                        "sdk": sdk,
                        "variant": variant_id,
                        "pairId": pair_id,
                        "restartCount": restarts,
                        "restartSummaries": restart_summaries,
                    }
                )

    paired_report: list[dict[str, Any]] = []
    aa_noise = {
        sdk: max(restarts_by_restart.values())
        for sdk, restarts_by_restart in aa_p95_abs_delta_us.items()
    }
    report_gates: list[dict[str, Any]] = []
    for sdk in selected_sdks:
        for variant_id in candidate_variant_ids:
            baseline = {
                restart: runs_by_key[
                    (sdk, variant_id, "existing-stable-build", restart)
                ]["samples"]["latencyUs"]
                for restart in range(1, restarts + 1)
            }
            restart_deltas = []
            for restart in range(1, restarts + 1):
                candidate_latency = runs_by_key[(sdk, variant_id, variant_id, restart)][
                    "samples"
                ]["latencyUs"]
                baseline_summary = _metric_summary(baseline[restart])
                candidate_summary = _metric_summary(candidate_latency)
                baseline_p95 = baseline_summary["p95"]
                restart_deltas.append(
                    {
                        "restart": restart,
                        "p50DeltaUs": candidate_summary["p50"]
                        - baseline_summary["p50"],
                        "p95DeltaUs": candidate_summary["p95"] - baseline_p95,
                        "p95RegressionPct": (
                            (candidate_summary["p95"] - baseline_p95)
                            / baseline_p95
                            * 100.0
                            if baseline_p95 > 0
                            else None
                        ),
                    }
                )
            median_p50_delta = nearest_rank(
                [item["p50DeltaUs"] for item in restart_deltas], 0.50
            )
            median_p95_delta = nearest_rank(
                [item["p95DeltaUs"] for item in restart_deltas], 0.50
            )
            paired_report.append(
                {
                    "sdk": sdk,
                    "variant": variant_id,
                    "baseline": "existing-stable-build",
                    "restartDeltas": restart_deltas,
                    "medianP50DeltaUs": median_p50_delta,
                    "medianP95DeltaUs": median_p95_delta,
                    "p50EffectClassification": classify_aa_noise(
                        median_p50_delta,
                        [aa_noise[sdk]],
                    ),
                    "p95EffectClassification": classify_aa_noise(
                        median_p95_delta,
                        [aa_noise[sdk]],
                    ),
                }
            )

        if not {"direct-mock", "candidate-metadata-only"}.issubset(
            candidate_variant_ids
        ):
            continue
        direct_medians = []
        metadata_medians = []
        for restart in range(1, restarts + 1):
            direct_medians.append(
                nearest_rank(
                    runs_by_key[(sdk, "direct-mock", "direct-mock", restart)][
                        "samples"
                    ]["latencyUs"],
                    0.50,
                )
            )
            metadata_medians.append(
                nearest_rank(
                    runs_by_key[
                        (
                            sdk,
                            "candidate-metadata-only",
                            "candidate-metadata-only",
                            restart,
                        )
                    ]["samples"]["latencyUs"],
                    0.50,
                )
            )
        metadata_added_us = nearest_rank(
            [
                candidate - direct
                for candidate, direct in zip(
                    metadata_medians, direct_medians, strict=True
                )
            ],
            0.50,
        )
        stable_p95 = [
            nearest_rank(
                runs_by_key[
                    (sdk, "candidate-metadata-only", "existing-stable-build", restart)
                ]["samples"]["latencyUs"],
                0.95,
            )
            for restart in range(1, restarts + 1)
        ]
        metadata_p95 = [
            nearest_rank(
                runs_by_key[
                    (
                        sdk,
                        "candidate-metadata-only",
                        "candidate-metadata-only",
                        restart,
                    )
                ]["samples"]["latencyUs"],
                0.95,
            )
            for restart in range(1, restarts + 1)
        ]
        p95_regressions = [
            (candidate - stable_value) / stable_value * 100.0
            for candidate, stable_value in zip(metadata_p95, stable_p95, strict=True)
            if stable_value > 0
        ]
        p95_regression_pct = (
            nearest_rank(p95_regressions, 0.50) if p95_regressions else None
        )
        report_gates.append(
            {
                "sdk": sdk,
                "candidateMetadataMedianAddedLatencyUs": metadata_added_us,
                "candidateMetadataMedianAddedLatencyPass": metadata_added_us
                < SPEC["proposedTargets"][
                    "candidateMetadataMedianAddedLatencyUsLessThan"
                ],
                "candidateMetadataP95RegressionPct": p95_regression_pct,
                "candidateMetadataP95RegressionPass": p95_regression_pct is not None
                and p95_regression_pct
                <= SPEC["proposedTargets"][
                    "candidateP95RegressionPctAgainstStableBuildAtMost"
                ],
                "candidateMetadataP50EffectClassification": next(
                    item["p50EffectClassification"]
                    for item in paired_report
                    if item["sdk"] == sdk
                    and item["variant"] == "candidate-metadata-only"
                ),
                "candidateMetadataP95EffectClassification": next(
                    item["p95EffectClassification"]
                    for item in paired_report
                    if item["sdk"] == sdk
                    and item["variant"] == "candidate-metadata-only"
                ),
                "aaNoiseP95AbsDeltaUs": aa_noise[sdk],
            }
        )

    for gate in report_gates:
        aa_classifications = (
            gate["candidateMetadataP50EffectClassification"],
            gate["candidateMetadataP95EffectClassification"],
        )
        if "inconclusive" in aa_classifications:
            gate["candidateMetadataGateStatus"] = "inconclusive"
        elif not (
            gate["candidateMetadataMedianAddedLatencyPass"]
            and gate["candidateMetadataP95RegressionPass"]
        ):
            gate["candidateMetadataGateStatus"] = "fail"
        else:
            gate["candidateMetadataGateStatus"] = "pass"

    release_evidence_eligible = protocol_complete and candidate_name is not None
    gate_statuses = [gate["candidateMetadataGateStatus"] for gate in report_gates]
    if not release_evidence_eligible:
        release_decision = "not-evaluated"
        if mode != "release":
            eligibility_reason = "a release-mode evidence bundle is required"
        elif not full_process_matrix_complete:
            eligibility_reason = "the full three-SDK process matrix is incomplete"
        elif not scaling_matrix_complete:
            eligibility_reason = "the complete journal-scaling matrix is missing"
        else:
            eligibility_reason = "the release candidate is not explicitly named"
        release_decision_reason = eligibility_reason
    elif "fail" in gate_statuses:
        release_decision = "fail"
        failed_sdks = [
            gate["sdk"]
            for gate in report_gates
            if gate["candidateMetadataGateStatus"] == "fail"
        ]
        eligibility_reason = None
        release_decision_reason = (
            "candidate metadata performance targets failed for "
            + ", ".join(failed_sdks)
        )
    elif "inconclusive" in gate_statuses:
        release_decision = "inconclusive"
        inconclusive_sdks = [
            gate["sdk"]
            for gate in report_gates
            if gate["candidateMetadataGateStatus"] == "inconclusive"
        ]
        eligibility_reason = None
        release_decision_reason = (
            "A/A noise prevents a conclusive metadata performance result for "
            + ", ".join(inconclusive_sdks)
        )
    else:
        release_decision = "pass"
        eligibility_reason = None
        release_decision_reason = "all three SDKs passed the metadata latency targets with A/A-resolved comparisons"

    return {
        "valid": True,
        "processMatrixComplete": full_process_matrix_complete,
        "selectedProcessMatrixComplete": selected_process_matrix_complete,
        "selectedSdks": selected_sdks,
        "selectedVariants": candidate_variant_ids,
        "scalingMatrixComplete": scaling_matrix_complete,
        "protocolComplete": protocol_complete,
        "protocolCompletenessReason": None
        if protocol_complete
        else "release mode, the complete process matrix, and the complete journal-scaling matrix are required",
        "mode": mode,
        "candidateName": candidate_name,
        "releaseEvidenceEligible": release_evidence_eligible,
        "releaseEvidenceEligibilityReason": eligibility_reason,
        "releaseDecision": release_decision,
        "releaseDecisionReason": release_decision_reason,
        "processRuns": len(process_runs),
        "aaControls": len(aa_controls),
        "callsPerProcess": call_count,
        "measuredProcessCalls": len(process_runs) * observations,
        "measuredAACalls": len(aa_controls) * 2 * observations,
        "measuredCalls": (len(process_runs) + len(aa_controls) * 2) * observations,
        "sdkOutputDigestsAgreeWithinSdk": True,
        "aaP95AbsDeltaUsBySdkAndRestart": aa_p95_abs_delta_us,
        "variantMetrics": variant_report,
        "pairedComparisonsToStableBuild": paired_report,
        "proposedPerformanceGates": report_gates,
        "scalingRuns": len(scaling_runs),
        "scalingPreflightDigest": next(iter(scaling_preflight_digests), None),
        "scalingIterationsPerWorker": next(iter(scaling_iteration_budgets), None),
        "scalingMetrics": scaling_report,
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python benchmarks/g5d/validate.py <bundle.json>", file=sys.stderr)
        return 2
    try:
        bundle = json.loads(Path(args[0]).read_text(encoding="utf-8"))
        result = validate_bundle(bundle)
    except (OSError, json.JSONDecodeError, EvidenceError) as error:
        print(f"invalid G5d bundle: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
