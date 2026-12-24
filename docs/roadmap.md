# Gavio roadmap: v3.2 → v5.0

Status: planning document · baseline `3.1.0` · planned 2026-10-18

Seven releases that turn Gavio from a broad runtime into the compliance-grade AI
runtime for regulated EU teams, with proof of real use at every step. Dates are
targets, not commitments; each release also has an adoption gate and ships only
when that gate holds.

**Strategy in one line:** win two categories outright (EU compliance depth and
verifiable trust architecture), stay credible on eval and agents, and stop
competing on provider count.

## Release train

| Version | Theme | Target | Headline outcome |
|---|---|---|---|
| `3.2` | Proof and polish | Dec 2026 | Real integrations, loop guard, normalised tool calls, full SDK example parity |
| `3.3` | Semantic eval | Feb 2027 | Tiered LLM-judge eval inside the eval runner |
| `3.4` | Agents | Mar 2027 | Task-level cost and success across multi-agent runs |
| `4.0` | EU Compliance Edition | May 2027 | Data residency plus article-level DORA, NIS2, GDPR and AI Act evidence |
| `4.1` | Ecosystem | Jul 2027 | Native framework middleware and enterprise providers |
| `4.2` | Hardening | Sep 2027 | Multimodal PII, streaming judges, adaptive limits, supply-chain evidence |
| `5.0` | Platform and community | Q4 2027 | Plugin SDK, outside maintainers, API freeze |

Feature IDs follow the `F-*` convention used in [`CHANGELOG.md`](../CHANGELOG.md); an ID is recorded there when its feature ships.

## Guiding principles

1. **Proof before breadth.** Every release has an adoption gate as well as a feature gate. If the adoption gate fails, the next release waits.
2. **Keep the design rules.** Zero mandatory dependencies, metadata-only audit, lockstep SDKs and shared test vectors (P1 to P8) apply to every new feature.
3. **Parity is part of done.** A feature is finished only when Python, JavaScript and Java all pass its test vectors and ship a runnable example. Parity means *library* parity: CLIs (`gavio eval run`, `gavio workflow release`, `gavio compliance export`) stay Python-only and are listed in the parity matrix.
4. **Compliance claims point to evidence.** Anything labelled DORA, NIS2, GDPR or AI Act links to a specific article and a generated artefact, never to marketing text. Mapping evidence helps a compliance team; it does not make anyone compliant.
5. **Measure in CI.** Overhead, judge accuracy and cost numbers are produced by CI jobs and copied into docs automatically.

**Order of work inside a feature:** `spec/` schema → shared `test-vectors/` →
Python reference → JavaScript → Java. A release is cut only when all three pass.

## Deliberately not building

| Not building | Reason |
|---|---|
| 100+ provider adapters | LiteLLM and Portkey already win here; Gavio adds the enterprise few and leaves the rest to the v5.0 plugin SDK |
| A hosted SaaS gateway | Breaks P6 (embeddable library) and the self-hosted compliance story |
| Its own agent framework | Gavio governs agents; building one would compete with the frameworks it integrates with |
| Vector database, fine-tuning, distillation | Outside runtime governance; at most, export redacted traces as training data |
| A general-purpose eval platform | Braintrust and Langfuse lead; Gavio's eval stays tied to CI gates and audit evidence |

## v3.2: Proof and polish

Credible to a stranger: real integrations, honest numbers, full SDK parity, and two runtime features developers feel on day one.

| ID | Feature | Done when |
|---|---|---|
| `F-DOC-10` | Docs truth sync: README tables, version map and benchmark numbers generated from `spec/`, an examples matrix and `benchmarks/latest.json` | A stale number fails CI |
| `F-DX-13` | Example parity: port the missing examples (04, 05, 15, 20 to 25) to the remaining SDKs, port the Python-only platform workflow release to JS and Java, add an example-matrix CI check | Every example runs in all three SDKs against the in-repo builds |
| `F-REL-09` | Loop guard interceptor keyed by root run: max steps, max cost, max wall time, repeated tool-call detection; on breach stop, fall back or dry-run log, recorded in the audit record | Shared vectors cover all four limits; demo stops a runaway agent at 25 steps or a cost cap |
| `F-ADP-03` | Normalised `ToolCall` / `ToolResult` model in `spec/`; adapters translate OpenAI, Anthropic, Gemini and Azure formats both ways, including parallel calls; tool arguments pass through PII and secret scanning | Same tool-calling code runs unchanged on four providers; vectors per mapping |
| `F-TRUST-02` | Reproducible interceptor-chain overhead benchmark with fixed seeds and `benchmarks/latest.json` | An outside rerun is linked from the README |
| `F-DOC-11` | `ADOPTERS.md` listing real users and how they use Gavio | At least three named entries, each with a one-line use |

**Exit gate:** three adopters listed, one external benchmark rerun, parity CI green.

**Progress (2026-12-07).** The remaining v3.2 implementation slice is complete in this branch:
`F-DX-13` now has runnable Python, JavaScript and Java parity for examples 04, 05, 15, and 20–25;
the matrix and both README tables are checked together. `F-DOC-10` now generates the Inspector
settings and budget table from `benchmarks/inspector/spec.json`, checks that all three harnesses
match it, and fails CI when the generated docs drift. `F-ADP-03` and `F-REL-09` were already
shipped. The chain-overhead snapshot is refreshed from local 3.2.2 runs; an outside rerun is still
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
| `F-EVAL-10` | Batch collector grouping classifier questions into one call | Cost and time per suite drop; number published |
| `F-EVAL-11` | Judge cache keyed by prompt, response and rubric version | Rerunning an unchanged suite makes zero judge calls |
| `F-EVAL-12` | Versioned rubrics with labelled calibration sets, including deliberately bad answers | A rubric that passes known-bad answers fails CI |
| `F-EVAL-13` | Judge audit: every verdict written to the hash-chained audit record as metadata only | Verdicts verify with the existing chain verifier |

**Exit gate evidence:** [recorded-fixture judge agreement and cost per 1,000 cases by tier](../benchmarks/eval-judge-evidence/latest.json), regenerated and uploaded by [the benchmarks workflow](../.github/workflows/benchmarks.yml). See the [audit wiring and evidence notes](classifier-judge-audit.md) and [fixture details](../benchmarks/eval-judge-evidence/README.md).

## v3.4: Agents and MCP governance

Answers the question teams ask about agents: did the whole task succeed, and what did it cost end to end?

> `F-AGT-01`–`F-AGT-04` shipped in v3.3.0, brought forward from this milestone. The remaining work is the external agent case study and MCP governance.

| ID | Feature | Done when |
|---|---|---|
| `F-AGT-01` | `TaskRecord` aggregating every call under one root run: cost, tokens, latency, tool calls, retries, outcome | Shipped in v3.3.0 |
| `F-AGT-02` | Per-agent budgets inside a task using Cost Governance v2 decisions | Shipped in v3.3.0 |
| `F-AGT-03` | Trajectory assertions (required, forbidden and ordered tools, max steps) checked against Tool Runtime replay records | Shipped in v3.3.0 |
| `F-AGT-04` | Optional judge on the final task result, linked to the task record | Shipped in v3.3.0 |
| `F-TOOL-09` | MCP governance: PII and secret scanning on MCP arguments and results, per-server allow-lists, MCP calls in the audit chain | A tool call carrying an IBAN is redacted before it reaches an MCP server |

**Remaining exit gate:** one real multi-agent project running on v3.4 with task records published as a case study, plus the F-TOOL-09 MCP governance feature.

## v4.0: EU Compliance Edition

Proves where data went and maps runtime evidence to specific regulatory
articles. Requests that cannot be routed in-region fail closed.

| ID | Feature | Done when |
|---|---|---|
| `F-RES-01` | Data residency policy: request-level `residency: eu` (or a region list); adapters declare endpoint regions explicitly; no match fails closed or logs a dry run | An EU-tagged request never reaches a non-EU endpoint in vectors; region recorded in the audit record |
| `F-RES-02` | Integrity-checked per-period residency evidence report | Report verifies with the Trust Package verifier; docs state that `bundleHash` is not a private-key signature |
| `F-COMP-01` | Versioned control catalogue with an integrity-verified canonical SHA-256 digest (not a private-key signature): DORA Art. 28 to 30, GDPR Art. 5, 25, 30 and 32, EU AI Act Art. 12 and 13, NIS2 Art. 21 | Each mapping names its legal source, applicability, evidence artefact, and limits; SDKs verify the shared vector |
| `F-COMP-02` | `gavio compliance export --framework <name> --period <UTC-start/UTC-end> --catalogue <path> --trust-bundle <path>` evidence index, plus `gavio compliance verify <path>` | Each SDK verifies a shared export vector containing the complete catalogue, complete metadata-only Trust Bundle, exact framework subset, matching residency period, and canonical digest; the CLI rejects invalid input |
| `F-COMP-03` | Python `gavio compliance gaps` plus matching Python, JavaScript and Java APIs | Each SDK verifies the shared 10-article vector across all four frameworks, including pass, warn, fail, not-applicable and unreported statuses; gaps are per artifact and no aggregate compliance score is emitted |
| `F-COMP-04` | Machine-readable provider register as input to a DORA B_05.01 register of information, with Python CLI and matching APIs in all three SDKs | Shared vectors verify the register and export; only observed provider keys appear in B_05.01 rows; each `provider.call.start` event retains provider/model/attempt/trace/event identifiers |

**Before release:** an independent compliance or risk professional reviews the mappings and their feedback is recorded. **Exit gate:** external review done and one regulated-industry pilot.

## v4.1: Ecosystem

Replaces metadata-only adapter payloads with drop-in middleware and adds the providers regulated enterprises buy. Integrations live in optional packages so core stays dependency-free. F-ADP-05 shipped in v3.3.0.

| ID | Feature | Done when |
|---|---|---|
| `F-INT-04` | LangChain / LangGraph middleware (Python and JS) | An existing app adopts Gavio by changing 2 to 3 lines |
| `F-INT-05` | Spring AI `ChatModel` decorator and Spring Boot auto-config (separate artifact) | Sample app with PII, audit and residency on |
| `F-INT-06` | Vercel AI SDK middleware and LlamaIndex callback | Samples in `examples/integrations` |
| `F-ADP-04` | AWS Bedrock adapter (stdlib SigV4, declared regions) | Vectors pass in three SDKs; EU region routing works |
| `F-ADP-06` | Mistral (La Plateforme) adapter | Same |
| `F-ADP-07` | vLLM / TGI adapter with self-hosted health checks | Same |

**Exit gate:** each integration has a CI-tested sample app; time-to-first-request measured with three people new to Gavio.

## v4.2: Hardening

| ID | Feature | Done when |
|---|---|---|
| `F-SEC-11` | Multimodal PII: PDF input and region masking on top of the image support from `F-SEC-09` | A scanned ID or bank statement is masked in vectors; core stays dependency-free |
| `F-REL-10` | Streaming judges: incremental post-interceptors on a sliding window; early stop on a hard policy breach | A leaked IBAN stops the stream mid-response in a demo |
| `F-GOV-09` | Adaptive rate limiting from provider rate-limit headers and `retry-after` | Fewer 429s under a load test; numbers published |
| `F-TOOL-10` | Stateless MCP governance for servers behind load balancers | Works with two or more MCP server replicas in a sample |
| `F-TRUST-03` | Supply-chain hardening: SBOM per release, signed artifacts on all registries | Each release ships SBOM and signatures, verified in CI |

**Exit gate:** load test results and SBOM verification published with the release.

## v5.0: Platform and community

| ID | Feature | Done when |
|---|---|---|
| `F-PLUG-01` | Plugin SDK: versioned interfaces for providers, scanners, judges and policy packs, with a conformance kit built on the shared test vectors | A third party publishes a plugin without a core PR |
| `F-PLUG-02` | Signed plugin registry with conformance status | Registry lists plugins with conformance results |
| `F-DOC-12` | Contributor programme: good-first-issue labels, an owner per SDK and per policy pack, a public roadmap board | Two or more outside maintainers with merge rights on one area |
| `F-API-02` | Core API freeze: remove APIs deprecated in 3.x and 4.x (tracked in [`DEPRECATIONS.md`](../DEPRECATIONS.md)), publish a 5.x LTS policy | Migration guide plus scripts per SDK |

**Exit gate:** at least one release where an outside maintainer reviewed and merged a feature.

## ID corrections made while landing this roadmap

Three IDs in the original draft were already in use and were renumbered; all
other IDs are unchanged.

| Draft ID | Already used for | New ID |
|---|---|---|
| `F-REL-08` Loop guard | Model version pinning (`0.3.0`) | `F-REL-09` |
| `F-REL-09` Streaming judges | (follows the loop guard renumber) | `F-REL-10` |
| `F-GOV-07` Adaptive rate limiting | Drift detection (`0.5.0`) | `F-GOV-09` |
