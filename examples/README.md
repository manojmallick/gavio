# Gavio examples

Runnable example projects in all three languages. Each row is the same scenario
implemented per SDK, so you can compare the APIs side by side.

| # | Scenario | Python | JavaScript | Java | Needs a key? |
|---|---|---|---|---|---|
| 01 | **Quickstart** — PII redact + restore, audit, cost (dev mode) | [py](./python/01-quickstart/) | [js](./javascript/01-quickstart/) | [java](./java/01-quickstart/) | no |
| 02 | **Production gateway** — audit → PII guard → timeout → retry | [py](./python/02-production-gateway/) | [js](./javascript/02-production-gateway/) | [java](./java/02-production-gateway/) | optional |
| 03 | **Custom scanner** — write a `PiiScanner` + test it | [py](./python/03-custom-scanner/) | [js](./javascript/03-custom-scanner/) | [java](./java/03-custom-scanner/) | no |
| 04 | **Production core stack** — hash-chain audit → PII → rate limit → guardrails → semantic cache | [py](./python/04-production-stack/) | [js](./javascript/04-production-stack/) | [java](./java/04-production-stack/) | no |
| 05 | **Inspector & multi-agent tracing** — trace waterfall, PII diff, agent DAG, sessions | [py](./python/05-inspector/) | [js](./javascript/05-inspector/) | [java](./java/05-inspector/) | no |
| 06 | **Policy Packs** — core PII + FinTech + custom regex pack | [py](./python/06-policy-packs/) | [js](./javascript/06-policy-packs/) | [java](./java/06-policy-packs/) | no |
| 07 | **Tool Runtime** — schema, freshness, conflicts, permissions, approvals, replay | [py](./python/07-tool-runtime/) | [js](./javascript/07-tool-runtime/) | [java](./java/07-tool-runtime/) | no |
| 08 | **Runtime Export** — metadata-safe runtime events and JSONL export | [py](./python/08-runtime-export/) | [js](./javascript/08-runtime-export/) | [java](./java/08-runtime-export/) | no |
| 09 | **Prompt Registry + Evals** — versioned templates and metadata-safe eval reports | [py](./python/09-prompt-registry-evals/) | [js](./javascript/09-prompt-registry-evals/) | [java](./java/09-prompt-registry-evals/) | no |
| 12 | **Domain Policy Pack Catalog** — signed domain packs, overrides, suppression | [py](./python/12-domain-policy-packs/) | [js](./javascript/12-domain-policy-packs/) | [java](./java/12-domain-policy-packs/) | no |
| 13 | **Self-hosted Control Plane** — UX v2, demo seed, runtime config, cached fallback | [py](./python/13-control-plane/) | [js](./javascript/13-control-plane/) | [java](./java/13-control-plane/) | no |
| 14 | **Production Trust Package** — metadata-only release evidence bundle and verifier | [py](./python/14-production-trust/) | [js](./javascript/14-production-trust/) | [java](./java/14-production-trust/) | no |
| 15 | **Ecosystem integrations** — compatibility matrix, metadata labels, adapter payloads, generated trust matrix, sample production apps | [py](./integrations/) | [js](./javascript/15-ecosystem-integrations/) | [java](./java/15-ecosystem-integrations/) | no |
| 20 | **Platform Runtime Profile** — metadata-only production readiness profile and deterministic gaps | [py](./python/20-platform-runtime/) | [js](./javascript/20-platform-runtime/) | [java](./java/20-platform-runtime/) | no |
| 21 | **Eval CI Gate** — `gavio eval run`, prompt/eval links, baseline comparison, JSON/JUnit reports | [py](./python/21-eval-ci-gate/) | [js](./javascript/21-eval-ci-gate/) | [java](./java/21-eval-ci-gate/) | no |
| 22 | **Platform Feature Tour** — privacy policy packs, cost governance, JSONL/OTel/metrics, prompt evals, tool runtime, trust/profile | [py](./python/22-platform-feature-tour/) | [js](./javascript/22-platform-feature-tour/) | [java](./java/22-platform-feature-tour/) | no |
| 23 | **Prompt Registry v2** — signed manifests, semver selectors, approvals, metadata-safe diffs | [py](./python/23-prompt-registry-v2/) | [js](./javascript/23-prompt-registry-v2/) | [java](./java/23-prompt-registry-v2/) | no |
| 24 | **Enterprise Admin v2** — scoped admin keys, rollout approvals, audit export, retention controls | [py](./python/24-enterprise-admin-v2/) | [js](./javascript/24-enterprise-admin-v2/) | [java](./java/24-enterprise-admin-v2/) | no |
| 25 | **Platform Workflow Release** — unified prompt/eval/policy/trust/runtime-profile release artifact | [py](./python/25-platform-workflow-release/) | [js](./javascript/25-platform-workflow-release/) | [java](./java/25-platform-workflow-release/) | no |
| 26 | **Loop Guard** — stop a runaway agent at 25 steps or a cost cap, per root run | [py](./python/26-loop-guard/) | [js](./javascript/26-loop-guard/) | [java](./java/26-loop-guard/) | no |
| 28 | **Classifier Judge + Fallback** — rubric-based classification, fallback, and metadata-only audit evidence | [py](./python/28-classifier-judge/) | [js](./javascript/28-classifier-judge/) | [java](./java/28-classifier-judge/) | no |
| 29 | **Criteria Judge + Rubric Results** — per-criterion verdicts, reasons, and fallback | [py](./python/29-criteria-judge/) | [js](./javascript/29-criteria-judge/) | [java](./java/29-criteria-judge/) | no |
| 30 | **Pairwise Prompt Gate** — compare candidate and previous prompt versions with randomized judge order | [py](./python/30-pairwise-prompt-gate/) | [js](./javascript/30-pairwise-prompt-gate/) | [java](./java/30-pairwise-prompt-gate/) | no |
| 31 | **Task records and per-agent task budgets** — give planner and coder separate caps within one root run, then inspect per-task totals | [py](./python/31-task-record/) | [js](./javascript/31-task-record/) | [java](./java/31-task-record/) | no |
| 32 | **Data residency** — declare endpoint regions, allow EU requests, and audit blocked non-EU routing | [py](./python/32-data-residency/) | [js](./javascript/32-data-residency/) | [java](./java/32-data-residency/) | no |
| 33 | **Residency Evidence Report** — summarize and verify a UTC period from a complete audit chain | [py](./python/33-residency-evidence-report/) | [js](./javascript/33-residency-evidence-report/) | [java](./java/33-residency-evidence-report/) | no |
| 34 | **EU Compliance Catalogue** — inspect scoped article mappings and verify the shared catalogue digest | [py](./python/34-compliance-catalogue/) | [js](./javascript/34-compliance-catalogue/) | [java](./java/34-compliance-catalogue/) | no |
| 35 | **Compliance Evidence Export** — build and verify a framework-period index from a control catalogue and residency Trust Bundle | [py](./python/35-compliance-evidence-export/) | [js](./javascript/35-compliance-evidence-export/) | [java](./java/35-compliance-evidence-export/) | no |
| 36 | **Compliance Gap Report** — list per-article evidence gaps from a catalogue and Platform Runtime Profile | [py](./python/36-compliance-gap-report/) | [js](./javascript/36-compliance-gap-report/) | [java](./java/36-compliance-gap-report/) | no |
| 37 | **DORA Provider Register** — export observed provider rows for B_05.01 from verified metadata and runtime events | [py](./python/37-dora-provider-register/) | [js](./javascript/37-dora-provider-register/) | [java](./java/37-dora-provider-register/) | no |
| 38 | **Cost Governance Evidence** — fictional exact pricing, attempt-level reconciliation, fallback, refusal, cache hit, unresolved usage, late correction, and replay idempotency | [py](./python/38-cost-governance-evidence/) | [js](./javascript/38-cost-governance-evidence/) | [java](./java/38-cost-governance-evidence/) | no |
| 39 | **Strict Budget Reservations** — in-memory concurrent holds, exact settlement, and explicit bound limits | [py](./python/39-strict-budget-reservations/) | [js](./javascript/39-strict-budget-reservations/) | [java](./java/39-strict-budget-reservations/) | no |
| 40 | **Shared Budget Journal** — reopen a durable reservation and settle it from another SDK on the same host | [py](./python/40-shared-budget-journal/) | [js](./javascript/40-shared-budget-journal/) | [java](./java/40-shared-budget-journal/) | no |
| 41 | **Loop Progress Governance** — allow declared progress, stop stalled repeated actions, record a blocked decision, and recover | [py](./python/41-loop-progress-governance/) | [js](./javascript/41-loop-progress-governance/) | [java](./java/41-loop-progress-governance/) | no |
| 42 | **Persisted Cost Attribution** — group exact modeled spend by dispatched provider attempt and preserve fallback, missing-coverage, and invoice boundaries | [py](./python/42-cost-attribution-report/) | [js](./javascript/42-cost-attribution-report/) | [java](./java/42-cost-attribution-report/) | no |
| 43 | **AWS Bedrock Converse** — offline payload preview, explicit live-call opt-in, token usage, request ID, and residency policy | [py](./python/43-bedrock-converse/) | [js](./javascript/43-bedrock-converse/) | [java](./java/43-bedrock-converse/) | optional |
| 44 | **Mistral Chat and Token Accounting** — offline native payload preview, explicit live-call opt-in, token usage, cost assessment, request ID, text streaming, and region caveats | [py](./python/44-mistral-chat/) | [js](./javascript/44-mistral-chat/) | [java](./java/44-mistral-chat/) | optional |
| 45 | **Self-hosted vLLM and TGI** — scripted local call, reported token usage, unknown self-hosted pricing, explicit live-call opt-in, and engine limits | [py](./python/45-self-hosted-vllm-tgi/) | [js](./javascript/45-self-hosted-vllm-tgi/) | [java](./java/45-self-hosted-vllm-tgi/) | no |
| 46 | **Policy Routing and Fallback** — deterministic weighted selection, capability/region/estimated-cost filtering, transient retry, fallback, circuit status, and Inspector route attempts | [py](./python/46-policy-routing/) | [js](./javascript/46-policy-routing/) | [java](./java/46-policy-routing/) | no |
| 47 | **PostgreSQL Shared Strict Budget** — optional database-backed reservations, exact settlement, and shared totals across SDKs | [py](./python/47-postgres-strict-budget/) | [js](./javascript/47-postgres-strict-budget/) | [java](./java/47-postgres-strict-budget/) | no |
| 48 | **MCP Governance Across Replicas** — interleaved allow/deny decisions, request-scoped state, redaction, and metadata-only audit collection | [py](./python/48-mcp-multi-replica/) | [js](./javascript/48-mcp-multi-replica/) | [java](./java/48-mcp-multi-replica/) | no |
| 49 | **PDF PII Masking Contract** — normalized page regions, fail-closed masking, and sanitized bytes at a PDF-capable adapter | [py](./python/49-pdf-pii-mask/) | [js](./javascript/49-pdf-pii-mask/) | [java](./java/49-pdf-pii-mask/) | no |
| 50 | **Streaming PII Judge** — detect an IBAN across chunks, cancel provider generation, and emit only a safe prefix | [py](./python/50-streaming-pii-judge/) | [js](./javascript/50-streaming-pii-judge/) | [java](./java/50-streaming-pii-judge/) | no |
| 51 | **Provider Rate-Limit Feedback** — honor a scripted 429 reset hint, pace retries, and show the retry outcome | [py](./python/51-provider-rate-limit-feedback/) | [js](./javascript/51-provider-rate-limit-feedback/) | [java](./java/51-provider-rate-limit-feedback/) | no |

Example 02 may use a real provider when `ANTHROPIC_API_KEY` or
`OPENAI_API_KEY` is set and otherwise falls back to the mock provider. Example
43 stays offline unless `GAVIO_BEDROCK_LIVE=1` is set with Bedrock bearer-key
and region configuration. Example 44 stays offline unless `GAVIO_MISTRAL_LIVE=1`
is set with `MISTRAL_API_KEY`. Its inference endpoint is selected with
`MISTRAL_REGION`. The other examples run without provider credentials.
Example 45 uses a scripted local HTTP server by default. Set
`GAVIO_SELF_HOSTED_LIVE=1` to call an already-running vLLM or TGI endpoint.
Local API keys are optional. Example 46 uses scripted adapters and does not
contact a provider.
Example 47 requires PostgreSQL and the shared `V001` migration. Its folder
contains one minimal store example per SDK, while the PostgreSQL CI harness
tests restart, settlement, and concurrent cross-SDK admission.
Example 48 runs offline with two independent MCP governance configurations.
Its shared schedule is also exercised by the three SDK unit suites. It does
not start a network load balancer or MCP server.
Example 49 runs offline with synthetic scanner and masker doubles. Its opaque
byte fixtures are not valid PDFs, so it demonstrates the request and adapter
contract rather than OCR or real PDF redaction.
Example 50 runs offline with scripted provider chunks. It verifies cancellation
at a split IBAN and emits only the safe prefix before reporting a policy error.

## Feature coverage

Use `22-platform-feature-tour` when you want one offline project that touches
the major v2.x runtime surfaces. Use the focused examples when you want the
smallest runnable project for one feature family.

| Feature group | Focused example | Umbrella example |
|---|---|---|
| Privacy, secrets, prompt injection, policy packs | `01`, `03`, `06`, `12` | `22` |
| Reliability, timeout, retry, guardrails, cache | `02`, `04` | `22` |
| Runaway-agent protection: loop guard with step and cost caps per root run | `26` | — |
| Request-level data residency, explicit provider endpoint regions, fail-closed routing, metadata-only audit evidence | `32` | — |
| Period-bounded residency outcomes and endpoint-region evidence with trust-bundle integrity verification | `33` | — |
| Scoped DORA, GDPR, EU AI Act and NIS2 article mappings with shared catalogue integrity verification | `34` | — |
| Verifiable evidence index for one compliance framework and residency period | `35` | — |
| Cost governance, runtime labels, budget reporting, and attempt-level evidence | `04`, `08`, `13`, `38` | `22` |
| Persisted event-window cost attribution, provider fallback spend, and explicit coverage | `42` | — |
| In-memory strict admission, concurrent holds, and exact settlement | `39` | — |
| Same-host shared file journal, restart recovery, and cross-SDK reservation settlement | `40` | — |
| Multi-process PostgreSQL shared-cap enforcement, atomic reserve, and exact settlement across SDKs | `47` | — |
| MCP allow-list decisions and metadata-only audit isolation across independent replicas | `48` | — |
| Progress-aware repeated-tool-call guard, blocked decision metadata, and recovery after a declared state change | `41` | — |
| Runtime events, JSONL export, OTel spans, metrics | `05`, `08`, `15` | `22` |
| Prompt registry, eval reports, CI-style gates, release bundles | `09`, `21`, `23` | `22` |
| Platform workflow releases across prompts, evals, policies, trust, and runtime profiles | `25` | — |
| Rubric-based classifier judges, fallback behavior, metadata-only audit evidence | `28` | — |
| Tool runtime, permissions, approvals, MCP metadata | `07` | `22` |
| Control plane UI, enterprise admin, trust bundle, platform profile | `13`, `14`, `20`, `24`, `25` | `22` |
| Ecosystem integration metadata, adapter payloads, generated trust evidence, and sample production apps | `15` | `22` |
| AWS Bedrock Converse request mapping, token accounting and model-profile residency | `43` | — |
| Mistral native chat mapping, tool support, streamed text, token accounting, and official EU/US inference endpoint declarations | `44` | — |
| Policy routing, residency and estimate filters, retry/fallback Inspector evidence | `46` | — |
| PDF PII regions and fail-closed masking before a PDF-capable adapter | `49` | — |
| Incremental stream judges, provider cancellation, and safe-prefix delivery | `50` | — |

## Run them

**Python** (3.10+)
```bash
cd examples/python/01-quickstart
pip install -r requirements.txt      # installs gavio from PyPI
python quickstart.py
```

**JavaScript** (Node 18+) — plain JS, no TypeScript or build step. Gavio ships a
dual ESM + CJS build, so `import` **and** `require` both work.
```bash
cd examples/javascript/01-quickstart
npm install
node quickstart.mjs      # ESM
node quickstart.cjs      # CommonJS
```

**Java** (17+) — pulls `io.github.manojmallick:gavio-*` from Maven Central.
```bash
cd examples/java/01-quickstart
mvn -q compile exec:java
```

Language-specific package examples target the released `4.1.0` package line. The
persisted cost attribution example (`42`), Bedrock Converse example (`43`),
Mistral Chat example (`44`), self-hosted adapter example (`45`), and policy
routing example (`46`) use v4.1.0 APIs and run from a source checkout with
the SDKs built. Mistral and self-hosted streaming report estimated usage
because the shared stream API returns text only. The integration trust
examples run from this repository branch and the corresponding SDK builds.
Example 49 uses the unreleased F-SEC-11 request API and requires the current
source checkout in each language; it demonstrates synthetic scanning and
masking doubles, not a real PDF engine.
Example 50 uses the unreleased F-REL-10 streaming interceptor API and requires
the current source checkout in each language. Its provider emits scripted text
locally. `stream()` still returns the approved buffer after ordinary post
interceptors complete.
Example 51 uses the unreleased F-GOV-09 retry feedback API and requires the
current source checkout in each language. Its provider emits one scripted 429
locally before succeeding.
Example 47 also runs from this repository branch after applying its migration
to a PostgreSQL schema. The offline example runner skips it when no database
is configured.

## Example matrix

[`matrix.json`](./matrix.json) is the source of truth for example parity: every
example id lists, per SDK, either the directory that implements it or a gap —
`planned` (will be ported) or `n/a` (not applicable), each with a reason. Steps
that need the Python-only `gavio` CLI are marked `cliOnly`; CLIs stay
Python-only, while the library API behind them is ported to every SDK.

```bash
node scripts/check-example-matrix.mjs            # parity summary and open gaps
node scripts/check-example-matrix.mjs --check    # CI: fail on drift
```

`--check` fails when a listed path is missing, an example directory is not
listed, a gap is not recorded, or the example tables in
[`README.md`](../README.md) and this file disagree with the matrix. When you add
or port an example, update `matrix.json` and both tables in the same change.

After the JavaScript build and Java test classes are available locally, this
offline check starts eight persistent JavaScript, Python, and Java workers
across 100 independent journals. Each schedule verifies the shared cap under
tenant, feature, and task scopes:

```bash
python3.11 scripts/check-strict-budget-journal-interop.py
```

## Run against the in-repo SDKs

Example manifests depend on the **published** packages (`gavio>=4.1.0`,
`gavio@^4.1.0`, Maven `gavio-*:4.1.0`). CI also runs examples against this
repository's SDKs through [`scripts/run-examples.mjs`](../scripts/run-examples.mjs):

| SDK | Override |
|---|---|
| Python | `pip install -e packages/gavio-py` into a throwaway venv (satisfies `gavio>=…`, shadows PyPI) |
| JavaScript | `npm pack` of `packages/gavio-js`, installed per example with `npm install --no-save --no-package-lock <tarball>` |
| Java | `mvn install -DskipTests` of the `packages/gavio-java` reactor into an isolated local repository (`-Dmaven.repo.local`), which each example then resolves `io.github.manojmallick:gavio-*` from |

```bash
node scripts/run-examples.mjs                          # all SDKs, all examples
node scripts/run-examples.mjs --sdk javascript         # one SDK
node scripts/run-examples.mjs --sdk python --example 01,25
node scripts/run-examples.mjs --list                   # what would run
```

Each example runs from a throwaway copy, so generated files and `node_modules`
never dirty the checkout. Useful options: `--python <exe>` (default `python3`,
3.10+), `--m2 <dir>` to reuse a Maven repository, `--skip-build` to reuse an
existing `packages/gavio-js` build, `--keep` / `--work-dir <dir>` to inspect the
staged copies. An example that cannot run offline can carry `skipRun` (with a
reason) in `matrix.json`.
