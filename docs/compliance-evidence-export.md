# Compliance Evidence Export

Feature ID: `F-COMP-02`

The export combines the complete, verified [EU Compliance Control Catalogue](./compliance-catalogue.md)
and a complete metadata-only Production Trust Bundle into one review file. It selects one
framework and one exact half-open UTC period (`[periodStart, periodEnd)`) from the Trust
Bundle's `evidence.residencyPeriod` summary. The selected `controls` array preserves the
catalogue's order and is exactly the framework-filtered subset; the complete catalogue is
also embedded so reviewers retain the original mapping and scope notes.

The export is an evidence index. It does not score controls, declare compliance, or replace
external evidence named by a catalogue mapping. The `integrity.value` field is an unkeyed
SHA-256 tamper-evidence digest, not a publisher signature. The source Trust Bundle's
`bundleHash` has the same limitation.

## Python CLI

The catalogue and Trust Bundle are explicit inputs because the SDKs do not bundle a default
catalogue asset:

```bash
gavio compliance export \
  --framework GDPR \
  --period 2026-07-12T00:00:00Z/2026-07-13T00:00:00Z \
  --catalogue test-vectors/compliance/control-catalogue.json \
  --trust-bundle test-vectors/trust/residency-period-report.json \
  --output compliance-evidence.json \
  --pretty

gavio compliance verify compliance-evidence.json
```

The period must exactly match the `residencyPeriod` values in the source Trust Bundle.
`--generated-at` can provide an explicit UTC timestamp; otherwise the CLI uses the current
UTC time. Without `--output`, the export JSON is printed to stdout. Export and verification
return a non-zero status for invalid source documents, mismatched periods, tampering, or an
invalid export shape.

## SDK APIs

- Python: `build_compliance_evidence_export` and `verify_compliance_evidence_export`
- JavaScript: `buildComplianceEvidenceExport` and `verifyComplianceEvidenceExport`
- Java: `ComplianceEvidenceExport.build` and `ComplianceEvidenceExport.verify`

Each builder verifies the source catalogue and Trust Bundle before it creates an export.
Each verifier rechecks both nested documents, the period, the exact control subset, and the
export digest. The canonical export digest uses the shared cross-SDK canonical JSON rules.

The export contract is defined in
[`spec/ComplianceEvidenceExport.schema.json`](../spec/ComplianceEvidenceExport.schema.json)
and pinned by [`test-vectors/compliance/evidence-export.json`](../test-vectors/compliance/evidence-export.json).
Runnable parity examples are [Python](../examples/python/35-compliance-evidence-export/),
[JavaScript](../examples/javascript/35-compliance-evidence-export/), and
[Java](../examples/java/35-compliance-evidence-export/).
