"""Build and verify a period-bounded residency evidence report."""

from gavio import build_residency_evidence_report, verify_production_trust_bundle
from gavio.interceptors.audit import AuditRecord


def _record(
    trace_id: str,
    timestamp: str,
    previous_hash: str,
    residency: list[dict[str, object]],
) -> AuditRecord:
    return AuditRecord(
        trace_id=trace_id,
        provider="mock",
        model="mock",
        timestamp_utc=timestamp,
        previous_hash=previous_hash,
        prompt_hash=AuditRecord.hash_text(f"prompt-{trace_id}"),
        response_hash=AuditRecord.hash_text(f"response-{trace_id}"),
        data_residency=residency,
    )


def main() -> None:
    before = _record(
        "before-period",
        "2026-07-11T23:59:59Z",
        "",
        [{"requestedResidency": "eu", "endpointRegions": [{"id": "eu-west-1", "jurisdiction": "eu"}], "outcome": "allow"}],
    )
    at_start = _record(
        "at-period-start",
        "2026-07-12T00:00:00Z",
        before.content_hash(),
        [
            {"requestedResidency": "eu", "endpointRegions": [{"id": "eu-west-1", "jurisdiction": "eu"}], "outcome": "allow"},
            {"requestedResidency": "eu", "endpointRegions": [{"id": "us-east-1", "jurisdiction": "us"}], "outcome": "would_block"},
        ],
    )
    during = _record(
        "during-period",
        "2026-07-12T12:00:00Z",
        at_start.content_hash(),
        [{
            "requestedResidency": "eu",
            "endpointRegions": [
                {"id": "eu-west-1", "jurisdiction": "eu"},
                {"id": "us-east-1", "jurisdiction": "us"},
            ],
            "outcome": "deny",
        }],
    )
    at_end = _record(
        "at-period-end",
        "2026-07-13T00:00:00Z",
        during.content_hash(),
        [{"requestedResidency": "eu", "endpointRegions": [{"id": "eu-west-1", "jurisdiction": "eu"}], "outcome": "allow"}],
    )

    report = build_residency_evidence_report(
        bundle_id="residency-prod-2026-07-12",
        period_start="2026-07-12T00:00:00Z",
        period_end="2026-07-13T00:00:00Z",
        generated_at="2026-07-13T01:00:00Z",
        release={"version": "4.0.0", "tag": "v4.0.0"},
        runtime={
            "environment": "production",
            "policySource": "project:prod",
            "eventExportMode": "metadata_only",
        },
        audit_records=[before, at_start, during, at_end],
    )
    verification = verify_production_trust_bundle(report)
    if not verification.valid:
        raise RuntimeError(f"residency evidence did not verify: {verification.errors}")

    period = report["evidence"]["residencyPeriod"]
    print("valid:", verification.valid)
    print("bundleHash:", report["bundleHash"])
    print("source records:", report["evidence"]["auditChain"]["recordCount"])
    print("period decisions:", period["decisionCount"])
    print("outcomes:", period["outcomeCounts"])
    print("regions:", period["regions"])


if __name__ == "__main__":
    main()
