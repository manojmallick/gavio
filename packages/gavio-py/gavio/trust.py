"""Production trust package helpers.

These helpers create metadata-only evidence bundles for release reviews. The
bundle deliberately stores hashes, counters, statuses, and document pointers
instead of raw prompt, response, tool input, or tool output content.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from .interceptors.audit import AuditRecord, verify_chain

SCHEMA_VERSION = "1.0"
CONTENT_KEY_NAMES = {
    "messages",
    "content",
    "diff",
    "rawmessages",
    "rawprompt",
    "rawresponse",
    "prompttext",
    "responsetext",
    "inputtext",
    "outputtext",
    "rawinput",
    "rawoutput",
}
RESIDENCY_OUTCOMES = ("allow", "deny", "would_block")


@dataclass(frozen=True)
class TrustBundleVerification:
    """Verification result for a Production Trust Bundle."""

    valid: bool
    errors: list[str]
    computed_hash: str


def build_production_trust_bundle(
    *,
    bundle_id: str,
    release: Mapping[str, Any],
    runtime: Mapping[str, Any],
    generated_at: str,
    sdk: Mapping[str, Any] | None = None,
    audit_records: Sequence[AuditRecord] | None = None,
    audit_chain_verified: bool | None = None,
    runtime_events: Sequence[Mapping[str, Any]] | None = None,
    controls: Sequence[Mapping[str, Any]] | None = None,
    documents: Sequence[Mapping[str, Any]] | None = None,
    privacy: Mapping[str, Any] | None = None,
    residency_period: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a deterministic, metadata-only Production Trust Bundle.

    ``generated_at`` is explicit by design so release tooling can create a
    reproducible bundle when it needs one.
    """

    records = list(audit_records or [])
    events = [dict(event) for event in runtime_events or []]
    controls_list = [dict(control) for control in controls or []]
    documents_list = [dict(document) for document in documents or []]

    if audit_chain_verified is None:
        audit_chain_verified = verify_chain(records)

    evidence: dict[str, Any] = {
        "auditChain": _audit_chain_summary(records, audit_chain_verified),
        "runtimeEvents": {
            "eventCount": len(events),
            "contentFree": not _contains_content_keys(events),
            "eventTypes": sorted(
                {
                    str(event.get("type"))
                    for event in events
                    if event.get("type") is not None
                }
            ),
        },
        "controls": controls_list,
    }
    if residency_period is not None:
        evidence["residencyPeriod"] = dict(residency_period)

    bundle: dict[str, Any] = {
        "schemaVersion": SCHEMA_VERSION,
        "bundleId": bundle_id,
        "generatedAt": generated_at,
        "sdk": dict(sdk or {"name": "gavio-python", "version": _installed_version()}),
        "release": dict(release),
        "runtime": dict(runtime),
        "privacy": dict(
            privacy
            or {
                "contentMode": "metadata_only",
                "containsRawContent": False,
                "redactedFields": ["messages", "content", "diff"],
            }
        ),
        "evidence": evidence,
        "documents": documents_list,
    }
    bundle["bundleHash"] = trust_bundle_hash(bundle)
    return bundle


def verify_production_trust_bundle(bundle: Mapping[str, Any]) -> TrustBundleVerification:
    """Verify bundle integrity and privacy posture."""

    computed_hash = trust_bundle_hash(bundle)
    errors: list[str] = []

    if bundle.get("schemaVersion") != SCHEMA_VERSION:
        errors.append("schemaVersion must be 1.0")
    if bundle.get("bundleHash") != computed_hash:
        errors.append("bundleHash does not match bundle content")
    if _contains_content_keys(bundle):
        errors.append("bundle contains content-bearing keys")

    privacy = _as_mapping(bundle.get("privacy"))
    if privacy.get("contentMode") != "metadata_only":
        errors.append("privacy.contentMode must be metadata_only")
    if privacy.get("containsRawContent") is not False:
        errors.append("privacy.containsRawContent must be false")

    evidence = _as_mapping(bundle.get("evidence"))
    audit_chain = _as_mapping(evidence.get("auditChain"))
    if audit_chain.get("verified") is not True:
        errors.append("evidence.auditChain.verified must be true")
    runtime_events = _as_mapping(evidence.get("runtimeEvents"))
    if runtime_events.get("contentFree") is not True:
        errors.append("evidence.runtimeEvents.contentFree must be true")
    if "residencyPeriod" in evidence:
        errors.extend(_residency_period_errors(evidence["residencyPeriod"]))

    return TrustBundleVerification(valid=not errors, errors=errors, computed_hash=computed_hash)


def build_residency_evidence_report(
    *,
    bundle_id: str,
    period_start: str,
    period_end: str,
    generated_at: str,
    release: Mapping[str, Any],
    runtime: Mapping[str, Any],
    audit_records: Sequence[AuditRecord],
    sdk: Mapping[str, Any] | None = None,
    runtime_events: Sequence[Mapping[str, Any]] | None = None,
    controls: Sequence[Mapping[str, Any]] | None = None,
    documents: Sequence[Mapping[str, Any]] | None = None,
    privacy: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a Trust Bundle with a deterministic residency summary for a UTC period.

    The complete source chain is verified before filtering its records to the half-open
    ``[period_start, period_end)`` interval. The bundle hash provides integrity, not a
    private-key signature.
    """

    records = list(audit_records)
    if not verify_chain(records):
        raise ValueError("residency evidence requires a complete, verified audit chain")
    residency_period = _residency_period_summary(records, period_start, period_end)
    return build_production_trust_bundle(
        bundle_id=bundle_id,
        release=release,
        runtime=runtime,
        generated_at=generated_at,
        sdk=sdk,
        audit_records=records,
        audit_chain_verified=True,
        runtime_events=runtime_events,
        controls=controls,
        documents=documents,
        privacy=privacy,
        residency_period=residency_period,
    )


def trust_bundle_hash(bundle: Mapping[str, Any]) -> str:
    """Return ``sha256:<hex>`` for a bundle with ``bundleHash`` excluded."""

    canonical = _canonical_json(_without_bundle_hash(bundle))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def _audit_chain_summary(records: Sequence[AuditRecord], verified: bool) -> dict[str, Any]:
    hashes = [record.content_hash() for record in records]
    return {
        "recordCount": len(records),
        "verified": bool(verified),
        "headHash": _prefixed_hash(hashes[0]) if hashes else "",
        "tailHash": _prefixed_hash(hashes[-1]) if hashes else "",
    }


def _residency_period_summary(
    records: Sequence[AuditRecord], period_start: str, period_end: str
) -> dict[str, Any]:
    start = _parse_period_timestamp(period_start, "periodStart")
    end = _parse_period_timestamp(period_end, "periodEnd")
    if start >= end:
        raise ValueError("periodStart must be before periodEnd")

    outcomes = {outcome: 0 for outcome in RESIDENCY_OUTCOMES}
    regions: dict[tuple[str, str], dict[str, Any]] = {}
    calls_with_residency = 0
    decision_count = 0
    for record in records:
        timestamp = _parse_record_timestamp(record.timestamp_utc)
        if not start <= timestamp < end:
            continue
        events = record.data_residency
        if events:
            calls_with_residency += 1
        for event in events:
            if not isinstance(event, Mapping):
                raise ValueError("residency audit events must be objects")
            outcome = event.get("outcome")
            if outcome not in RESIDENCY_OUTCOMES:
                raise ValueError("residency audit events require a known outcome")
            outcomes[outcome] += 1
            decision_count += 1
            endpoint_regions = event.get("endpointRegions")
            if not isinstance(endpoint_regions, list):
                raise ValueError("residency audit events require endpointRegions lists")
            seen_regions: set[tuple[str, str]] = set()
            for endpoint in endpoint_regions:
                if not isinstance(endpoint, Mapping):
                    raise ValueError("endpoint regions must be objects")
                region_id = endpoint.get("id")
                jurisdiction = endpoint.get("jurisdiction")
                if (
                    not isinstance(region_id, str)
                    or not region_id.strip()
                    or not isinstance(jurisdiction, str)
                    or not jurisdiction.strip()
                ):
                    raise ValueError("endpoint regions require id and jurisdiction strings")
                key = (region_id.strip().lower(), jurisdiction.strip().lower())
                if key in seen_regions:
                    continue
                seen_regions.add(key)
                region = regions.setdefault(
                    key,
                    {
                        "id": key[0],
                        "jurisdiction": key[1],
                        "decisionCount": 0,
                        "outcomeCounts": {item: 0 for item in RESIDENCY_OUTCOMES},
                    },
                )
                region["decisionCount"] += 1
                region["outcomeCounts"][outcome] += 1

    return {
        "periodStart": period_start,
        "periodEnd": period_end,
        "callsWithResidency": calls_with_residency,
        "decisionCount": decision_count,
        "outcomeCounts": outcomes,
        "regions": [regions[key] for key in sorted(regions)],
    }


def _parse_period_timestamp(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z", value
    ):
        raise ValueError(f"{field} must be an ISO 8601 UTC timestamp ending in Z")
    return _parse_timestamp(value, field)


def _parse_record_timestamp(value: str) -> datetime:
    return _parse_timestamp(value, "audit record timestamp")


def _parse_timestamp(value: str, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a timestamp string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"{field} must be an ISO 8601 timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _residency_period_errors(value: Any) -> list[str]:
    prefix = "evidence.residencyPeriod"
    if not isinstance(value, Mapping):
        return [f"{prefix} must be an object"]
    errors: list[str] = []
    expected_fields = {
        "periodStart",
        "periodEnd",
        "callsWithResidency",
        "decisionCount",
        "outcomeCounts",
        "regions",
    }
    if set(value) != expected_fields:
        errors.append(f"{prefix} must contain exactly the canonical residency period fields")
    try:
        start = _parse_period_timestamp(value.get("periodStart"), f"{prefix}.periodStart")
        end = _parse_period_timestamp(value.get("periodEnd"), f"{prefix}.periodEnd")
        if start >= end:
            errors.append(f"{prefix}.periodStart must be before periodEnd")
    except ValueError as error:
        errors.append(str(error))

    calls = value.get("callsWithResidency")
    decisions = value.get("decisionCount")
    for name, count in (("callsWithResidency", calls), ("decisionCount", decisions)):
        if not _is_nonnegative_int(count):
            errors.append(f"{prefix}.{name} must be a non-negative integer")

    outcomes = value.get("outcomeCounts")
    if not isinstance(outcomes, Mapping) or set(outcomes) != set(RESIDENCY_OUTCOMES):
        errors.append(f"{prefix}.outcomeCounts must contain allow, deny, and would_block")
    else:
        if any(not _is_nonnegative_int(outcomes[item]) for item in RESIDENCY_OUTCOMES):
            errors.append(f"{prefix}.outcomeCounts values must be non-negative integers")
        elif _is_nonnegative_int(decisions) and sum(outcomes.values()) != decisions:
            errors.append(f"{prefix}.outcomeCounts must sum to decisionCount")

    if _is_nonnegative_int(calls) and _is_nonnegative_int(decisions) and calls > decisions:
        errors.append(f"{prefix}.callsWithResidency cannot exceed decisionCount")

    regions = value.get("regions")
    if not isinstance(regions, list):
        errors.append(f"{prefix}.regions must be an array")
        return errors
    seen: set[tuple[str, str]] = set()
    previous_region: tuple[str, str] | None = None
    for index, region in enumerate(regions):
        region_prefix = f"{prefix}.regions[{index}]"
        if not isinstance(region, Mapping):
            errors.append(f"{region_prefix} must be an object")
            continue
        region_id = region.get("id")
        jurisdiction = region.get("jurisdiction")
        if not isinstance(region_id, str) or not region_id.strip():
            errors.append(f"{region_prefix}.id must be a non-empty string")
        if not isinstance(jurisdiction, str) or not jurisdiction.strip():
            errors.append(f"{region_prefix}.jurisdiction must be a non-empty string")
        if isinstance(region_id, str) and isinstance(jurisdiction, str):
            key = (region_id.strip().lower(), jurisdiction.strip().lower())
            if key in seen:
                errors.append(f"{region_prefix} duplicates an endpoint region")
            seen.add(key)
            if previous_region is not None and key < previous_region:
                errors.append(f"{prefix}.regions must be sorted by id and jurisdiction")
            previous_region = key
        if set(region) != {"id", "jurisdiction", "decisionCount", "outcomeCounts"}:
            errors.append(f"{region_prefix} must contain exactly the canonical region fields")
        region_decisions = region.get("decisionCount")
        if not _is_nonnegative_int(region_decisions):
            errors.append(f"{region_prefix}.decisionCount must be a non-negative integer")
        elif _is_nonnegative_int(decisions) and region_decisions > decisions:
            errors.append(f"{region_prefix}.decisionCount cannot exceed decisionCount")
        region_outcomes = region.get("outcomeCounts")
        if not isinstance(region_outcomes, Mapping) or set(region_outcomes) != set(
            RESIDENCY_OUTCOMES
        ):
            errors.append(
                f"{region_prefix}.outcomeCounts must contain allow, deny, and would_block"
            )
        elif any(not _is_nonnegative_int(region_outcomes[item]) for item in RESIDENCY_OUTCOMES):
            errors.append(f"{region_prefix}.outcomeCounts values must be non-negative integers")
        elif (
            _is_nonnegative_int(region_decisions)
            and sum(region_outcomes.values()) != region_decisions
        ):
            errors.append(f"{region_prefix}.outcomeCounts must sum to decisionCount")
        if isinstance(outcomes, Mapping) and set(outcomes) == set(RESIDENCY_OUTCOMES):
            if isinstance(region_outcomes, Mapping) and set(region_outcomes) == set(
                RESIDENCY_OUTCOMES
            ):
                for outcome in RESIDENCY_OUTCOMES:
                    if (
                        _is_nonnegative_int(region_outcomes[outcome])
                        and _is_nonnegative_int(outcomes[outcome])
                        and region_outcomes[outcome] > outcomes[outcome]
                    ):
                        errors.append(
                            f"{region_prefix}.outcomeCounts.{outcome} cannot exceed overall count"
                        )
    return errors


def _is_nonnegative_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _prefixed_hash(value: str) -> str:
    return value if value.startswith("sha256:") or not value else f"sha256:{value}"


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _without_bundle_hash(bundle: Mapping[str, Any]) -> dict[str, Any]:
    data = dict(bundle)
    data.pop("bundleHash", None)
    return data


def _contains_content_keys(value: Any) -> bool:
    if isinstance(value, Mapping):
        for key, nested in value.items():
            normalized = str(key).replace("_", "").replace("-", "").lower()
            if normalized in CONTENT_KEY_NAMES:
                return True
            if _contains_content_keys(nested):
                return True
    elif isinstance(value, list | tuple):
        return any(_contains_content_keys(item) for item in value)
    return False


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _installed_version() -> str:
    try:
        return version("gavio")
    except PackageNotFoundError:
        return "4.0.0"
