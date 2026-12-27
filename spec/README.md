# Gavio Specification — Canonical Data Model

These JSON Schemas (Draft 2020-12) are the **single source of truth** for
Gavio's data model. Every SDK — Python, Java, JavaScript — implements types that
serialise to shapes valid against these schemas.

| Schema | Describes |
|---|---|
| [`GavioRequest.schema.json`](./GavioRequest.schema.json) | The provider-agnostic request |
| [`GavioResponse.schema.json`](./GavioResponse.schema.json) | The enriched response |
| [`AuditRecord.schema.json`](./AuditRecord.schema.json) | Per-request audit entry with content hashes and metadata-only governance outcomes |
| [`ClassifierJudgeAudit.schema.json`](./ClassifierJudgeAudit.schema.json) | Metadata-only classifier verdict embedded in a hash-chained audit record |
| [`EvalJudgeEvidence.schema.json`](./EvalJudgeEvidence.schema.json) | Recorded-fixture agreement and cost evidence for v3.3 judge tiers |
| [`GavioRuntimeEvent.schema.json`](./GavioRuntimeEvent.schema.json) | The public runtime event/export envelope |
| [`GavioOtelSpan.schema.json`](./GavioOtelSpan.schema.json) | OpenTelemetry-style span JSON produced from runtime events |
| [`PromptTemplate.schema.json`](./PromptTemplate.schema.json) | Versioned prompt template registered in the Prompt Registry |
| [`PromptManifest.schema.json`](./PromptManifest.schema.json) | Signed file-backed Prompt Registry manifest with semver template versions |
| [`EvalReport.schema.json`](./EvalReport.schema.json) | Metadata-safe Prompt Registry eval report |
| [`ClassifierJudge.schema.json`](./ClassifierJudge.schema.json) | Versioned classifier judge request, response, policy, and metadata-only result |
| [`ClassifierJudgeVectors.schema.json`](./ClassifierJudgeVectors.schema.json) | Shared cross-SDK classifier confidence and fallback fixtures |
| [`ClassifierJudgeBatchResponse.schema.json`](./ClassifierJudgeBatchResponse.schema.json) | Versioned classifier batch response mapped to case IDs |
| [`ClassifierJudgeBatchVectors.schema.json`](./ClassifierJudgeBatchVectors.schema.json) | Shared cross-SDK batch classifier response mapping fixtures |
| [`ClassifierJudgeCacheKey.schema.json`](./ClassifierJudgeCacheKey.schema.json) | Versioned preimage for opaque SHA-256 classifier judge cache keys |
| [`ClassifierJudgeCacheKeyVectors.schema.json`](./ClassifierJudgeCacheKeyVectors.schema.json) | Shared cross-SDK fixtures for stable cache key generation |
| [`ClassifierRubric.schema.json`](./ClassifierRubric.schema.json) | Versioned classifier rubric, labeled calibration set, and metadata-only calibration report |
| [`ClassifierRubricCalibrationVectors.schema.json`](./ClassifierRubricCalibrationVectors.schema.json) | Shared cross-SDK calibration vectors, including a known-bad answer incorrectly labeled `pass` |
| [`CriteriaJudge.schema.json`](./CriteriaJudge.schema.json) | Versioned criteria judge request, response, policy, and per-criterion result |
| [`CriteriaJudgeVectors.schema.json`](./CriteriaJudgeVectors.schema.json) | Shared cross-SDK criteria verdict, validation, fallback, and privacy fixtures |
| [`PairwiseJudge.schema.json`](./PairwiseJudge.schema.json) | Pairwise prompt comparison policy, randomized request, preference, and metadata-only result |
| [`PairwiseJudgeVectors.schema.json`](./PairwiseJudgeVectors.schema.json) | Shared cross-SDK candidate/baseline winner mapping fixtures |
| [`ToolDefinition.schema.json`](./ToolDefinition.schema.json) | Tool Runtime v2 registry entry with schemas, permissions, risk, and MCP metadata |
| [`ToolPermission.schema.json`](./ToolPermission.schema.json) | Tool Runtime v2 permission scope |
| [`ToolCallRecord.schema.json`](./ToolCallRecord.schema.json) | Tool Runtime v2 observed tool-call input/output record |
| [`ToolApproval.schema.json`](./ToolApproval.schema.json) | Tool Runtime v2 approval record |
| [`ToolCall.schema.json`](./ToolCall.schema.json) | Normalised model-requested tool call (F-ADP-03): `id`, `name`, parsed `arguments`; the unit behind `GavioResponse.toolCalls` and assistant `message.toolCalls` |
| [`ToolResult.schema.json`](./ToolResult.schema.json) | Normalised tool outcome (F-ADP-03): `toolCallId`, `content`, optional `isError`; carried as a `role: "tool"` message |
| [`PolicyPackManifest.schema.json`](./PolicyPackManifest.schema.json) | Signed domain Policy Pack catalog manifest |
| [`PolicyRule.schema.json`](./PolicyRule.schema.json) | One detector/rule entry inside a Policy Pack manifest |
| [`PolicyPackSignature.schema.json`](./PolicyPackSignature.schema.json) | Deterministic Policy Pack manifest signature metadata |
| [`ComplianceControlCatalogue.schema.json`](./ComplianceControlCatalogue.schema.json) | Versioned EU compliance evidence mappings with a canonical SHA-256 integrity digest; the digest is not a private-key signature |
| [`ComplianceEvidenceExport.schema.json`](./ComplianceEvidenceExport.schema.json) | Self-contained framework/period evidence index embedding a control catalogue and Production Trust Bundle |
| [`ComplianceGapReport.schema.json`](./ComplianceGapReport.schema.json) | Self-contained per-article evidence statuses and gaps derived from a Platform Runtime Profile, without an aggregate compliance score |
| [`DoraProviderRegister.schema.json`](./DoraProviderRegister.schema.json) | Operator-supplied DORA provider identity and annual-cost register with canonical SHA-256 integrity |
| [`DoraProviderRegisterExport.schema.json`](./DoraProviderRegisterExport.schema.json) | Observed provider rows for DORA B_05.01 with per-call route evidence and canonical SHA-256 integrity |
| [`ControlPlaneRuntimeConfig.schema.json`](./ControlPlaneRuntimeConfig.schema.json) | Runtime config fetched by SDKs from the optional self-hosted control plane |
| [`ControlPlaneEvent.schema.json`](./ControlPlaneEvent.schema.json) | Metadata-only audit/event records searchable by trace, tenant, feature, provider, model, risk, and time |
| [`EnterpriseAdminControl.schema.json`](./EnterpriseAdminControl.schema.json) | Enterprise Admin v2 control document: identity providers, scoped admin keys, rollout approvals, audit export, and retention policies |
| [`ProductionTrustBundle.schema.json`](./ProductionTrustBundle.schema.json) | Metadata-only production release evidence bundle with audit-chain, runtime-event, control, document, and period-bounded residency evidence |
| [`IntegrationRecipe.schema.json`](./IntegrationRecipe.schema.json) | Ecosystem integration compatibility recipe with role boundaries, supported Gavio surfaces, docs path, and example path |
| [`IntegrationAdapterPayload.schema.json`](./IntegrationAdapterPayload.schema.json) | Dependency-light ecosystem adapter payload envelope for gateway, eval, observability, and framework tools |
| [`PlatformRuntimeProfile.schema.json`](./PlatformRuntimeProfile.schema.json) | Metadata-only platform-grade runtime profile with enabled surfaces, evidence, readiness score, and deterministic gaps |
| [`PlatformWorkflowRelease.schema.json`](./PlatformWorkflowRelease.schema.json) | Metadata-only platform workflow release artifact (prompts, evals, policy packs, trust, runtime profile) with the canonical-JSON `workflowHash`, plus the input manifest shape |
| [`BudgetPolicy.schema.json`](./BudgetPolicy.schema.json) | Cost Governance v2 scoped budget policy, including per-agent root-task budgets (`task_agent`, F-AGT-02) |
| [`BudgetDecision.schema.json`](./BudgetDecision.schema.json) | Cost Governance v2 allow/warn/block/fallback decision |
| [`CostReport.schema.json`](./CostReport.schema.json) | Cost Governance v2 spend, overhead, savings, and budget report |
| [`LoopGuardPolicy.schema.json`](./LoopGuardPolicy.schema.json) | Loop guard limits for one root run (F-REL-09): max steps, cost, wall time and repeated tool calls, and what happens on a breach |
| [`LoopGuardDecision.schema.json`](./LoopGuardDecision.schema.json) | Loop guard verdict on one provider call (F-REL-09): allow, stop, fallback or dry_run, explicit blocked status, run counts, and optional progress metadata |
| [`TaskRecord.schema.json`](./TaskRecord.schema.json) | Content-free aggregation of every call under one root run (F-AGT-01): cost, tokens, latency, tools, retries, and outcome |
| [`AgentOperation.schema.json`](./AgentOperation.schema.json) | Content-free app-side tool, memory, or approval operation in an Inspector root-run flow |
| [`InspectorEvent.schema.json`](./InspectorEvent.schema.json) | One span event emitted by the gateway's InspectorBus; events sharing a `traceId` assemble into a trace. Content-bearing fields exist only in `full` or `redacted` capture modes |
| [`PricingAssessment.schema.json`](./PricingAssessment.schema.json) | Exact modeled usage assessment with explicit pricing status, currency, requested and resolved model, rate-card digest and provenance, effective window, component rates, and cache-token breakdown |
| [`CostReconciliationReport.schema.json`](./CostReconciliationReport.schema.json) | Task-scoped attempt totals over a supplied event window, with per-attempt model/rate-card evidence and explicit modeled-cost limitations |
| [`CostAttributionReport.schema.json`](./CostAttributionReport.schema.json) | Versioned grouped cost attribution report over persisted runtime-event JSONL, with request and attempt coverage, modeled totals, unknown usage, replay/conflict counts, retries, refusals, and cache hits |
| [`PiiMatch.schema.json`](./PiiMatch.schema.json) | A single detected PII entity |
| [`InterceptorResult.schema.json`](./InterceptorResult.schema.json) | One interceptor's observable outcome |

## Field naming

The wire format is **camelCase** (`agentId`, `parentTraceId`, `costUsd`), which
the Java and JavaScript SDKs use natively. The Python SDK exposes the same
fields in **snake_case** (`agent_id`, `parent_trace_id`, `cost_usd`) per PEP 8;
they map 1:1.

## Tool calling (F-ADP-03)

`GavioRequest` gains optional `tools` (an array of [`ToolDefinition`](./ToolDefinition.schema.json))
and `toolChoice`; `GavioResponse` gains optional `toolCalls` and `finishReason`;
`AuditRecord` gains optional `toolCalls`. Every member is optional, so documents
written before F-ADP-03 stay valid.

- **Messages.** An assistant turn that calls tools is
  `{"role": "assistant", "content": "", "toolCalls": [ToolCall, ...]}` — `content` stays a
  string (empty when the model only called tools). A tool result is
  `{"role": "tool", "toolCallId": "...", "content": "..."}` with optional `name` and
  `isError`. Python spells these keys `tool_calls`, `tool_call_id`, `is_error`.
- **`toolChoice`.** `"auto" | "none" | "required" | {"name": "<tool>"}`. Ignored when
  `tools` is empty. Ollama's `/api/chat` has no tool-choice parameter, so its adapter
  rejects anything other than `auto`.
- **Call ids.** Provider ids are kept verbatim. Gemini and Ollama send none, so the adapter
  synthesises `call_<index>_<name>` (zero-based position in the response), which is stable
  across SDKs and replays.
- **Arguments.** `ToolCall.arguments` is always a JSON object. OpenAI sends a JSON string:
  adapters parse it on the way in and re-serialise it compactly (insertion order, no
  whitespace) on the way out. Unparseable or non-object arguments are a provider error.
- **Arguments hash.** Lowercase hex SHA-256 of the canonical JSON of `arguments` (keys
  sorted at every depth, no whitespace, UTF-8, non-ASCII not escaped). Audit records store
  this hash and the tool name — never the arguments. Use integers and strings in
  arguments that you intend to hash: float formatting differs across languages.
- **Privacy.** PII and secret scanning covers tool-call argument string values and
  tool-role message content, before the provider payload is built. In `REDACT` mode,
  placeholders are restored in `GavioResponse.toolCalls[*].arguments` like in `content`.

## MCP governance (F-TOOL-09)

`McpGovernanceInterceptor` reads the `mcp.server` field on a tool definition. It
filters MCP tools from servers outside its configured allow-list before the
provider call, redacts PII and secrets in MCP tool-call arguments and results,
and rejects ambiguous names or calls to missing/unlisted servers. The
interceptor does not execute MCP tools; the application dispatches the returned
governed arguments. MCP argument redactions use `[MCP_REDACTED:<ENTITY_TYPE>]`
markers and are not restored by `PiiGuard`.

When present, `AuditRecord.mcpCalls` (Python/Java binding:
`mcp_calls`) contains the server and tool, call/result direction, allow/deny/
redact action, and detected entity types. It never contains raw arguments or
results and is omitted when empty, preserving older audit hash-chain inputs.

## Loop guard (F-REL-09)

A loop guard stops a runaway agent: it keeps a small state per **root run** and, before every
provider call, compares that state with a [`LoopGuardPolicy`](./LoopGuardPolicy.schema.json).
The verdict is a [`LoopGuardDecision`](./LoopGuardDecision.schema.json); it is also recorded on the
audit record (`AuditRecord.loopGuard`, omitted when no guard is installed).

- **Root run id.** The key every call is counted under, resolved per request in this order:
  `metadata.runId` (Python also accepts `metadata.run_id`) when it is a non-empty string; else the
  root of the `parentTraceId` chain; else the request's own `traceId`. The chain root comes from a
  bounded least-recently-used map of `traceId -> root run id` (default capacity 10,000): resolving
  a request reads its parent's entry (refreshing it) and stores its own, evicting the least
  recently used entry beyond the capacity. A `parentTraceId` the map does not know — evicted, or
  from another process — is treated as the root itself, so pass `metadata.runId` when a run spans
  processes or outlives the map. Calls that carry neither a run id nor a parent are separate
  runs: an agent loop must pass one of them.
- **State.** Per run: the number of provider calls made (`steps`), their recorded cost, the time of
  the first call, and for every tool call the responses asked for a count by
  `(name, argumentsHash)` in first-seen order — the hash is `ToolCall.arguments_hash` from
  F-ADP-03, so repeats are detected without keeping the arguments. A call the guard lets
  through (allow, fallback or dry_run) counts as a step as soon as it starts — so a loop of calls
  that fail at the provider still reaches `maxSteps` — and when it finishes the run adds the
  response's cost and one count per tool call in the response (a parallel response asking for
  the same call twice counts twice). A refused (`stop`) call changes nothing. Run state is
  bounded and idle-expiring like the root-run map (default 10,000 runs, one hour idle). The
  optional `metadata.loopGuardProgressCounter` is a caller-declared non-negative safe integer.
  The first value establishes a baseline. Only a strictly greater value advances the signal and
  clears repeated-tool-call counts. Equal or lower values do not clear them. Step and cost totals
  are preserved.
- **Evaluation** (pure; vectors in `test-vectors/loop-guard/`). A limit is reached when
  `steps >= maxSteps`, `costUsd >= maxCostUsd`, `elapsedSeconds >= maxWallTimeSeconds`, or any
  counted tool call has `count >= maxRepeatedToolCalls` (cost and elapsed time are compared after
  rounding to 8 decimal places); a null limit is never reached. `breaches`
  lists every limit reached in the order `max_steps`, `max_cost`, `max_wall_time`,
  `repeated_tool_call`, and `breached` is the first. `blocked` is true only when the call will
  not be dispatched, so a recorded dry-run breach has `blocked: false`. With no breach the action is `allow`;
  otherwise it is the policy's `action` (`stop` refuses the call and raises, `fallback` lets it
  through on `fallbackModel`, `dry_run` records the breach and changes nothing). The decision's
  `costUsd` and `elapsedSeconds` are the rounded values. An invalid policy is a configuration error:
  `maxSteps` below 1, `maxRepeatedToolCalls` below 2, a negative `maxCostUsd`, a
  `maxWallTimeSeconds` that is not positive, an unknown `action`, or `fallback` without a
  `fallbackModel`.
- **Progress evidence.** Optional `metadata.loopGuardPriorAttemptRef` must be a non-empty opaque
  string and is copied into the decision for correlation. `progressCounter`, `progressAdvanced`,
  `priorAttemptRef` and `blocked` are recorded with the decision. Gavio does not verify that a
  caller's counter represents real task progress. A caller that reports progress incorrectly can
  defer repeated-call intervention. The signal never clears step or cost limits.
- **Privacy and scope.** Decisions and the audit entry hold counts, a cost, a time and optional
  opaque references only — never prompts, responses or tool arguments. The loop guard observes
  provider-proposed tool calls. It does not execute tools or replace tool approval controls.

## Data residency (F-RES-01)

`GavioRequest.residency` is optional. Set it to `"eu"` for any declared EU-jurisdiction
endpoint, or to a non-empty list of endpoint identifiers or jurisdictions such as
`["eu-west-1"]`. Region identifiers and jurisdictions are normalized to lowercase. A request
without a selector keeps the existing routing behavior.

Every adapter that may route across endpoints must declare the complete endpoint set with
`with_endpoint_regions` (Python), `withEndpointRegions` (JavaScript), or
`RegionAwareAdapter.withEndpointRegions` (Java). Adapters without declarations are treated as
unknown for a scoped request and fail closed. All possible endpoints must match; this avoids
claiming a request is resident when an adapter can silently choose a different region.

Residency is checked before completion, embedding, streaming, and each fallback call. A
non-matching call is never sent, including in dry-run mode. Dry runs record `would_block` in
Inspector and audit metadata. Audit events contain only the selector, declared endpoint regions,
and `allow`, `deny`, or `would_block`; no prompt or response content is copied. The event array is
omitted when residency was not requested so older audit hash-chain inputs remain stable. Shared
matching cases are in [`../test-vectors/residency/residency.json`](../test-vectors/residency/residency.json).

## Task records (F-AGT-01)

`TaskRecord` aggregates per-call Inspector summaries by a resolved `rootRunId`.
Resolution uses a non-empty `metadata.runId`/`run_id`, then the known parent
trace chain, then the call's own `traceId`. If a persisted legacy child points
to a parent absent from the file, the parent id is used as the group id. Shared
inputs and expected records live in `test-vectors/task-record/task-record.json`.

`outcome` is `running` if any call is open; otherwise it is `partial_error` for
a mix of `ok` and failed/blocked calls, `error` when all calls failed and at
least one errored, `blocked` when all failures were blocked, and `ok` when all
calls succeeded. Token, cost, and latency values sum per-call records. Latency
is total call work and may exceed wall-clock duration for parallel agents.
Tool names and counts are retained; arguments, prompt text, response content,
and error messages are not. AuditRecord task fields are optional to keep old
JSONL readable and old hash-chain content stable.

## Cross-SDK conformance

Behavioural parity (not just shape) is enforced by the shared cases in
[`../test-vectors/`](../test-vectors/), which every SDK loads and runs in its own
test suite. A change to detection logic, checksums, or redaction that breaks one
SDK breaks its test-vector run.

## Versioning

Schemas are versioned in the `$id` (`.v1.json`). The `AuditRecord.schemaVersion`
field (`"1.0"`) is embedded in every record so consumers can migrate.
