# Compliance Gap Report

Feature ID: `F-COMP-03`

The report combines a verified [EU Compliance Control Catalogue](./compliance-catalogue.md)
and a verified [Platform Runtime Profile](./platform-runtime.md). It retains both complete
source documents and creates one row for every catalogue article, in catalogue order.

Each catalogue evidence artifact is matched to an explicit profile control with the same
`id`. The artifact carries the profile's `pass`, `warn`, `fail`, or `not_applicable` status.
If the profile has no matching control, the report uses `not_reported`. Warnings, failures,
and unreported artifacts appear in that article's `gaps` list. Passing and not-applicable
artifacts do not create gaps. The report preserves each article's legal reference,
applicability, description, limitations, and external evidence requirements.

The report has no aggregate compliance score. The embedded source profile retains its own
runtime-readiness fields, which are not converted into a compliance score. Artifact statuses
describe evidence reported by the supplied profile and do not determine legal compliance.
The report's canonical SHA-256 digest provides tamper evidence and is not a private-key
signature.

## Python CLI

```bash
gavio compliance gaps \
  --catalogue test-vectors/compliance/control-catalogue.json \
  --profile platform-runtime-profile.json \
  --output compliance-gaps.json \
  --generated-at 2026-07-14T00:00:00Z \
  --pretty

gavio compliance verify compliance-gaps.json
```

`--generated-at` accepts an ISO 8601 UTC timestamp ending in `Z`. When omitted, the CLI
uses the current UTC time. Without `--output`, the report JSON is written to stdout. The
output path cannot overwrite either input. `gavio compliance verify` recognizes both the
F-COMP-02 evidence export and the F-COMP-03 gap report. Invalid sources, duplicated profile
control IDs, malformed controls, tampering, or an invalid report shape return a non-zero
status.

## SDK APIs

- Python: `build_compliance_gap_report`, `verify_compliance_gap_report`, and
  `compliance_gap_report_digest`
- JavaScript: `buildComplianceGapReport`, `verifyComplianceGapReport`, and
  `complianceGapReportDigest`
- Java: `ComplianceGapReport.build`, `ComplianceGapReport.verify`, and
  `ComplianceGapReport.digest`

The builders verify both inputs and reject duplicate profile control IDs. Verifiers
recompute the article rows from the embedded source documents before checking the digest.
The report schema and shared cross-SDK vector are
[`spec/ComplianceGapReport.schema.json`](../spec/ComplianceGapReport.schema.json) and
[`test-vectors/compliance/gap-report.json`](../test-vectors/compliance/gap-report.json).
Runnable examples are available for [Python](../examples/python/36-compliance-gap-report/),
[JavaScript](../examples/javascript/36-compliance-gap-report/), and
[Java](../examples/java/36-compliance-gap-report/).
