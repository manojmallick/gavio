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


def raw_samples_digest(bundle: dict[str, Any]) -> str:
    """Return a stable digest for raw process and identical-binary A/A samples."""
    raw_samples = {
        "processRuns": bundle.get("processRuns"),
        "aaControls": bundle.get("aaControls"),
    }
    canonical = json.dumps(
        raw_samples,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(canonical).hexdigest()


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
    if not isinstance(runtime_matrix, dict) or set(runtime_matrix) != set(SPEC["sdks"]):
        raise EvidenceError("manifest.runtimeMatrix must name all three SDKs")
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
    _require_int(manifest.get("seed"), "manifest.seed")
    process_runs = bundle.get("processRuns")
    if not isinstance(process_runs, list):
        raise EvidenceError("processRuns must be an array")
    variants = {item["id"]: item for item in SPEC["variants"]}
    expected_keys = {
        (sdk, variant_id, restart)
        for sdk in SPEC["sdks"]
        for variant_id in variants
        for restart in range(1, restarts + 1)
    }
    seen_keys: set[tuple[str, str, int]] = set()
    runs_by_key: dict[tuple[str, str, int], dict[str, Any]] = {}
    pair_orders: dict[tuple[str, str], set[str]] = {}
    output_digests: dict[str, set[str]] = {sdk: set() for sdk in SPEC["sdks"]}

    for run in process_runs:
        if not isinstance(run, dict):
            raise EvidenceError("each process run must be an object")
        sdk = run.get("sdk")
        variant_id = run.get("variant")
        if sdk not in SPEC["sdks"]:
            raise EvidenceError(f"unsupported SDK {sdk!r}")
        if not isinstance(variant_id, str) or variant_id not in variants:
            raise EvidenceError(f"unsupported G5d variant {variant_id!r}")
        restart = _require_int(run.get("restart"), "run.restart", 1)
        key = (sdk, variant_id, restart)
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
        pair_orders.setdefault((sdk, variant_id), set()).add(pair_order)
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
            f"process run matrix mismatch, missing={missing[:3]}, extra={extra[:3]}"
        )
    if any(len(digests) != 1 for digests in output_digests.values()):
        raise EvidenceError("mock output digest differs across variants within an SDK")
    if mode == "release" and any(len(orders) != 2 for orders in pair_orders.values()):
        raise EvidenceError("release runs must include both paired execution orders")

    aa_controls = bundle.get("aaControls")
    if not isinstance(aa_controls, list):
        raise EvidenceError("aaControls must be an array")
    expected_aa = {
        (sdk, restart) for sdk in SPEC["sdks"] for restart in range(1, restarts + 1)
    }
    seen_aa: set[tuple[str, int]] = set()
    aa_orders: dict[str, set[str]] = {}
    aa_p95_abs_delta_us: dict[str, dict[int, float]] = {sdk: {} for sdk in SPEC["sdks"]}
    for control in aa_controls:
        if not isinstance(control, dict):
            raise EvidenceError("each A/A control must be an object")
        sdk = control.get("sdk")
        if sdk not in SPEC["sdks"]:
            raise EvidenceError(f"unsupported A/A SDK {sdk!r}")
        restart = _require_int(control.get("restart"), "aaControl.restart", 1)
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
        aa_orders.setdefault(sdk, set()).add(pair_order)
        aa_p95_abs_delta_us[sdk][restart] = nearest_rank(
            [abs(a - b) for a, b in zip(left, right, strict=True)], 0.95
        )
    if seen_aa != expected_aa:
        missing = sorted(expected_aa - seen_aa)
        raise EvidenceError(f"A/A control matrix mismatch, missing={missing[:3]}")
    if mode == "release" and any(len(orders) != 2 for orders in aa_orders.values()):
        raise EvidenceError("release A/A controls must include both execution orders")

    variant_report: list[dict[str, Any]] = []
    for sdk in SPEC["sdks"]:
        for variant_id in variants:
            restart_summaries = []
            metric_names = set(SPEC["requiredMetrics"]["all"])
            metric_names.update(SPEC["requiredMetrics"].get(variant_id, []))
            for restart in range(1, restarts + 1):
                samples = runs_by_key[(sdk, variant_id, restart)]["samples"]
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
    for sdk in SPEC["sdks"]:
        baseline = {
            restart: runs_by_key[(sdk, "existing-stable-build", restart)]["samples"][
                "latencyUs"
            ]
            for restart in range(1, restarts + 1)
        }
        for variant_id in variants:
            if variants[variant_id]["source"] != "candidate":
                continue
            restart_deltas = []
            for restart in range(1, restarts + 1):
                candidate_latency = runs_by_key[(sdk, variant_id, restart)]["samples"][
                    "latencyUs"
                ]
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

        direct_medians = []
        metadata_medians = []
        for restart in range(1, restarts + 1):
            direct_medians.append(
                nearest_rank(
                    runs_by_key[(sdk, "direct-mock", restart)]["samples"]["latencyUs"],
                    0.50,
                )
            )
            metadata_medians.append(
                nearest_rank(
                    runs_by_key[(sdk, "candidate-metadata-only", restart)]["samples"][
                        "latencyUs"
                    ],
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
            nearest_rank(baseline[restart], 0.95) for restart in range(1, restarts + 1)
        ]
        metadata_p95 = [
            nearest_rank(
                runs_by_key[(sdk, "candidate-metadata-only", restart)]["samples"][
                    "latencyUs"
                ],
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
                "aaNoiseP95AbsDeltaUs": aa_noise[sdk],
            }
        )

    return {
        "valid": True,
        "processMatrixComplete": True,
        "scalingMatrixComplete": False,
        "protocolComplete": False,
        "protocolCompletenessReason": "separate journal-scaling study is not yet validated",
        "mode": mode,
        "releaseEvidenceEligible": False,
        "releaseEvidenceEligibilityReason": "full process runner and scaling evidence are not yet implemented",
        "processRuns": len(process_runs),
        "aaControls": len(aa_controls),
        "callsPerProcess": call_count,
        "measuredCalls": len(process_runs) * observations,
        "sdkOutputDigestsAgreeWithinSdk": True,
        "aaP95AbsDeltaUsBySdkAndRestart": aa_p95_abs_delta_us,
        "variantMetrics": variant_report,
        "pairedComparisonsToStableBuild": paired_report,
        "proposedPerformanceGates": report_gates,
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
