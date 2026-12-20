from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from gavio import (
    build_production_trust_bundle,
    build_residency_evidence_report,
    trust_bundle_hash,
    verify_production_trust_bundle,
)
from gavio.interceptors.audit import AuditRecord

_VECTORS = Path(__file__).resolve().parents[4] / "test-vectors"


def _records() -> list[AuditRecord]:
    first = AuditRecord(
        trace_id="trace-a",
        provider="mock",
        model="mock",
        timestamp_utc="2026-07-12T12:00:00Z",
        prompt_hash=AuditRecord.hash_text("prompt-a"),
        response_hash=AuditRecord.hash_text("response-a"),
    )
    second = AuditRecord(
        trace_id="trace-b",
        provider="mock",
        model="mock",
        timestamp_utc="2026-07-12T12:00:01Z",
        previous_hash=first.content_hash(),
        prompt_hash=AuditRecord.hash_text("prompt-b"),
        response_hash=AuditRecord.hash_text("response-b"),
    )
    return [first, second]


def test_builds_and_verifies_metadata_only_trust_bundle() -> None:
    bundle = build_production_trust_bundle(
        bundle_id="trust-prod-support-2026-07-12",
        generated_at="2026-07-12T12:00:00Z",
        sdk={"name": "gavio-python", "version": "1.9.0"},
        release={"version": "1.9.0", "tag": "v1.9.0", "commit": "b1ff1be"},
        runtime={
            "environment": "production",
            "policySource": "project:prod-support",
            "controlPlaneEnabled": True,
            "eventExportMode": "metadata_only",
        },
        audit_records=_records(),
        runtime_events=[
            {"type": "trace.start", "data": {"provider": "mock"}},
            {"type": "provider.call.end", "data": {"status": "ok"}},
        ],
        controls=[
            {
                "type": "policy_pack",
                "id": "support",
                "status": "pass",
                "source": "test-vectors/policy-packs/catalog.json",
            }
        ],
        documents=[{"name": "Threat model", "path": "docs/trust-package.md#threat-model"}],
    )

    result = verify_production_trust_bundle(bundle)

    assert result.valid
    assert result.errors == []
    assert bundle["bundleHash"] == result.computed_hash
    assert bundle["evidence"]["auditChain"]["recordCount"] == 2
    assert bundle["evidence"]["runtimeEvents"]["contentFree"] is True


def test_verifies_shared_production_trust_vector() -> None:
    vector = json.loads((_VECTORS / "trust" / "production-trust-bundle.json").read_text())

    result = verify_production_trust_bundle(vector)

    assert result.valid
    assert result.computed_hash == vector["bundleHash"]


def test_verifies_shared_residency_period_vector() -> None:
    vector = json.loads((_VECTORS / "trust" / "residency-period-report.json").read_text())

    result = verify_production_trust_bundle(vector)

    assert result.valid
    assert result.computed_hash == vector["bundleHash"]


def test_shared_residency_period_vector_matches_canonical_schema() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema_path = _VECTORS.parent / "spec" / "ProductionTrustBundle.schema.json"
    schema = json.loads(schema_path.read_text())
    vector = json.loads((_VECTORS / "trust" / "residency-period-report.json").read_text())

    jsonschema.Draft202012Validator(
        schema, format_checker=jsonschema.FormatChecker()
    ).validate(vector)


def test_rejects_tampered_or_content_bearing_bundle() -> None:
    bundle = build_production_trust_bundle(
        bundle_id="trust-prod-support-2026-07-12",
        generated_at="2026-07-12T12:00:00Z",
        sdk={"name": "gavio-python", "version": "1.9.0"},
        release={"version": "1.9.0"},
        runtime={
            "environment": "production",
            "policySource": "project:prod-support",
            "eventExportMode": "metadata_only",
        },
        audit_records=_records(),
    )
    bundle["release"]["version"] = "1.7.1"
    bundle["evidence"]["runtimeEvents"]["contentFree"] = False
    bundle["evidence"]["runtimeEvents"]["content"] = "raw prompt text"

    result = verify_production_trust_bundle(bundle)

    assert not result.valid
    assert "bundleHash does not match bundle content" in result.errors
    assert "bundle contains content-bearing keys" in result.errors
    assert "evidence.runtimeEvents.contentFree must be true" in result.errors


def _residency_records() -> list[AuditRecord]:
    events = [
        [
            {
                "requestedResidency": "eu",
                "endpointRegions": [{"id": "eu-west-1", "jurisdiction": "eu"}],
                "outcome": "allow",
            },
            {
                "requestedResidency": "eu",
                "endpointRegions": [{"id": "us-east-1", "jurisdiction": "us"}],
                "outcome": "would_block",
            },
        ],
        [
            {
                "requestedResidency": "eu",
                "endpointRegions": [{"id": "eu-west-1", "jurisdiction": "eu"}],
                "outcome": "allow",
            },
            {
                "requestedResidency": "eu",
                "endpointRegions": [{"id": "us-east-1", "jurisdiction": "us"}],
                "outcome": "would_block",
            },
        ],
        [
            {
                "requestedResidency": "eu",
                "endpointRegions": [
                    {"id": "eu-west-1", "jurisdiction": "eu"},
                    {"id": "us-east-1", "jurisdiction": "us"},
                ],
                "outcome": "deny",
            }
        ],
        [],
    ]
    timestamps = [
        "2026-07-11T23:59:59Z",
        "2026-07-12T00:00:00Z",
        "2026-07-12T12:00:00Z",
        "2026-07-13T00:00:00Z",
    ]
    records: list[AuditRecord] = []
    previous_hash = ""
    for index, timestamp in enumerate(timestamps):
        record = AuditRecord(
            trace_id=f"residency-{index}",
            provider="mock",
            model="mock",
            timestamp_utc=timestamp,
            previous_hash=previous_hash,
            prompt_hash=AuditRecord.hash_text(f"prompt-{index}"),
            response_hash=AuditRecord.hash_text(f"response-{index}"),
            data_residency=events[index],
        )
        records.append(record)
        previous_hash = record.content_hash()
    return records


def test_builds_deterministic_residency_period_report_from_complete_chain() -> None:
    options = {
        "bundle_id": "residency-2026-07-12",
        "period_start": "2026-07-12T00:00:00Z",
        "period_end": "2026-07-13T00:00:00Z",
        "generated_at": "2026-07-13T01:00:00Z",
        "release": {"version": "3.3.0"},
        "runtime": {
            "environment": "production",
            "policySource": "project:prod",
            "eventExportMode": "metadata_only",
        },
        "audit_records": _residency_records(),
    }

    bundle = build_residency_evidence_report(**options)
    period = bundle["evidence"]["residencyPeriod"]
    shared = json.loads((_VECTORS / "trust" / "residency-period-report.json").read_text())

    assert period == {
        "periodStart": "2026-07-12T00:00:00Z",
        "periodEnd": "2026-07-13T00:00:00Z",
        "callsWithResidency": 2,
        "decisionCount": 3,
        "outcomeCounts": {"allow": 1, "deny": 1, "would_block": 1},
        "regions": [
            {
                "id": "eu-west-1",
                "jurisdiction": "eu",
                "decisionCount": 2,
                "outcomeCounts": {"allow": 1, "deny": 1, "would_block": 0},
            },
            {
                "id": "us-east-1",
                "jurisdiction": "us",
                "decisionCount": 2,
                "outcomeCounts": {"allow": 0, "deny": 1, "would_block": 1},
            },
        ],
    }
    assert bundle["evidence"]["auditChain"]["recordCount"] == 4
    assert bundle["evidence"]["auditChain"]["headHash"]
    assert bundle["evidence"]["auditChain"]["tailHash"]
    assert verify_production_trust_bundle(bundle).valid
    assert period == shared["evidence"]["residencyPeriod"]
    assert build_residency_evidence_report(**options) == bundle


def test_rejects_invalid_period_and_incomplete_source_chain() -> None:
    records = _residency_records()
    options = {
        "bundle_id": "residency-2026-07-12",
        "period_start": "2026-07-13T00:00:00Z",
        "period_end": "2026-07-12T00:00:00Z",
        "generated_at": "2026-07-13T01:00:00Z",
        "release": {"version": "3.3.0"},
        "runtime": {
            "environment": "production",
            "policySource": "project:prod",
            "eventExportMode": "metadata_only",
        },
        "audit_records": records,
    }

    with pytest.raises(ValueError, match="periodStart must be before periodEnd"):
        build_residency_evidence_report(**options)
    with pytest.raises(ValueError, match="UTC timestamp ending in Z"):
        build_residency_evidence_report(**{**options, "period_start": "2026-07-12T00:00:00+00:00"})

    broken = list(records)
    broken[2] = replace(broken[2], previous_hash="bad-chain")
    with pytest.raises(ValueError, match="complete, verified audit chain"):
        build_residency_evidence_report(
            **{
                **options,
                "period_start": "2026-07-12T00:00:00Z",
                "audit_records": broken,
            }
        )


def test_verifier_rejects_tampered_or_malformed_residency_report() -> None:
    bundle = build_residency_evidence_report(
        bundle_id="residency-2026-07-12",
        period_start="2026-07-12T00:00:00Z",
        period_end="2026-07-13T00:00:00Z",
        generated_at="2026-07-13T01:00:00Z",
        release={"version": "3.3.0"},
        runtime={
            "environment": "production",
            "policySource": "project:prod",
            "eventExportMode": "metadata_only",
        },
        audit_records=_residency_records(),
    )
    tampered = json.loads(json.dumps(bundle))
    tampered["evidence"]["residencyPeriod"]["decisionCount"] = 99
    assert not verify_production_trust_bundle(tampered).valid

    malformed = json.loads(json.dumps(bundle))
    malformed["evidence"]["residencyPeriod"]["outcomeCounts"]["allow"] = 9
    malformed["bundleHash"] = trust_bundle_hash(malformed)
    result = verify_production_trust_bundle(malformed)
    assert not result.valid
    assert any("outcomeCounts must sum to decisionCount" in error for error in result.errors)
