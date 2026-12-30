# Gavio roadmap: v3.2 → v5.0

Status — updated 2026-12-30 · v4.0.0 and v4.1.0 released · v4.2 implementation merged; G5d and six-participant usability evidence remain open; the v4.2 source boundary needs confirmation because v4.3 code is on main · G5h outside adoption evidence remains open · v4.3 implementation and tag-workflow verification merged in PRs #213–#221; a v4.3 tag run and PyPI Trusted Publisher setup remain open · nine inference paths in main · vLLM/TGI evidence remains limited to pinned CPU/model pairs · external Bedrock/Mistral live and billing evidence remains open · issue #119 schema/persistence decision remains open

This roadmap tracks Gavio from the released v3.3.0 line through the planned v5.0
platform. The release dates below are historical targets. Current release and
evidence status is shown in the release train.

**Strategy** lead on EU compliance evidence and verifiable trust,
stay strong on evaluation and agents, and cover the enterprise, hyperscaler,
and self-hosted providers teams need through maintained adapters and a tested
extension path.

## Release train

| Version | Theme | Current status | Headline outcome |
|---|---|---|---|
| `3.2` | Proof and polish | Released as `3.2.2`, adopter and outside-rerun evidence still open | Real integrations, loop guard, normalised tool calls, full SDK example parity |
| `3.3` | Semantic eval | Released as `3.3.0` on 2026-12-20 | Tiered LLM-judge eval inside the eval runner |
| `3.4` | Agents | Implementation merged, case study gate open, work carried into the direct v4.0 target | Task-level cost and success across multi-agent runs |
| `4.0` | EU Compliance Edition | Released as `4.0.0` to PyPI, npm, and Maven Central on 2026-12-25; supported-runtime CI passed and external evidence goals remain open | Data residency plus article-level DORA, NIS2, GDPR and AI Act evidence |
| `4.0.1` | Cost attribution diagnostics | PR #181 and Checkpoint A in PR #182 are merged; release remains on hold pending support-policy dates and the AuditRecord compatibility decision | Report incomplete audit group dimensions without changing persisted audit records |
| `4.1` | Provider coverage and routing | Released as `4.1.0` on 2026-12-28 under a scoped owner exception. PR #197 and PR #199 are merged, and exception PR #200 merged at `0471ace`. Tag-release and GitHub Packages workflows passed. Issue #119 remains open for its schema/persistence question | Nine inference paths are implemented. Pinned vLLM ARM64 and TGI x86_64 CPU smokes passed. PyPI, npmjs.com, and Maven Central versions are visible. PyPI/npm fresh installs and Maven dependency resolution passed. External Bedrock/Mistral live and billing evidence remains open. See the [release plan](./release-v4.1.md) |
| `4.2` | Ecosystem and shared governance | All five implementations are merged; G5d and six-participant G5g usability remain open; PR #228 synced JSONL audit mode must be in the candidate; confirm the v4.2 source boundary before release | Supported framework integrations, shared budget storage, and resilient MCP |
| `4.3` | Assurance and hardening | Feature implementation and tag-workflow verification are merged; a v4.3 tag run and one-time PyPI Trusted Publisher setup remain open | Multimodal PII, streaming policy enforcement, adaptive limits, and signed release evidence |
| `5.0` | Platform and community | Planned | Plugin SDK, outside maintainers, API freeze |

Feature IDs follow the `F-*` convention used in [`CHANGELOG.md`](../CHANGELOG.md). An ID is recorded there when its feature ships.

## Guiding principles

1. **Proof before breadth.** Every release has an adoption gate as well as a feature gate. If the adoption gate fails, the next release waits.
2. **Keep the design rules.** Zero mandatory dependencies, metadata-only audit, lockstep SDKs and shared test vectors (P1 to P8) apply to every new feature.
3. **Parity is part of done.** A feature is finished only when Python, JavaScript and Java all pass its test vectors and ship a runnable example. Parity means *library* parity: CLIs (`gavio eval run`, `gavio workflow release`, `gavio compliance export`) stay Python-only and are listed in the parity matrix.
4. **Compliance claims point to evidence.** Anything labelled DORA, NIS2, GDPR or AI Act links to a specific article and a generated artefact. Mapping evidence helps a compliance team assess its controls and does not by itself establish compliance.
5. **Measure in CI.** Overhead, judge accuracy and cost numbers are produced by CI jobs and copied into docs automatically.

**Order of work inside a feature:** `spec/` schema → shared `test-vectors/` →
Python reference → JavaScript → Java. A release is cut only when all three pass.

## Deliberately not building

| Not building | Reason |
|---|---|
| 100+ provider adapters | Gavio will maintain enterprise provider paths and let the v5.0 plugin SDK extend coverage |
| A hosted SaaS gateway | Breaks P6 (embeddable library) and the self-hosted compliance story |
| Its own agent framework | Gavio governs agents and integrates with existing frameworks |
| Vector database, fine-tuning, distillation | These areas sit outside runtime governance. Gavio can export redacted traces as training data |
| A general-purpose eval platform | Gavio's eval remains tied to CI gates and audit evidence |

## v3.2: Proof and polish

Credible to a stranger: real integrations, honest numbers, full SDK parity, and two runtime features developers feel on day one.

| ID | Feature | Done when |
|---|---|---|
| `F-DOC-10` | Docs truth sync: README tables, version map and benchmark numbers generated from `spec/`, an examples matrix and `benchmarks/latest.json` | A stale number fails CI |
| `F-DX-13` | Example parity: port the missing examples (04, 05, 15, 20 to 25) to the remaining SDKs, port the Python-only platform workflow release to JS and Java, add an example-matrix CI check | Every example runs in all three SDKs against the in-repo builds |
| `F-REL-09` | Loop guard interceptor keyed by root run with max steps, max cost, max wall time, and repeated tool-call detection. On breach it stops, falls back, or logs a dry run in the audit record | Shared vectors cover all four limits. The demo stops a runaway agent at 25 steps or a cost cap |
| `F-ADP-03` | Normalised `ToolCall` / `ToolResult` model in `spec/`. Adapters translate OpenAI, Anthropic, Gemini, and Azure formats both ways, including parallel calls. Tool arguments pass through PII and secret scanning | The same tool-calling code runs unchanged on four providers, with vectors per mapping |
| `F-TRUST-02` | Reproducible interceptor-chain overhead benchmark with fixed seeds and `benchmarks/latest.json` | An outside rerun is linked from the README |
| `F-DOC-11` | `ADOPTERS.md` listing real users and how they use Gavio | At least three named entries, each with a one-line use |

**Exit gate:** three adopters listed, one external benchmark rerun, parity CI green.

**Progress (2026-12-25).** v3.2 is released as v3.2.2 and v3.3 is released as v3.3.0. The v3.2 external evidence gate remains open for three verifiable adopters and an independent benchmark rerun. The v3.3 semantic-evaluation work and F-AGT-01 through F-AGT-04 shipped in v3.3.0. v3.4 implementation includes MCP governance merged in PR #155. Its external multi-agent TaskRecord case study remains open in [issue #156](https://github.com/manojmallick/gavio/issues/156). v4.0.0 shipped this implementation while keeping the open case-study evidence gate visible.

The v4.0.0 release includes the residency and compliance artefacts in this section, plus structured cost evidence, strict per-attempt budget reservations, and progress-aware loop governance. The new governance examples are `38` through `41` in the [example matrix](../examples/README.md). Release PR [#170](https://github.com/manojmallick/gavio/pull/170) is merged, the `v4.0.0` tag and GitHub Release are published, and the registry workflow passed. See the [release plan](./release-v4.0.md) for registry verification and evidence limits.

Current v4 evidence status is recorded here to keep feature completion distinct from release readiness:

- The 100-schedule mixed-SDK strict-budget interop check passed locally.
- The store-only G5d pilot ran 100 warmup pairs and 1,000 measured pairs in one process per SDK. It is one deployment choice, not the six-variant G5d protocol. Its journal-backed timings grow with journal size.
- The G5d protocol matrix and artifact validator are in place. The validator emits percentile summaries, restart-level stable-build comparisons, A/A noise classifications, and provisional target results. A Python file-journal scaling preflight is implemented with a checksummed, host/runtime/source-pinned budget. The six-variant process runner, cross-SDK adapters and scaling, and full release scoring remain open.
- PR #228 adds opt-in file sync to all three JSONL audit sinks. The v4.2 source snapshot must include this change and its tests before the G5d durable-audit variant can run.
- Independent 300-case evaluation, provider-bill reconciliation, the full six-variant G5d protocol, a six-participant usability study, the 120-label DEV privacy suite, and the independent savings study remain open evidence gates.
- The compliance mapping review and regulated-industry pilot remain open evidence goals. The release plan records the decision to proceed with v4.0.0 while those external goals stay visible.

The ten-category comparison gives the v4.0 plan a conditional equal-weight fit
of 3.4/5. Provider breadth and routing remain at 2/5, and ecosystem fit remains
at 3/5. Cost and budget governance stays at 3/5 until the file-journal scaling
pilot is followed by shared-store concurrency and the full benchmark protocol.
The v4.1 and v4.2 plan below targets at least 4/5 in every category. See the
[dated comparison](./tool-comparison.md).

The remaining v3.2 implementation slice is complete:
`F-DX-13` now has runnable Python, JavaScript and Java parity for examples 04, 05, 15, and 20–25.
The matrix and both README tables are checked together. `F-DOC-10` now generates the Inspector
settings and budget table from `benchmarks/inspector/spec.json`, checks that all three harnesses
match it, and fails CI when the generated docs drift. `F-ADP-03` and `F-REL-09` were already
shipped. The chain-overhead snapshot is refreshed from local 3.2.2 runs. An outside rerun is still
pending. `F-DOC-11` still needs three named, verifiable adopters. The v3.2 exit gate is not met
until those external evidence items are supplied and parity CI is green.

## v3.3: Semantic eval

Adds a `judge` case type to the eval runner so suites can check meaning and
criteria, not just exact output, while most cases stay cheap. A case moves to
the next tier only when the current one is unsure.

1. **Deterministic:** schema, regex, hash, length, cost and latency limits. Free.
2. **Classifier:** a fixed answer space with a confidence score.
3. **Criteria:** a cheap LLM checks a list of rubric points and explains each verdict.
4. **Frontier:** a strong model, only for disputes or a sampled share of cases.

| ID | Feature | Done when |
|---|---|---|
| `F-EVAL-06` | `JudgeAdapter` interface beside `ProviderAdapter`, reusing the fallback chain | Interface in `spec/`, vectors in three SDKs |
| `F-EVAL-07` | Classifier judge with confidence threshold and `escalate / fail / pass_with_flag` | Unavailable backend falls back without failing the run |
| `F-EVAL-08` | Criteria judge: per-rubric-point verdicts with short reasons | Per-criterion results appear in JSON and JUnit reports |
| `F-EVAL-09` | Pairwise judge comparing prompt version N with N-1, order randomised | Regression gates accept pairwise results |
| `F-EVAL-10` | Batch collector grouping classifier questions into one call | Cost and time per suite drop, with the result published |
| `F-EVAL-11` | Judge cache keyed by prompt, response and rubric version | Rerunning an unchanged suite makes zero judge calls |
| `F-EVAL-12` | Versioned rubrics with labelled calibration sets, including deliberately bad answers | A rubric that passes known-bad answers fails CI |
| `F-EVAL-13` | Judge audit: every verdict written to the hash-chained audit record as metadata only | Verdicts verify with the existing chain verifier |

**Exit gate evidence:** [recorded-fixture judge agreement and cost per 1,000 cases by tier](../benchmarks/eval-judge-evidence/latest.json), regenerated and uploaded by [the benchmarks workflow](../.github/workflows/benchmarks.yml). See the [audit wiring and evidence notes](classifier-judge-audit.md) and [fixture details](../benchmarks/eval-judge-evidence/README.md).

## v3.4: Agents and MCP governance

Answers the question teams ask about agents: did the whole task succeed, and what did it cost end to end?

> `F-AGT-01`–`F-AGT-04` shipped in v3.3.0, brought forward from this milestone. MCP governance (`F-TOOL-09`) was merged in PR #155. The external agent case study remains an open evidence goal. v4.0.0 shipped under the documented user-directed exception.

| ID | Feature | Done when |
|---|---|---|
| `F-AGT-01` | `TaskRecord` aggregating every call under one root run: cost, tokens, latency, tool calls, retries, outcome | Shipped in v3.3.0 |
| `F-AGT-02` | Per-agent budgets inside a task using Cost Governance v2 decisions | Shipped in v3.3.0 |
| `F-AGT-03` | Trajectory assertions (required, forbidden and ordered tools, max steps) checked against Tool Runtime replay records | Shipped in v3.3.0 |
| `F-AGT-04` | Optional judge on the final task result, linked to the task record | Shipped in v3.3.0 |
| `F-TOOL-09` | MCP governance with PII and secret scanning on MCP arguments and results, per-server allow-lists, and MCP calls in the audit chain | Merged in PR #155 and shipped in v4.0.0 |

**Open v3.4 evidence goal carried into v4.0.0:** one real multi-agent project running with task records published as a case study (tracked in [issue #156](https://github.com/manojmallick/gavio/issues/156)). The release does not claim that evidence exists.

## v4.0: EU Compliance Edition

Proves where data went and maps runtime evidence to specific regulatory
articles. Requests that cannot be routed in-region fail closed.

See the [v4.0.0 release plan](./release-v4.0.md) for release verification and
the remaining evidence gates.

| ID | Feature | Done when |
|---|---|---|
| `F-RES-01` | Data residency policy with request-level `residency: eu` or a region list. Adapters declare endpoint regions explicitly. No match fails closed or logs a dry run | An EU-tagged request never reaches a non-EU endpoint in vectors. The region is recorded in the audit record |
| `F-RES-02` | Integrity-checked per-period residency evidence report | The report verifies with the Trust Package verifier. Docs state that `bundleHash` is not a private-key signature |
| `F-COMP-01` | Versioned control catalogue with an integrity-verified canonical SHA-256 digest. It maps DORA Art. 28 to 30, GDPR Art. 5, 25, 30 and 32, EU AI Act Art. 12 and 13, and NIS2 Art. 21 | Each mapping names its legal source, applicability, evidence artefact, and limits. SDKs verify the shared vector |
| `F-COMP-02` | `gavio compliance export --framework <name> --period <UTC-start/UTC-end> --catalogue <path> --trust-bundle <path>` evidence index plus `gavio compliance verify <path>` | Each SDK verifies a shared export vector with the complete catalogue, complete metadata-only Trust Bundle, exact framework subset, matching residency period, and canonical digest. The CLI rejects invalid input |
| `F-COMP-03` | Python `gavio compliance gaps` plus matching Python, JavaScript, and Java APIs | Each SDK verifies the shared 10-article vector across all four frameworks. It covers pass, warn, fail, not-applicable, and unreported statuses. Gaps are per artifact and no aggregate compliance score is emitted |
| `F-COMP-04` | Machine-readable provider register as input to a DORA B_05.01 register of information, with Python CLI and matching APIs in all three SDKs | Shared vectors verify the register and export. Only observed provider keys appear in B_05.01 rows. Each `provider.call.start` event retains provider, model, attempt, trace, and event identifiers |

**Release decision:** the user directed v4.0.0 to proceed with the listed
external evidence goals still open. This is a documented exception to the
proof-before-breadth principle. The release notes and evidence plan preserve
the distinction between local software validation and independent evidence.

## v4.0.1: Cost attribution diagnostics

This is a narrow maintenance patch. The CLI warns when some or all records lack
the selected cost-report grouping value. The warning uses aggregate counts on
stderr, applies the report's `--since` filter, and leaves JSON output unchanged.
The audit schema and hash-chain inputs stay unchanged. The JSONL audit sink
does not persist `costDimensions` by default. The separate v4.1 B1 foundation
reads the existing runtime-event JSONL. Its eight P1 fixtures and 3×3 local
producer/consumer matrix pass and merged in PR #182. Issue #119 remains open
for the separate AuditRecord schema and persistence decision. See the
[scope and evidence record](./v4.0.1-v4.1-scope.md).

See the [v4.0.1 and v4.1 scope plan](./v4.0.1-v4.1-scope.md) for acceptance
criteria and version boundaries.

## v4.1: Provider coverage and routing

Adds maintained adapters for major cloud and self-hosted inference paths, then
routes requests with explicit policy and evidence. The original eight-path
target used a five-current-path baseline. The merged B2 inventory found six
maintained inference adapters across all three SDKs, plus Discovery Engine as a
separate search/grounding integration. OpenRouter was omitted from the original
count. PR #184 accepted the six-path B2 baseline. Bedrock merged in PR #186 as
the seventh path. Mistral F-ADP-06 merged in [PR #188](https://github.com/manojmallick/gavio/pull/188)
as the eighth path and closed issue #187. PR #197 merged the ninth path and
routing/failover implementation into `main`, with all 15 hosted checks passing.
Narrow live CPU smokes passed for vLLM v0.36.0 on ARM64 and TGI v3.3.7 on x86_64 with Qwen2.5-0.5B-Instruct. The exact model
revisions and run evidence are recorded in the
[provider capability matrix](./provider-matrix.md).
The merged routing implementation adds weighted selection, capability,
residency and estimate filtering, bounded transient retries, ordered fallback, and
process-local route circuits. Local shared-vector and fault-injection checks
and hosted CI pass. TGI's one pinned CPU/model smoke passed. External provider
evidence remains open under the scoped owner exception recorded in the release
plan. Candidate hosted checks passed. See the
[provider capability matrix](./provider-matrix.md).

The B1 cost attribution foundation has a passing local eight-fixture 3×3
producer/consumer matrix and merged in PR #182. Issue #119 remains open for the
separate AuditRecord persistence and schema decision. See the
[v4.0.1/v4.1 scope and evidence](./v4.0.1-v4.1-scope.md) for results and
limits.

| ID | Feature | Done when |
|---|---|---|
| `F-ADP-04` | AWS Bedrock Converse adapter with request-aware region policy | Shared local vectors pass in all three SDKs; direct EU Region and geographic profile policies pass; global and unclassified profiles fail closed. No live AWS or billing evidence is implied |
| `F-ADP-06` | Mistral La Plateforme adapter | Shared vectors cover native chat, text streaming, function calls, errors, usage metadata, and official EU/US regions across all three SDKs. Stream usage is explicitly estimated by the current string-only stream contract, global/custom endpoints remain region-unknown, and no bundled Mistral rate card is implied |
| `F-ADP-07` | vLLM/TGI and OpenAI-compatible self-hosted adapter | Merged PR #197 adapters and shared scripted vectors pass locally in all three SDKs, and hosted checks pass. Narrow vLLM v0.36.0 ARM64 and TGI v3.3.7 x86_64 CPU smokes passed with the pinned Qwen2.5-0.5B-Instruct revision. Keep TGI's maintenance status explicit and do not generalize either result |
| `F-ROUTE-01` | Policy-based routing by model capability, region, budget, and configured weights | Python, JavaScript, and Java match the shared deterministic weighted-selection vectors and record selection, exclusions, and request-key hash |
| `F-ROUTE-02` | Ordered fallback, bounded retries, and circuit breaking | Local fault-injection tests and the hosted full-suite checks cover rate-limit, timeout, 5xx, auth rejection, bounded attempts, and circuit exclusion |

**Exit gate:** the owner accepts a canonical provider-path count and the matrix
lists capabilities and declared regions for every accepted path. Shared
vectors pass in Python, JavaScript, and Java. Routing failure tests and
reproducible benchmarks are published. No provider is scored as covered when
its capability row is untested. PR #197 and candidate PR #199 are merged, and
the candidate's 16 hosted checks passed. Narrow vLLM and TGI runtime smokes
passed for the exact pairs listed in the matrix. External Bedrock/Mistral
evidence remains open under the scoped owner exception recorded in the release
plan. Tag workflows and registry checks completed. Full local SDK suites pass.
See the [release outcome](./release-v4.1.md#publication-outcome).

The five feature IDs above remain the v4.1 implementation scope. Cost-event
persistence has no assigned v4.1 feature ID. Shared PostgreSQL reservations
remain in v4.2 under `F-GOV-10` and require that release's own restart and
cross-process evidence.

## v4.2: Ecosystem and shared governance

Makes the supported provider and governance surface easy to adopt and safe to
run across processes. Framework and database adapters remain optional packages
so the core stays dependency-free.

See the [v4.2.0 release plan](./release-v4.2.md) for the open evidence gates
and the source/version-boundary recommendation.

| ID | Feature | Done when |
|---|---|---|
| `F-INT-04` | LangChain / LangGraph middleware for Python and JavaScript | A CI-tested sample works against the documented framework version matrix |
| `F-INT-05` | Spring AI `ChatModel` decorator and Spring Boot auto-configuration | A sample app runs with PII, audit, and residency controls enabled |
| `F-INT-06` | Vercel AI SDK middleware and LlamaIndex instrumentation event handler | CI-tested samples cover documented framework versions, preserve metadata-only boundaries, and appear in `examples/integrations` |
| `F-GOV-10` | Optional PostgreSQL store for shared strict-budget reservations using atomic transactions | Concurrent processes in all SDKs cannot exceed a shared budget. Store outages fail closed. Restart and settlement vectors pass |
| `F-TOOL-10` | Stateless MCP governance for servers behind load balancers | The shared interleaved schedule passes with two or more independently configured replicas in all SDKs, with metadata-only audit outcomes and no request-state leakage |

F-GOV-10 has a shared versioned schema and PostgreSQL adapters for Python,
JavaScript, and Java. Lifecycle and concurrency tests pass against a local
PostgreSQL instance, including a synchronized cross-SDK race that admitted two
USD 0.40 reservations under a USD 1.00 cap and denied the third. Its dedicated
PostgreSQL CI job passed on PR #209. F-TOOL-10 uses the shared interleaved
schedule in `test-vectors/mcp-governance/replicas.json` and Example 48 to check
request-state isolation across two independent interceptor configurations. The
checks run in-process and do not claim network load-balancer or separate-process
coverage.

**Exit gate:** the five framework integrations have CI-tested samples and a
published [framework compatibility matrix](./integrations/framework-compatibility.md).
The six-participant G5g usability study meets its predeclared criteria. The
full six-variant G5d protocol runs with ten fresh processes per SDK on reviewed
runtimes. Shared-budget concurrency and multi-replica MCP are verified in CI.
G5h's three external adopters, independent benchmark rerun, and sanitized
multi-agent TaskRecord remain separate open adoption-evidence goals. Keep them
separate from the usability study and the v4.2 score target until their
evidence is published.

## v4.3: Assurance and hardening

Adds policy coverage for multimodal inputs, safer streaming decisions, adaptive
provider throttling, and signed release evidence. Each feature keeps the same
cross-SDK vectors and metadata-only audit rules.

| ID | Feature | Done when |
|---|---|---|
| `F-SEC-11` | Multimodal PII for PDF input and region masking on top of image support from `F-SEC-09` | Shared synthetic multi-page vectors verify entity-to-region mapping and sanitized-byte dispatch; real PDF processing stays in application integrations and the core stays dependency-free |

F-SEC-11 adds typed opaque PDF inputs, normalized page-region scanner results,
fail-closed masking, and an explicit provider-adapter capability check across
all three SDKs. The shared vector suite and Example 49 use synthetic scanner
and masker doubles; they verify the pipeline boundary, not OCR quality or a
real PDF redaction engine. PDF rendering, OCR, actual byte redaction, and
provider-specific PDF wire mapping remain application-supplied integrations.
| `F-REL-10` | Streaming judges with incremental post-interceptors and early stop on a hard policy breach | A leaked IBAN stops the stream mid-response in a reproducible demo |
| `F-GOV-09` | Adaptive rate limiting from provider rate-limit headers and `retry-after` | Python, JavaScript, and Java propagate bounded retry hints and pace requests per provider/model; a deterministic benchmark and CI regression test publish the rate-limit and elapsed-time comparison |
| `F-TRUST-03` | SBOM per release and signed artifacts on all registries | The tag release verifies GitHub provenance attestations for each SDK package artifact and SPDX 2.3 attestations for each SBOM. It verifies PyPI Trusted Publisher attestations, npm signatures and provenance, and Maven GPG signatures. Pull-request CI validates unsigned SPDX output only |

**Exit gate:** the deterministic provider-rate-limit benchmark publishes per-SDK
rate-limit and elapsed-time results, with the shared regression test passing.
The tag workflow verifies GitHub attestations for all three SDK artifacts and
SBOMs, PyPI attestations, npm signatures and provenance, and Maven GPG
signatures. The PyPI Trusted Publisher must be configured before this gate can
be demonstrated on a release tag.

F-REL-10 adds incremental streaming-interceptor hooks across JavaScript,
Python, and Java. The shared IBAN case splits a valid value across provider
chunks, verifies that the provider is cancelled before later chunks are
consumed, and confirms that no matched characters reach the stream consumer.
Approved output remains buffered through the ordinary post-interceptor chain,
then the streaming judge checks the final response for any later rewrite that
reintroduced the value.

The v4.3 feature implementations are merged in PRs #213, #214, #215, #217,
and #219. PR #221 adds tag-workflow verification for GitHub provenance and
SPDX attestations, PyPI attestations, npm signatures and provenance, and Maven
GPG signatures. The F-GOV-09 results are recorded in
[`benchmarks/provider-rate-limit-feedback/RESULTS.md`](../benchmarks/provider-rate-limit-feedback/RESULTS.md).
PR #219 adds tag-time SBOM generation and GitHub attestations. No v4.3 tag
release has run to exercise the verification against published artifacts, and
the PyPI Trusted Publisher configuration is an external prerequisite. The
exit gate stays open until a release run verifies the exact published files.

## Score gates for a 4/5 minimum

The score target is for the Gavio v4.2 release after its evidence gates pass.
It is a planning target, not a claim about the current branch. A category stays
below 4 until the listed evidence is public and reviewable.

| Category | Target release | Evidence required to claim at least 4/5 |
|---|---|---|
| Policy and guardrails | v4.0, sustained through v4.2 | 120-label privacy suite with false-positive and false-negative results. External review of policy mappings and no SDK parity gaps |
| Provider breadth | v4.1 | Nine inference paths, including vLLM/TGI with separately documented engine evidence, with a public capability and region matrix and passing shared conformance vectors in all three SDKs; Discovery Engine is tracked separately. The implementation is merged. Narrow vLLM and TGI CPU smokes cover one exact engine/model/platform pair each. External provider evidence remains open |
| Routing and failover | v4.1 | Weighted and policy routing plus ordered fallback. Failure injection proves budget and residency rules hold through retries |
| Observability and tracing | v4.0 | Correlated trace, attempt, provider, model, event, and cost identifiers survive retries and appear in generated evidence across SDKs |
| Evaluation and quality workflows | v4.0 | Independent 300-case evaluation publishes agreement and cost per case. Rubric calibration catches known-bad outputs |
| Cost accounting and budgets | v4.2 | Provider-bill reconciliation and independent savings evidence are published. Atomic shared-store tests pass across processes. Full G5d results and the PostgreSQL contention benchmark meet pre-registered latency and correctness limits |
| Agent and tool governance | v4.2 | External TaskRecord case study. MCP policy and audit vectors pass with multiple replicas. Loop and trajectory controls pass in all SDKs |
| Regulatory evidence artifacts | v4.0 | External compliance or risk review is recorded and one regulated-industry pilot validates the evidence workflow |
| Deployment and data control | v4.1 | Every supported adapter declares regions. Residency vectors prove disallowed endpoints never receive requests, including during failover |
| Ecosystem and integrations | v4.2 | Five maintained framework integrations have versioned CI samples and published compatibility ranges. G5g records six first-time developers. Separate outside-adoption evidence remains in G5h |

**Target score after v4.2:** at least 4/5 in all ten categories. Re-score
Gavio and the comparison tools against the same rubric and current public
evidence before publishing that result. If one gate misses, publish the actual
score and carry the category forward.

## v5.0: Platform and community

| ID | Feature | Done when |
|---|---|---|
| `F-PLUG-01` | Plugin SDK: versioned interfaces for providers, scanners, judges and policy packs, with a conformance kit built on the shared test vectors | A third party publishes a plugin without a core PR |
| `F-PLUG-02` | Signed plugin registry with conformance status | Registry lists plugins with conformance results |
| `F-DOC-12` | Contributor programme: good-first-issue labels, an owner per SDK and per policy pack, a public roadmap board | Two or more outside maintainers with merge rights on one area |
| `F-API-02` | Core API freeze: remove APIs deprecated in 3.x and 4.x (tracked in [`DEPRECATIONS.md`](../DEPRECATIONS.md)), publish a 5.x LTS policy | Migration guide plus scripts per SDK |

**Exit gate:** at least one release where an outside maintainer reviewed and merged a feature.

## ID corrections made while landing this roadmap

Three IDs in the original draft were already in use and were renumbered. All
other IDs are unchanged.

| Draft ID | Already used for | New ID |
|---|---|---|
| `F-REL-08` Loop guard | Model version pinning (`0.3.0`) | `F-REL-09` |
| `F-REL-09` Streaming judges | (follows the loop guard renumber) | `F-REL-10` |
| `F-GOV-07` Adaptive rate limiting | Drift detection (`0.5.0`) | `F-GOV-09` |
