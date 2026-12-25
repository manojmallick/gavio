# Production Trust Package

Feature ID: `F-TRUST-01`
Since: `1.8.0`

The Production Trust Package is a metadata-only evidence bundle for release
reviews. It gives production, security, and compliance teams a single artifact
that says which Gavio controls ran, which evidence files back the release, and
whether the bundle itself has been tampered with.

The bundle is not an audit log replacement. It is a release-review summary that
points to audit chains, runtime event exports, benchmark output, policy packs,
eval reports, and architecture documents without storing raw prompt, response,
or tool content.

`bundleHash` is a canonical SHA-256 integrity hash. It detects edits when the
bundle is verified, but it is not a private-key signature and does not identify
who produced the bundle.

## Bundle Shape

The canonical schema is
[`spec/ProductionTrustBundle.schema.json`](../spec/ProductionTrustBundle.schema.json).

```json
{
  "schemaVersion": "1.0",
  "bundleId": "trust-prod-support-2026-07-12",
  "release": { "version": "2.0.0", "tag": "v2.0.0" },
  "runtime": {
    "environment": "production",
    "policySource": "project:prod-support",
    "eventExportMode": "metadata_only"
  },
  "evidence": {
    "auditChain": { "recordCount": 42, "verified": true },
    "runtimeEvents": { "eventCount": 168, "contentFree": true },
    "controls": [
      { "type": "policy_pack", "id": "support", "status": "pass" },
      { "type": "eval_suite", "id": "support-regression", "status": "pass" },
      { "type": "benchmark", "id": "inspector-overhead", "status": "pass" }
    ]
  },
  "bundleHash": "sha256:..."
}
```

`bundleHash` is the SHA-256 hash of the canonical bundle with the `bundleHash`
field excluded. Any edit to the release identity, runtime metadata, evidence,
privacy declaration, or document pointers changes the computed hash.

## Residency Period Reports

An optional `evidence.residencyPeriod` summary reports decisions in a UTC
half-open interval: `periodStart` is included and `periodEnd` is excluded. The
summary counts calls with residency metadata, all residency decisions by
`allow`, `deny`, and `would_block` outcome, and totals by observed endpoint
region and jurisdiction. It contains region metadata and counts only; request,
response, and provider content are never included.

The companion `evidence.auditChain` fields (`recordCount`, `headHash`,
`tailHash`, and `verified`) describe the complete source chain. SDK builders
verify that complete chain before selecting records in the requested period, so
the period filter cannot hide a broken predecessor link. Verification checks
the report's canonical shape, metadata-only boundary, and bundle integrity hash.
It does not cryptographically sign the report.

The shared vector at
[`test-vectors/trust/residency-period-report.json`](../test-vectors/trust/residency-period-report.json)
pins the period summary across Python, JavaScript, and Java.

## Threat Model

The trust package is designed to answer four production-review questions:

| Question | Evidence |
|---|---|
| Did the runtime produce tamper-evident records? | `evidence.auditChain.verified` and head/tail hashes |
| Were exported events content-safe? | `privacy.contentMode`, `containsRawContent`, `redactedFields`, and `runtimeEvents.contentFree` |
| Which controls were included in this release? | `evidence.controls` entries for policy packs, eval suites, benchmarks, control-plane rollout, and release gates |
| Which docs explain the deployment posture? | `documents` pointers to threat model, reference architecture, and runbook sections |

The package does not prove that the application was configured correctly at
all times. It proves that a specific release review artifact has a consistent
metadata-only evidence set and an integrity hash.

## Privacy Boundary

Trust bundles reject content-bearing keys such as `messages`, `content`, `diff`,
`rawPrompt`, `rawResponse`, `inputText`, and `outputText`. Store raw content in
separate, access-controlled debugging systems only when your organization has
explicitly approved that workflow.

Recommended production default:

1. Keep runtime exporters in metadata mode.
2. Keep audit records hash-only.
3. Attach only hashes or paths for policy packs, eval reports, benchmark
   output, architecture docs, and release gates.
4. Verify the bundle before attaching it to a release, change request, or audit
   package.

## Reference Architecture

```text
Application
  -> Gavio Gateway
    -> PII / policy / budget / tool / eval controls
    -> metadata-only audit records and runtime events
      -> JSONL, OTel, or self-hosted control plane storage
        -> Production Trust Bundle
          -> release review, compliance evidence, incident review
```

The trust bundle sits above the runtime. It summarizes evidence that already
exists in audit chains, runtime event exports, control-plane snapshots, and
documentation.

## SDK Helpers

Python:

```python
from gavio import build_production_trust_bundle, verify_production_trust_bundle

bundle = build_production_trust_bundle(
    bundle_id="trust-prod-support-2026-07-12",
    generated_at="2026-07-12T12:00:00Z",
    release={"version": "4.0.0", "tag": "v4.0.0"},
    runtime={
        "environment": "production",
        "policySource": "project:prod-support",
        "eventExportMode": "metadata_only",
    },
    audit_records=audit_records,
)

assert verify_production_trust_bundle(bundle).valid
```

JavaScript:

```ts
import { buildProductionTrustBundle, verifyProductionTrustBundle } from 'gavio'

const bundle = buildProductionTrustBundle({
  bundleId: 'trust-prod-support-2026-07-12',
  generatedAt: '2026-07-12T12:00:00Z',
  release: { version: '4.0.0', tag: 'v4.0.0' },
  runtime: {
    environment: 'production',
    policySource: 'project:prod-support',
    eventExportMode: 'metadata_only',
  },
  auditRecords,
})

console.log(verifyProductionTrustBundle(bundle).valid)
```

Java:

```java
Map<String, Object> bundle = ProductionTrust.builder("trust-prod-support-2026-07-12")
    .generatedAt("2026-07-12T12:00:00Z")
    .release("4.0.0", "v4.0.0", commit)
    .runtime("production", "project:prod-support", true, "metadata_only")
    .auditChain(recordCount, chainOk, headHash, tailHash)
    .build();

ProductionTrustVerification result = ProductionTrust.verify(bundle);
```

To build a period report, provide the full ordered audit chain and UTC
boundaries. Python and JavaScript helpers return a Production Trust Bundle;
Java's audit module helper accepts a configured `ProductionTrust.Builder`:

```python
from gavio import build_residency_evidence_report, verify_production_trust_bundle

report = build_residency_evidence_report(
    bundle_id="residency-prod-2026-07-12",
    period_start="2026-07-12T00:00:00Z",
    period_end="2026-07-13T00:00:00Z",
    generated_at="2026-07-13T01:00:00Z",
    release={"version": "4.0.0"},
    runtime={"environment": "production", "policySource": "project:prod", "eventExportMode": "metadata_only"},
    audit_records=audit_records,
)
assert verify_production_trust_bundle(report).valid
```

```ts
import { buildResidencyEvidenceReport, verifyProductionTrustBundle } from 'gavio'

const report = buildResidencyEvidenceReport({
  bundleId: 'residency-prod-2026-07-12',
  periodStart: '2026-07-12T00:00:00Z',
  periodEnd: '2026-07-13T00:00:00Z',
  generatedAt: '2026-07-13T01:00:00Z',
  release: { version: '4.0.0' },
  runtime: { environment: 'production', policySource: 'project:prod', eventExportMode: 'metadata_only' },
  auditRecords,
})
console.log(verifyProductionTrustBundle(report).valid)
```

```java
Map<String, Object> report = ResidencyEvidenceReport.build(
    ProductionTrust.builder("residency-prod-2026-07-12")
        .generatedAt("2026-07-13T01:00:00Z")
        .release("4.0.0", "v4.0.0", commit)
        .runtime("production", "project:prod", true, "metadata_only"),
    auditRecords,
    "2026-07-12T00:00:00Z",
    "2026-07-13T00:00:00Z");
System.out.println(ProductionTrust.verify(report).valid());
```

Runnable examples live in
[`examples/python/14-production-trust`](../examples/python/14-production-trust/),
[`examples/javascript/14-production-trust`](../examples/javascript/14-production-trust/),
and [`examples/java/14-production-trust`](../examples/java/14-production-trust/).
See also the cross-SDK
[`residency evidence report example`](../examples/python/33-residency-evidence-report/).
