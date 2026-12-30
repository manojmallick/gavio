# Gavio documentation

Start here, then dive into the language you use.

## Core

- [Getting started](./getting-started.md) — 5-minute quickstart in all three languages
- [Architecture](./architecture.md) — request lifecycle, interceptor chain, data model
- [Interceptors](./interceptors.md) — every built-in + writing your own
- [Inspector](./inspector.md) — dev-time visualizer: live traces, waterfalls, PII diffs; v0.7.0 adds agent DAGs, replay, and the read-only dashboard
- [Cost reconciliation](./inspector.md#attempt-level-cost-reconciliation) — exact modeled pricing, attempt IDs, event-window coverage, and evidence limits
- [Cost attribution report](../spec/CostAttributionReport.schema.json) — persisted runtime-event JSONL grouping, explicit unassigned coverage, and exact currency totals
- [Strict budget reservations](./architecture.md#strict-budget-reservation-stores) — exact per-attempt upper-bound admission, settlement, local journal limits, and shared PostgreSQL storage
- [PostgreSQL strict-budget setup](./postgres-strict-budget.md) — migration, pool injection, failure behavior, and operational limits
- [Tool comparison](./tool-comparison.md) — dated, equal-weight comparison across ten runtime, evaluation, cost, and evidence dimensions, with score-profile similarity and uniqueness indexes
- [v4.0 release plan](./release-v4.0.md) — feature readiness, open evidence gates, package preparation, and the v4.0.0 tag sequence
- [Runtime events](./runtime-events.md) — metadata-safe runtime event/export contract, JSONL exporter, and OTel span bridge
- [Prompt Registry + Evals](./prompt-registry-evals.md) — signed prompt manifests, semver templates, metadata-safe eval reports, CI gates, prompt/eval links, and release bundles
- [Platform Workflow Release](./platform-workflow-release.md) — unified prompt, eval, policy, trust, and runtime-profile release artifacts
- [Self-hosted Control Plane](./control-plane.md) — local admin UI, project, key, policy, budget, audit search, workflow release, enterprise admin, and config snapshot APIs
- [Production Trust Package](./trust-package.md) — metadata-only release evidence bundles and verification
- [Compliance Control Catalogue](./compliance-catalogue.md) — scoped EU legal-article evidence mappings and cross-SDK integrity verification
- [Compliance Evidence Export](./compliance-evidence-export.md) — verifiable per-framework evidence indexes for exact UTC periods
- [Compliance Gap Report](./compliance-gap-report.md) — per-article evidence statuses and gaps from a Platform Runtime Profile, without an aggregate score
- [DORA Provider Register](./dora-provider-register.md) — B_05.01 input rows backed by observed provider-call runtime events
- [Integrations](./integrations.md) — how Gavio fits beside gateways, observability, and eval tools
- [Platform Runtime Profile](./platform-runtime.md) — metadata-only readiness score and production posture gaps
- [Command-line tools](./cli.md) — `gavio inspect`, `cost report`, `events convert`, `policy`, `eval run`, `workflow release`, and compliance export tools with tested examples
- [Configuration](./configuration.md) — provider keys, Inspector settings, cache directory, audit and event output
- [Troubleshooting](./troubleshooting.md) — fixes for common setup, Inspector and CLI problems
- [Stability](./stability.md) — API stability, LTS policy, and stable release gate
- [Roadmap](./roadmap.md) — v3.2 → v5.0 release train, feature IDs, and exit gates
- [Learning Resources](./learning-resources.md) — external resources for staying current on developer news and tooling

## Per-package guides

- [Python](./packages/python.md) — `gavio` on PyPI
- [JavaScript / TypeScript](./packages/javascript.md) — `gavio` on npm
- [Java](./packages/java.md) — `io.github.manojmallick:gavio-*` on Maven Central

## Reference

- [`spec/`](../spec/) — canonical JSON Schema data model
- [`test-vectors/`](../test-vectors/) — shared cross-SDK conformance cases
- [Runtime event schema](../spec/GavioRuntimeEvent.schema.json) — public export envelope
- [OTel span schema](../spec/GavioOtelSpan.schema.json) — OpenTelemetry-style span JSON emitted from runtime events
- [Prompt template schema](../spec/PromptTemplate.schema.json) — versioned chat template contract
- [Eval report schema](../spec/EvalReport.schema.json) — metadata-safe eval report contract
- [Control-plane runtime config schema](../spec/ControlPlaneRuntimeConfig.schema.json) — SDK config fetched from the self-hosted control plane
- [Control-plane event schema](../spec/ControlPlaneEvent.schema.json) — metadata-only runtime events accepted by the self-hosted control plane
- [Enterprise admin control schema](../spec/EnterpriseAdminControl.schema.json) — scoped admin keys, rollout approvals, audit export, and retention controls
- [Production trust bundle schema](../spec/ProductionTrustBundle.schema.json) — metadata-only release evidence bundle contract
- [Compliance evidence export schema](../spec/ComplianceEvidenceExport.schema.json) — framework/period evidence index with embedded catalogue and Trust Bundle
- [Compliance gap report schema](../spec/ComplianceGapReport.schema.json) — self-contained per-article evidence statuses and gaps from a Platform Runtime Profile
- [Platform runtime profile schema](../spec/PlatformRuntimeProfile.schema.json) — metadata-only readiness profile contract
- [Pricing assessment schema](../spec/PricingAssessment.schema.json) — exact modeled usage valuation and explicit unknown/ambiguous states
- [Cost reconciliation schema](../spec/CostReconciliationReport.schema.json) — task-scoped, attempt-level modeled cost report
- [OTel mapping](./otel-mapping.md) — InspectorEvent → OpenTelemetry spans · [Grafana dashboard](./grafana/gavio-dashboard.json)
- [CHANGELOG](../CHANGELOG.md) — release history + feature IDs
- [Examples](../examples/) — runnable Python, JavaScript, and Java projects, including v4 cost evidence, v4.1.0 persisted attribution, Bedrock, Mistral, incremental streaming judges, strict reservations, shared journals, and progress-aware loop governance
- [RELEASING](../RELEASING.md) — how releases are cut
- [CONTRIBUTING](../CONTRIBUTING.md) — contribution guide
