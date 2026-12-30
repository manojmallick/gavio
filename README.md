<div align="center">

# Gavio

**The AI request runtime and inspector for production systems.**

Configured sensitive-pattern controls · metadata audit trails · runtime events · reliability · cost evidence — as composable
interceptors. **Same API in Python, Java, and JavaScript.**

[![CI](https://github.com/manojmallick/gavio/actions/workflows/ci.yml/badge.svg)](https://github.com/manojmallick/gavio/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/gavio?color=3776ab&label=pypi&logo=python&logoColor=white)](https://pypi.org/project/gavio/)
[![npm](https://img.shields.io/npm/v/gavio?color=cb3837&label=npm&logo=npm)](https://www.npmjs.com/package/gavio)
[![Maven Central](https://img.shields.io/maven-central/v/io.github.manojmallick/gavio-core?color=f89820&label=maven%20central&logo=apachemaven&logoColor=white)](https://central.sonatype.com/artifact/io.github.manojmallick/gavio-core)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e.svg)](LICENSE)
[![Zero deps](https://img.shields.io/badge/core%20dependencies-zero-22c55e)](#design-principles)
[![Docs](https://img.shields.io/badge/docs-live-7c6af7)](https://manojmallick.github.io/gavio/)

📖 **Docs:** [manojmallick.github.io/gavio](https://manojmallick.github.io/gavio/)

</div>

---

## What is Gavio?

Gavio is an embeddable AI request runtime and inspector. It places configurable
policy, reliability, cost evidence, and trace instrumentation around provider
calls, with Python, JavaScript, and Java SDKs backed by shared test vectors.

## Three use cases

- Apply configured sensitive-pattern scanners before provider dispatch and inspect their limits. Scanners must be registered, and they can miss unsupported formats or match benign text. See [PiiGuard behavior and limits](./docs/interceptors.md#pii-guard-f-sec-01).
- Follow model attempts, retries, tool calls, memory work, and approvals in a correlated [Inspector trace](./docs/inspector.md#agent-flow-tool-and-memory-work).
- Track modeled token costs, apply scoped budget controls, and export review evidence while keeping unknown usage visible. See [cost example 38](./examples/python/38-cost-governance-evidence/), the [v4.1 persisted attribution candidate example 42](./examples/python/42-cost-attribution-report/), and [strict budget limits](./docs/architecture.md#strict-budget-reservation-stores).

## SDKs

- [Python package and quickstart](./packages/gavio-py/README.md)
- [JavaScript and TypeScript package and quickstart](./packages/gavio-js/README.md)
- [Java package and quickstart](./packages/gavio-java/README.md)
- [Runnable examples in all three SDKs](./examples/README.md)

## Quick start (dev mode — no API key, no network)

<table>
<tr><th>Python</th><th>JavaScript / TypeScript</th><th>Java</th></tr>
<tr>
<td>

```python
"""Gavio quickstart — PII redaction in dev mode.

Runs with zero setup: no API key, no network. Dev mode wires a mock provider
and a stdout audit sink automatically, so you can watch the whole pipeline.

    pip install gavio
    python quickstart.py
"""

import asyncio

from gavio import Gateway
from gavio.interceptors.pii import PiiGuard


async def main() -> None:
    # Dev mode = MockProvider + stdout audit, all in-process.
    gw = Gateway.builder().dev_mode(True).use(PiiGuard()).build()

    resp = await gw.complete(
        messages=[
            {
                "role": "user",
                "content": "Email jan@example.com about IBAN NL91ABNA0417164300",
            }
        ],
        agent_id="quickstart",
    )

    # The email + IBAN were redacted before the (mock) provider saw them,
    # then restored in the reply.
    print("\nReply    :", resp.content)
    print("PII found:", resp.audit.pii_entity_types)
    print("Fired    :", resp.interceptors_fired)
    print(f"Cost     : ${resp.cost_usd:.6f}   (mock = free)")
    print("Trace    :", resp.trace_id)


if __name__ == "__main__":
    asyncio.run(main())
```

</td>
<td>

```javascript
// Gavio quickstart — PII redaction in dev mode. Plain JavaScript (ESM).
//
// No API key, no network: dev mode wires a mock provider + stdout audit.
//
//   npm install
//   node quickstart.mjs

import { Gateway } from 'gavio'
import { piiGuard } from 'gavio/interceptors/pii'

const gw = new Gateway({ devMode: true }).use(piiGuard())

const r = await gw.complete({
  messages: [
    { role: 'user', content: 'Email jan@example.com about IBAN NL91ABNA0417164300' },
  ],
  agentId: 'quickstart',
})

// The email + IBAN were redacted before the mock provider, then restored.
console.log('\nReply    :', r.content)
console.log('PII found:', r.audit.piiEntityTypes)
console.log('Fired    :', r.interceptorsFired)
console.log('Cost     : $' + r.costUsd.toFixed(6) + '   (mock = free)')
console.log('Trace    :', r.traceId)
```

</td>
<td>

```java
import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.audit.AuditRecord;
import io.gavio.interceptors.pii.PiiGuard;

/**
 * Gavio quickstart — PII redaction in dev mode.
 *
 * <p>Runs with zero setup: no API key, no network. Dev mode wires a mock
 * provider and a stdout audit sink automatically.
 *
 * <pre>{@code mvn -q compile exec:java}</pre>
 */
public class Quickstart {

    public static void main(String[] args) {
        Gateway gw = Gateway.builder().devMode(true).use(new PiiGuard()).build();

        GavioResponse r = gw.complete(GavioRequest.builder()
                .message("user", "Email jan@example.com about IBAN NL91ABNA0417164300")
                .agentId("quickstart")
                .build()).join();

        // GavioResponse.audit() is typed Object (core avoids an audit-module
        // dependency); cast it to read the structured record.
        AuditRecord audit = (AuditRecord) r.audit();

        System.out.println();
        System.out.println("Reply    : " + r.content());              // PII restored
        System.out.println("PII found: " + audit.piiEntityTypes());
        System.out.println("Fired    : " + r.interceptorsFired());
        System.out.printf("Cost     : $%.6f   (mock = free)%n", r.costUsd());
        System.out.println("Trace    : " + r.traceId());
    }
}
```

</td>
</tr>
</table>

In this sample, the configured email and IBAN patterns are redacted before the
mock provider call, then restored in the response. This sample does not show
that every sensitive value will be detected. The Java project uses
`gavio-core`, `gavio-interceptor-pii`, and `gavio-interceptor-audit`; its
complete runnable source is in
[examples/java/01-quickstart](./examples/java/01-quickstart/).

---
## Example output

The Python, JavaScript, and Java quickstarts use the in-process mock. The trace ID
changes on each run.

```text
Reply    : [mock reply] Email jan@example.com about IBAN NL91ABNA0417164300
PII found: ['EMAIL', 'IBAN']
Fired    : ['audit', 'pii_guard']
Cost     : $0.000000   (mock = free)
Trace    : <generated trace ID>
```

The reply shows mock output after configured matches were restored. The entity
labels report what this example's configured detectors recognized. They do not
establish that every sensitive value or format will be detected.

## Architecture

Gavio is a thin core (`Gateway` + `InterceptorChain` + the request/response
model) that everything else plugs into. A request flows through a **pre**
pipeline, hits a **provider adapter**, then flows back through a **post**
pipeline in reverse order:

```
          ┌──────────────────────── Gateway.complete(request) ────────────────────────┐
          │                                                                            │
 request  │   PRE  ─▶ PiiGuard ─▶ SecretScanner ─▶ PromptInjectionGuard ─▶ RateLimiter │
 ───────▶ │           CostControl ─▶ CostRouter ─▶ SemanticCache ──┐                   │
          │                                                        │ (cache miss)      │
          │                                             ┌──────────▼──────────┐        │
          │                                             │  Provider Adapter    │        │
          │                                             │ OpenAI · Anthropic · │        │
          │                                             │ Gemini · Azure ·     │        │
          │                                             │ Discovery Engine ·   │        │
          │                                             │ OpenRouter · Ollama ·│        │
          │                                             │ Bedrock · Mistral ·  │        │
          │                                             │ vLLM/TGI · Mock      │        │
          │                                             └──────────┬──────────┘        │
          │           Guardrails ◀─ RiskScorer ◀─ PiiRestore ◀─────┘                   │
 ◀─────── │   POST ◀─ Metrics ◀─ AuditInterceptor (hash-chained record)                │ response
          │                                                                            │
          └────────────────────────────────────────────────────────────────────────────┘
```

- **Interceptors** implement `before()` / `after()` / `onError()`. Order is
  explicit — PII redaction runs before audit; audit runs last so it records what
  every other interceptor did. See [docs/architecture.md](./docs/architecture.md).
- **Executor policies** (cache, retry, circuit breaker, load balancer, fallback)
  wrap the provider call itself — a cache hit or an open circuit short-circuits
  the provider entirely.
- **The audit record is metadata-only.** Prompts and responses are stored as
  SHA-256 hashes, never raw text; PII entity *types and counts* are logged, never
  values. Records are hash-chained (`F-OBS-02`) so any tampering is detectable.

**Core data model** — identical fields across all three SDKs, defined once in
[`spec/`](./spec/) as JSON Schema and enforced by [shared test vectors](./test-vectors/):

| `GavioRequest` | `GavioResponse` | `AuditRecord` |
|---|---|---|
| `trace_id` (UUID v7) | `trace_id` | `trace_id` · `parent_trace_id` |
| `agent_id` · `parent_trace_id` | `content` (PII restored) | `prompt_hash` · `response_hash` |
| `messages` · `model` · `provider` | `usage` · `cost_usd` · `latency_ms` | `pii_entity_types` · `risk_score` |
| `options` · `lineage` · `metadata` | `cache_hit` · `cache_type` | `previous_hash` · `lineage` · `schema_version` |

## Evidence and limitations

- [v4.0.0 release record](./docs/release-v4.0.md) describes shipped software checks and the external evidence gates that remain open.
- [Cost evidence example 38](./examples/python/38-cost-governance-evidence/) uses fictional rates and modeled usage. It does not validate provider invoices.
- [Persisted cost attribution example 42](./examples/python/42-cost-attribution-report/) exercises the v4.1.0 report from the released SDK on synthetic events. It reports modeled event-window totals, not provider invoices.
- [Strict budget examples 39 and 40](./examples/README.md#39-strict-budget-reservations) document caller-supplied bounds and same-host journal limits. [Example 47](./examples/python/47-postgres-strict-budget/) demonstrates shared PostgreSQL reservations and is exercised by a cross-SDK concurrency harness.
- [Benchmarks](./benchmarks/RESULTS.md) identify local runs and their protocol. They do not replace independent reruns or customer studies.
- Compliance evidence artifacts help reviewers examine named controls. They do not establish legal compliance or certification.
- Full Inspector capture can retain content locally. Metadata mode omits content. See [Inspector capture modes](./docs/inspector.md#capture-modes).
- The [supported release-line matrix](./STABILITY.md#supported-release-lines) gives the one dated LTS commitment and identifies support terms that await owner confirmation.

## Version map

> **Status:** v4.1.0 release candidate metadata and install examples are prepared.
> v4.0.0 remains the latest published package line, released on 2026-12-25.

| Version | Focus | Release detail |
|---|---|---|
| `4.0.0` | Accounting and governance evidence | [Changelog](./CHANGELOG.md). Prior release detail lives in the same reference |
| `4.1.0` | Provider coverage, routing, cost attribution, Inspector Flow | [Changelog](./CHANGELOG.md) · [release plan](./docs/release-v4.1.md) |

Planned work and evidence gates are maintained in the [roadmap](./docs/roadmap.md).

## Runtime Intelligence

Current feature details are grouped under [What ships](#what-ships), with
implementation and evidence boundaries linked from the relevant guides.

## Install

| Language | Command | Docs |
|---|---|---|
| **Python** 3.10+ | `pip install gavio==4.1.0` | [packages/gavio-py](./packages/gavio-py/README.md) · [docs/packages/python.md](./docs/packages/python.md) |
| **JavaScript** (Node 18+) | `npm install gavio@4.1.0` | [packages/gavio-js](./packages/gavio-js/README.md) · [docs/packages/javascript.md](./docs/packages/javascript.md) |
| **Java** 17+ (Maven) | `io.github.manojmallick:gavio-core:4.1.0` plus interceptor artifacts as needed | [packages/gavio-java](./packages/gavio-java/README.md) · [docs/packages/java.md](./docs/packages/java.md) |

---

## Examples

Runnable examples live in [examples/](./examples/). Each row is the same
scenario implemented per SDK wherever that surface exists, so the APIs can be
compared side by side.

| # | Scenario | Python | JavaScript | Java | Needs a key? |
|---|---|---|---|---|---|
| 01 | Quickstart — PII redact + restore, audit, cost | [py](./examples/python/01-quickstart/) | [js](./examples/javascript/01-quickstart/) | [java](./examples/java/01-quickstart/) | no |
| 02 | Production gateway — audit, PII guard, timeout, retry | [py](./examples/python/02-production-gateway/) | [js](./examples/javascript/02-production-gateway/) | [java](./examples/java/02-production-gateway/) | optional |
| 03 | Custom scanner — write and test a `PiiScanner` | [py](./examples/python/03-custom-scanner/) | [js](./examples/javascript/03-custom-scanner/) | [java](./examples/java/03-custom-scanner/) | no |
| 04 | Production core stack — audit chain, PII, rate limit, guardrails, cache | [py](./examples/python/04-production-stack/) | [js](./examples/javascript/04-production-stack/) | [java](./examples/java/04-production-stack/) | no |
| 05 | Inspector & multi-agent tracing — waterfall, PII diff, agent DAG, sessions | [py](./examples/python/05-inspector/) | [js](./examples/javascript/05-inspector/) | [java](./examples/java/05-inspector/) | no |
| 06 | Policy Packs — core PII + FinTech + custom regex pack | [py](./examples/python/06-policy-packs/) | [js](./examples/javascript/06-policy-packs/) | [java](./examples/java/06-policy-packs/) | no |
| 07 | Tool Runtime — schema, freshness, conflicts, permissions, approvals, replay | [py](./examples/python/07-tool-runtime/) | [js](./examples/javascript/07-tool-runtime/) | [java](./examples/java/07-tool-runtime/) | no |
| 08 | Runtime Export — metadata-safe runtime events and JSONL export | [py](./examples/python/08-runtime-export/) | [js](./examples/javascript/08-runtime-export/) | [java](./examples/java/08-runtime-export/) | no |
| 09 | Prompt Registry + Evals — versioned templates and metadata-safe reports | [py](./examples/python/09-prompt-registry-evals/) | [js](./examples/javascript/09-prompt-registry-evals/) | [java](./examples/java/09-prompt-registry-evals/) | no |
| 12 | Domain Policy Pack Catalog — signed packs, overrides, suppression | [py](./examples/python/12-domain-policy-packs/) | [js](./examples/javascript/12-domain-policy-packs/) | [java](./examples/java/12-domain-policy-packs/) | no |
| 13 | Self-hosted Control Plane — UX v2, demo seed, runtime config, cached fallback | [py](./examples/python/13-control-plane/) | [js](./examples/javascript/13-control-plane/) | [java](./examples/java/13-control-plane/) | no |
| 14 | Production Trust Package — metadata-only release evidence bundle and verifier | [py](./examples/python/14-production-trust/) | [js](./examples/javascript/14-production-trust/) | [java](./examples/java/14-production-trust/) | no |
| 15 | Ecosystem integrations — compatibility matrix, metadata labels, adapter payloads, generated trust matrix, sample production apps | [py](./examples/integrations/) | [js](./examples/javascript/15-ecosystem-integrations/) | [java](./examples/java/15-ecosystem-integrations/) | no |
| 20 | Platform Runtime Profile — metadata-only readiness profile and deterministic gaps | [py](./examples/python/20-platform-runtime/) | [js](./examples/javascript/20-platform-runtime/) | [java](./examples/java/20-platform-runtime/) | no |
| 21 | Eval CI Gate — `gavio eval run`, prompt/eval links, baseline comparison, JSON/JUnit reports | [py](./examples/python/21-eval-ci-gate/) | [js](./examples/javascript/21-eval-ci-gate/) | [java](./examples/java/21-eval-ci-gate/) | no |
| 22 | Platform Feature Tour — privacy policy packs, cost governance, JSONL/OTel/metrics, prompt evals, tool runtime, trust/profile | [py](./examples/python/22-platform-feature-tour/) | [js](./examples/javascript/22-platform-feature-tour/) | [java](./examples/java/22-platform-feature-tour/) | no |
| 23 | Prompt Registry v2 — signed manifests, semver selectors, approvals, metadata-safe diffs | [py](./examples/python/23-prompt-registry-v2/) | [js](./examples/javascript/23-prompt-registry-v2/) | [java](./examples/java/23-prompt-registry-v2/) | no |
| 24 | Enterprise Admin v2 — scoped admin keys, rollout approvals, audit export, retention controls | [py](./examples/python/24-enterprise-admin-v2/) | [js](./examples/javascript/24-enterprise-admin-v2/) | [java](./examples/java/24-enterprise-admin-v2/) | no |
| 25 | Platform Workflow Release — unified prompt/eval/policy/trust/runtime-profile release artifact | [py](./examples/python/25-platform-workflow-release/) | [js](./examples/javascript/25-platform-workflow-release/) | [java](./examples/java/25-platform-workflow-release/) | no |
| 26 | Loop Guard — stop a runaway agent at 25 steps or a cost cap | [py](./examples/python/26-loop-guard/) | [js](./examples/javascript/26-loop-guard/) | [java](./examples/java/26-loop-guard/) | no |
| 28 | Classifier Judge + Fallback — rubric-based classification, fallback, and metadata-only audit evidence | [py](./examples/python/28-classifier-judge/) | [js](./examples/javascript/28-classifier-judge/) | [java](./examples/java/28-classifier-judge/) | no |
| 29 | Criteria Judge + Rubric Results — per-criterion verdicts, reasons, and fallback | [py](./examples/python/29-criteria-judge/) | [js](./examples/javascript/29-criteria-judge/) | [java](./examples/java/29-criteria-judge/) | no |
| 30 | Pairwise Prompt Gate — compare candidate and previous prompt versions with randomized judge order | [py](./examples/python/30-pairwise-prompt-gate/) | [js](./examples/javascript/30-pairwise-prompt-gate/) | [java](./examples/java/30-pairwise-prompt-gate/) | no |
| 31 | Task records and per-agent task budgets — give planner and coder separate caps within one root run, then inspect per-task totals | [py](./examples/python/31-task-record/) | [js](./examples/javascript/31-task-record/) | [java](./examples/java/31-task-record/) | no |
| 32 | Data residency — declare endpoint regions, allow EU requests, and audit blocked non-EU routing | [py](./examples/python/32-data-residency/) | [js](./examples/javascript/32-data-residency/) | [java](./examples/java/32-data-residency/) | no |
| 33 | Residency Evidence Report — summarize and verify a UTC period from a complete audit chain | [py](./examples/python/33-residency-evidence-report/) | [js](./examples/javascript/33-residency-evidence-report/) | [java](./examples/java/33-residency-evidence-report/) | no |
| 34 | EU Compliance Catalogue — inspect scoped article mappings and verify the shared catalogue digest | [py](./examples/python/34-compliance-catalogue/) | [js](./examples/javascript/34-compliance-catalogue/) | [java](./examples/java/34-compliance-catalogue/) | no |
| 35 | Compliance Evidence Export — build and verify a framework-period index from a catalogue and residency Trust Bundle | [py](./examples/python/35-compliance-evidence-export/) | [js](./examples/javascript/35-compliance-evidence-export/) | [java](./examples/java/35-compliance-evidence-export/) | no |
| 36 | Compliance Gap Report — list per-article evidence gaps from a catalogue and Platform Runtime Profile | [py](./examples/python/36-compliance-gap-report/) | [js](./examples/javascript/36-compliance-gap-report/) | [java](./examples/java/36-compliance-gap-report/) | no |
| 37 | DORA Provider Register — export observed provider rows for B_05.01 from verified metadata and runtime events | [py](./examples/python/37-dora-provider-register/) | [js](./examples/javascript/37-dora-provider-register/) | [java](./examples/java/37-dora-provider-register/) | no |
| 38 | Cost Governance Evidence — fictional exact pricing, attempt-level reconciliation, fallback, refusal, cache hit, unresolved usage, late correction, and replay idempotency | [py](./examples/python/38-cost-governance-evidence/) | [js](./examples/javascript/38-cost-governance-evidence/) | [java](./examples/java/38-cost-governance-evidence/) | no |
| 39 | Strict Budget Reservations — in-memory concurrent holds, exact settlement, and explicit bound limits | [py](./examples/python/39-strict-budget-reservations/) | [js](./examples/javascript/39-strict-budget-reservations/) | [java](./examples/java/39-strict-budget-reservations/) | no |
| 40 | Shared Budget Journal — reopen a reservation and settle it from another SDK on the same host | [py](./examples/python/40-shared-budget-journal/) | [js](./examples/javascript/40-shared-budget-journal/) | [java](./examples/java/40-shared-budget-journal/) | no |
| 41 | Loop Progress Governance — allow declared progress, stop stalled repeated actions, record a blocked decision, and recover | [py](./examples/python/41-loop-progress-governance/) | [js](./examples/javascript/41-loop-progress-governance/) | [java](./examples/java/41-loop-progress-governance/) | no |
| 42 | Persisted Cost Attribution — group exact modeled spend by dispatched provider attempt and preserve fallback and missing-coverage evidence | [py](./examples/python/42-cost-attribution-report/) | [js](./examples/javascript/42-cost-attribution-report/) | [java](./examples/java/42-cost-attribution-report/) | no |
| 43 | AWS Bedrock Converse — offline payload preview, explicit live-call opt-in, token usage, request ID, and residency policy | [py](./examples/python/43-bedrock-converse/) | [js](./examples/javascript/43-bedrock-converse/) | [java](./examples/java/43-bedrock-converse/) | optional |
| 44 | Mistral Chat and Token Accounting — offline native payload preview, explicit live-call opt-in, token usage, cost assessment, request ID, text streaming, and region caveats | [py](./examples/python/44-mistral-chat/) | [js](./examples/javascript/44-mistral-chat/) | [java](./examples/java/44-mistral-chat/) | optional |
| 45 | Self-hosted vLLM and TGI — scripted local call, token tracking, unknown self-hosted pricing, live opt-in, and engine limits | [py](./examples/python/45-self-hosted-vllm-tgi/) | [js](./examples/javascript/45-self-hosted-vllm-tgi/) | [java](./examples/java/45-self-hosted-vllm-tgi/) | no |
| 46 | Policy Routing and Fallback — deterministic selection, capability/residency/estimate filters, retries, circuit-aware fallback, and Inspector attempts | [py](./examples/python/46-policy-routing/) | [js](./examples/javascript/46-policy-routing/) | [java](./examples/java/46-policy-routing/) | no |
| 47 | PostgreSQL Shared Strict Budget — optional database-backed reservations, exact settlement, and shared totals across SDKs | [py](./examples/python/47-postgres-strict-budget/) | [js](./examples/javascript/47-postgres-strict-budget/) | [java](./examples/java/47-postgres-strict-budget/) | no |
| 48 | MCP Governance Across Replicas — interleaved allow/deny decisions, request-scoped state, redaction, and metadata-only audit collection | [py](./examples/python/48-mcp-multi-replica/) | [js](./examples/javascript/48-mcp-multi-replica/) | [java](./examples/java/48-mcp-multi-replica/) | no |
| 49 | PDF PII Masking Contract — normalized page regions, fail-closed masking, and sanitized bytes at a PDF-capable adapter | [py](./examples/python/49-pdf-pii-mask/) | [js](./examples/javascript/49-pdf-pii-mask/) | [java](./examples/java/49-pdf-pii-mask/) | no |
| 50 | Streaming PII Judge — detect an IBAN across chunks, cancel provider generation, and emit only a safe prefix | [py](./examples/python/50-streaming-pii-judge/) | [js](./examples/javascript/50-streaming-pii-judge/) | [java](./examples/java/50-streaming-pii-judge/) | no |
| 51 | Provider Rate-Limit Feedback — honor a scripted 429 reset hint, pace retries, and show the retry outcome | [py](./examples/python/51-provider-rate-limit-feedback/) | [js](./examples/javascript/51-provider-rate-limit-feedback/) | [java](./examples/java/51-provider-rate-limit-feedback/) | no |

Example 02 uses a real provider if `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` is
set; otherwise it falls back to the mock provider. Examples 43 and 44 remain
offline unless their explicit live-call opt-ins are set. Example 45 uses a
scripted local server by default and requires `GAVIO_SELF_HOSTED_LIVE=1` before
it contacts a running vLLM or TGI endpoint. Example 46 uses scripted adapters
and does not contact a provider. Example 48 uses two local interceptor
configurations to demonstrate replica-scoped MCP decisions and metadata-only
audit collection. The other examples run without provider credentials.
Example 49 uses synthetic scanner and masker doubles. Its opaque byte fixtures
are not valid PDFs; it demonstrates the request boundary rather than OCR or
real PDF redaction.
Example 50 uses a scripted local stream. It verifies cancellation at a split
IBAN and emits only the safe prefix before reporting a policy error.

---

## Packages

Gavio is a monorepo. Each SDK is independently versioned-in-lockstep and
published to its native registry.

### 🐍 Python — `gavio` (PyPI)

The **reference implementation**. Async-first (`await gw.complete(...)`), sync
wrapper (`complete_sync`), full type hints + `py.typed`. Zero mandatory deps;
optional extras include `gavio[redis]`, `gavio[presidio]`, `gavio[otel]`,
`gavio[elasticsearch]`, `gavio[pgvector]`, and `gavio[ocr]`.

```bash
pip install gavio==4.1.0
```

→ **[Full Python guide](./docs/packages/python.md)** · [package README](./packages/gavio-py/README.md)

### 🟨 JavaScript / TypeScript — `gavio` (npm)

Written in TypeScript, ships full type definitions, **dual ESM + CJS build**
with per-subpath `exports` for tree-shaking. Native `fetch`, `node:crypto`.
Node 18+, Deno, Bun.

```bash
npm install gavio@4.1.0
```

→ **[Full JavaScript guide](./docs/packages/javascript.md)** · [package README](./packages/gavio-js/README.md)

### ☕ Java — `io.github.manojmallick:gavio-*` (Maven Central)

Multi-artifact Maven project: `gavio-core` plus one artifact per interceptor
family (`gavio-interceptor-pii`, `-audit`, `-reliability`, `-cache`,
`-governance`, `-guardrails`, `-metrics`, `-quality`), one per provider
(`gavio-provider-openai`, `-anthropic`, `-gemini`, `-discovery-engine`,
`-azure`, `-openrouter`, `-ollama`), and `gavio-testing`. Immutable records + builders,
`CompletableFuture` async, Java 17+.

Quickstart stack:

```xml
<dependency>
  <groupId>io.github.manojmallick</groupId>
  <artifactId>gavio-core</artifactId>
  <version>4.1.0</version>
</dependency>
<dependency>
  <groupId>io.github.manojmallick</groupId>
  <artifactId>gavio-interceptor-pii</artifactId>
  <version>4.1.0</version>
</dependency>
<dependency>
  <groupId>io.github.manojmallick</groupId>
  <artifactId>gavio-interceptor-audit</artifactId>
  <version>4.1.0</version>
</dependency>
```

→ **[Full Java guide](./docs/packages/java.md)** · [package README](./packages/gavio-java/README.md)

---

## What ships

Every feature below lands in **all three SDKs in lockstep**, at the same version,
gated by the same [shared test vectors](./test-vectors/).

### 🔒 Privacy & security

| Feature | ID | Since |
|---|---|---|
| PII Guard — Email, IBAN·mod-97, BSN·11-proef, CreditCard·Luhn, Phone, IP, SSN | `F-SEC-01` | 0.1.0 |
| Secret scanner — API keys, AWS `AKIA`, GitHub tokens, JWT, PEM, DB URLs | `F-SEC-04` | 0.1.0 |
| Prompt-injection defense — pattern corpus + optional semantic similarity | `F-SEC-05` | 0.2.0 |
| Embedding call guard — `gw.embed(texts)` runs the same PII pipeline before embedding APIs | `F-SEC-10` | 0.9.0 |
| Policy Pack architecture — core/FinTech manifests and custom regex-rule packs | `F-PACK-01/02/05` | 0.12.0 |
| Policy Pack Catalog — signed domain packs, load-by-name/path APIs, overrides, false-positive suppression | `F-PACK-01/02/05` | 1.6.0 |

### 🔁 Reliability

| Feature | ID | Since |
|---|---|---|
| Retry (exp backoff + jitter), Fallback chain, Timeout | `F-REL-01/02/07` | 0.1.0 |
| Circuit breaker, Load balancer (weighted round-robin) | `F-REL-03/04` | 0.2.0 |
| Streaming reliability — buffer response before post-interceptors run | `F-REL-06` | 0.3.0 |
| Loop guard — stop a runaway agent per root run: max steps, cost, wall time and repeated tool calls; stop, fall back or dry-run; progress signals, explicit blocked status and audit evidence. **Python, JavaScript and Java** | `F-REL-09` | 3.2.1 |

### 💰 Cost & governance

| Feature | ID | Since |
|---|---|---|
| Per-request `cost_usd` tracking (all providers) | `F-GOV-01` | 0.1.0 |
| Budget caps (soft/hard), rate limiting, model RBAC | `F-GOV-02/03/04` | 0.2.0 |
| **Cost-optimiser routing** — reroute simple prompts to a cheaper model | `F-GOV-06` | **0.5.0** |
| **Cost Intelligence** — tenant/feature/user attribution, cost reports, retry overhead, cache savings, scoped budget fallback | `F-COST-01/02/04` | **0.11.0** |
| **Cost Governance v2** — policy/decision contracts, projected-spend controls, fallback/downgrade/dry-run actions, budget-aware reports | `F-COST-05` | **1.2.0** |
| Per-agent task budgets, scoped by root run and agent | `F-AGT-02` | 3.3.0 |

### ⚡ Caching

| Feature | ID | Since |
|---|---|---|
| Semantic + exact cache (cosine + SHA-256), in-memory backends | `F-CACHE-01/02/03` | 0.2.0 |
| Redis distributed backend (shared hits across processes, zero-dep RESP2) | `F-CACHE-04` | 0.4.0 |

### 📊 Observability & quality

| Feature | ID | Since |
|---|---|---|
| Audit interceptor + `AuditRecord` (SHA-256 hashes), stdout sink | `F-OBS-01/05` | 0.1.0 |
| Hash-chain (tamper-evident) audit, multi-agent DAG trace | `F-OBS-02/03` | 0.2.0 |
| Prompt lineage (template + variables + RAG sources) | `F-OBS-04` | 0.3.0 |
| Prometheus metrics (zero-dep text exposition) | `F-OBS-08` | 0.3.0 |
| OpenTelemetry-style span exporter and JSONL conversion | `F-OBS-07` | 1.3.0 |
| Prompt Registry + Evals — versioned templates, pass/fail cases, output hashes | `F-EVAL-01/02` | 1.4.0 |
| Semantic eval judges — classifier fallback, criteria and pairwise judges, batching, caching, calibration, and hash-chained audit evidence | `F-EVAL-06`–`F-EVAL-13` | 3.3.0 |
| Agent trajectory assertions and task result judge in prompt evals | `F-AGT-03/04` | 3.3.0 |
| Eval Runner + CI Gates — `gavio eval run`, YAML/JSON suites, baseline comparison, JSON/JUnit reports | `F-EVAL-03` | 2.1.0 |
| Prompt Registry v2 — signed manifests, semver selectors, approval metadata, metadata-safe diffs | `F-EVAL-04` | 2.2.0 |
| Eval + Prompt Workflow — prompt/eval links, per-version gates, triage metadata, release bundles | `F-EVAL-05` | 2.4.0 |
| Guardrails — JSON-schema + regex allow/deny | `F-QUA-01/02` | 0.2.0 |
| Composite risk scoring (PII + guardrail + injection signals) | `F-QUA-06` | 0.3.0 |
| JSONL audit sink (`jsonl://<path>`) — the store the production dashboard reads | `F-DX-08` | 0.7.0 |

### 🔬 Inspector

| Feature | ID | Since |
|---|---|---|
| Dev-time visualizer — live traces (SSE), waterfalls, PII diffs, pipeline lints, embedded UI | `F-DX-09/10` | 0.6.0 |
| Agent call graphs + session views (`/api/dag`, `/api/sessions`) | `F-OBS-10` | 0.7.0 |
| Root-run TaskRecords — per-task outcome, cost, tokens, call latency, tool counts, retries; `/api/tasks`, Tasks tab, and Python cost report | `F-AGT-01` | 3.3.0 |
| Agent Flow — app-side tool, memory, and approval spans joined with model calls by root run; `/api/operations`, Flow tab, content-free `AgentOperation` records | `F-DX-10` | v4.1.0 |
| Trace replay & edit-resend (full capture mode only) | `F-DX-11` | 0.7.0 |
| Read-only production dashboard — RED stats, hash-chain verifier, `gavio inspect --store` | `F-DX-08` | 0.7.0 |
| Export any trace as a PII-sanitized `GavioTestKit` test / test vector | `F-DX-12` | 0.7.0 |
| Overhead benchmarks with CI-enforced budget (<1% metadata / <5% full p50) | `F-DX-09` | 0.8.0 |
| Interceptor-chain overhead benchmark — fixed-seed Python/JS/Java harnesses and a validated `benchmarks/latest.json` ([results](./benchmarks/RESULTS.md), [reproduce](./benchmarks/chain-overhead/REPRODUCE.md)) | `F-TRUST-02` | 3.2.0 |
| Cost reports — `/api/cost-report`, top spend dimensions, retry overhead, cache savings | `F-COST-02` | 0.11.0 |

### 🛠️ Developer experience & providers

| Feature | ID | Since |
|---|---|---|
| Dev mode, dry-run mode, `GavioTestKit` | `F-DX-01/02/03` | 0.1.0 |
| OpenAI drop-in shim, config loader | `F-DX-04/05` | 0.2.0 |
| Runtime context fields — `tenant`, `feature`, `cost`, `retry`, `tools`, `policy` | `F-RT-01` | 0.13.0 |
| AI Request Runtime / Inspector positioning | `F-DOC-V4` | 0.13.0 |
| Tool Runtime — schema validation, freshness, conflict detection, provenance | `F-TOOL-01/02/03/04` | 0.14.0 |
| Tool Runtime v2 — registry-backed permissions, approval gates, replay, MCP metadata | `F-TOOL-05/06/07/08` | 1.5.0 |
| Normalised tool calling — one `ToolCall` / `ToolResult` model across OpenAI, Azure OpenAI, OpenRouter, Anthropic, Gemini, and Ollama; tool arguments pass through PII and secret scanning. **Python in 3.2.0; JavaScript and Java in 3.2.1** | `F-ADP-03` | 3.2.0 / 3.2.1 |
| Self-hosted Control Plane — runtime config, policy rollout, budget config, audit search, snapshots | — | 1.7.0 |
| Control Plane Persistence — SQLite migrations, Postgres adapter path, durable runtime/admin records | `F-CP-01` | 2.3.0 |
| Enterprise Admin v2 — OIDC/SAML-lite metadata, scoped admin keys, rollout approvals, audit export, retention controls | `F-ADMIN-02` | 2.6.0 |
| Control Plane UX v2 — admin UI, overview, demo seed, workflow release import, richer filters | `F-CP-02` | 3.1.0 |
| Production Trust Package — metadata-only release evidence bundle and verifier | `F-TRUST-01` | 1.8.0 |
| Ecosystem integration catalog — compatibility matrix, metadata helpers, JS subpath, and offline recipes | `F-INT-01` | 1.9.0 |
| Ecosystem adapter payloads — dependency-light payload fragments for LiteLLM, promptfoo, Langfuse, OpenLIT, LangChain, LangGraph, and Vercel AI SDK | `F-INT-02` | 2.5.0 |
| Ecosystem Trust Package — integration conformance tests, generated compatibility matrix, and sample production apps | `F-INT-03` | 2.7.0 |
| Framework runtime bridges — LangChain/LangGraph, Spring AI, Vercel AI SDK, and LlamaIndex integrations with tested compatibility notes | `F-INT-04/05/06` | v4.2 development |
| Platform Runtime Profile — metadata-only readiness score, platform surfaces, evidence, and gap checks | `F-PLAT-01` | 2.0.0 |
| Platform Workflow Release — unified prompt/eval/policy/trust/runtime-profile release artifacts | `F-PLAT-02` | 3.0.0 |
| Stable release gate — lockstep version checks, release hygiene, API stability and LTS policy | — | 1.0.0 |
| Runtime event/export contract — metadata-safe JSONL exporters and integration recipes | `F-EXP-01` | 1.1.0 |
| Cost Governance v2 CLI — `gavio cost report` over JSONL records and budget policies | `F-COST-05` | 1.2.0 |
| OTel conversion CLI — `gavio events convert --to otel-json` over runtime event JSONL | `F-OBS-07` | 1.3.0 |
| **Providers** — OpenAI · Anthropic · Gemini · Azure OpenAI · Ollama · Mock (all stdlib HTTP, no vendor SDKs) | — | 0.1–0.2 |
| **Google Vertex AI Search / Discovery Engine adapter** — answer/search modes with grounding metadata in all three SDKs | `F-ADP-05` | 3.3.0 |
| **OpenRouter provider adapter** — direct OpenAI-compatible integration with attribution headers | `F-ADP-02` | 0.13.0 |
| **AWS Bedrock Converse adapter** — bearer-key non-streaming calls, request-aware region policy, tool and usage mapping | `F-ADP-04` | Merged in PR #186; live AWS and billing evidence remain open |
| **Mistral La Plateforme adapter** — native Chat Completions, function calls, text streaming, and official EU/US inference endpoint declarations | `F-ADP-06` | v4.1.0; live-provider and billing evidence remain open |
| **Self-hosted vLLM and TGI adapters** — OpenAI-compatible chat completions and text streaming, tool calls on complete, operator-declared endpoint regions | `F-ADP-07` | v4.1.0; narrow vLLM v0.36.0 ARM64 and TGI v3.3.7 x86_64 CPU smokes passed with Qwen2.5-0.5B-Instruct; claims remain limited to tested pairs |
| **Policy routing and bounded fallback** — deterministic weighted selection, capability/residency/estimated-cost filters, transient retries, circuit breaking, and Inspector attempt records | `F-ROUTE-01/02` | v4.1.0; shared vectors and local fault-injection checks pass |
| Persisted cost attribution from runtime-event JSONL | B1 | v4.1.0; modeled event-window data, not invoice reconciliation |

Conformance-tested across all three SDKs on every push and PR
([`ci.yml`](./.github/workflows/ci.yml) runs Python 3.10–3.12, Node 18/20/22,
Java 17/21). Per-release test totals are in the [CHANGELOG](./CHANGELOG.md); see
the [interceptors guide](./docs/interceptors.md) for every built-in interceptor.

---

## Design principles

- **P1 · Interface-first** — every feature is a public interface you can swap or extend.
- **P2 · Interceptor chain** — pre/post hooks, explicit composition, no hidden magic.
- **P3 · Provider-agnostic** — no provider-specific code leaks into your app.
- **P4 · Zero infra in dev** — `dev_mode` runs everything in-process.
- **P5 · Audit by default** — opt-out, not opt-in.
- **P6 · Embeddable library** — runs in-process, no sidecar or proxy required.
- **P7 · Dry-run first** — log what *would* happen without blocking.
- **P8 · Typed everywhere** — TS generics, Python hints, Java generics.

---

## Documentation

| Doc | What |
|---|---|
| [docs/getting-started.md](./docs/getting-started.md) | 5-minute quickstart, all three languages |
| [docs/cli.md](./docs/cli.md) | The `gavio` command-line tools with tested examples |
| [docs/configuration.md](./docs/configuration.md) | Provider keys, Inspector settings, cache directory, audit and event output |
| [docs/troubleshooting.md](./docs/troubleshooting.md) | Fixes for common setup, Inspector and CLI problems |
| [docs/architecture.md](./docs/architecture.md) | Request lifecycle, the interceptor chain, data model |
| [docs/interceptors.md](./docs/interceptors.md) | Every built-in interceptor + writing your own |
| [docs/inspector.md](./docs/inspector.md) | The Inspector: dev visualizer, agent DAGs, replay, production dashboard |
| [docs/runtime-events.md](./docs/runtime-events.md) | Runtime event/export contract and JSONL exporter |
| [docs/prompt-registry-evals.md](./docs/prompt-registry-evals.md) | Prompt Registry templates and metadata-safe eval reports |
| [docs/control-plane.md](./docs/control-plane.md) | Self-hosted Control Plane UI, runtime config, policy rollout, budget config, workflow releases, and audit search |
| [docs/trust-package.md](./docs/trust-package.md) | Production trust bundle threat model, privacy boundary, and SDK APIs |
| [docs/integrations.md](./docs/integrations.md) | How Gavio fits beside gateway, observability, and eval tools |
| [docs/platform-runtime.md](./docs/platform-runtime.md) | Platform runtime readiness profile, metadata-only posture checks, and SDK APIs |
| [docs/platform-workflow-release.md](./docs/platform-workflow-release.md) | Unified prompt, eval, policy, trust, and runtime-profile release artifacts |
| [docs/otel-mapping.md](./docs/otel-mapping.md) | InspectorEvent → OpenTelemetry spans · [Grafana dashboard](./docs/grafana/gavio-dashboard.json) |
| [docs/packages/](./docs/packages/) | Deep guide per SDK |
| [examples/](./examples/) | Runnable example projects in all three languages |
| [spec/](./spec/) | Canonical JSON Schema data model |
| [test-vectors/](./test-vectors/) | Shared cross-SDK conformance cases |
| [STABILITY.md](./STABILITY.md) | API stability, LTS policy, and stable release gate |
| [docs/roadmap.md](./docs/roadmap.md) | Roadmap v3.2 → v5.0: proof, semantic eval, agents, EU compliance, ecosystem |
| [DEPRECATIONS.md](./DEPRECATIONS.md) | Ledger of deprecated APIs and their removal targets |
| [RELEASING.md](./RELEASING.md) | How releases are cut (PyPI + Maven Central + npm) |
| [CONTRIBUTING.md](./CONTRIBUTING.md) | Contribution guide + PR requirements |

---

## Repository layout

```
gavio/
├── spec/                     canonical data model (JSON Schema)
├── test-vectors/             shared cases every SDK must pass
├── packages/
│   ├── gavio-py/             Python SDK  (PyPI: gavio)
│   ├── gavio-js/             JS/TS SDK   (npm: gavio)
│   └── gavio-java/           Java SDK    (Maven: io.github.manojmallick:gavio-*)
├── examples/                 runnable cross-SDK examples
├── docs/                     documentation
└── .github/workflows/        ci.yml (test all 3) · release.yml (publish all 3)
```

---

## License

[MIT](./LICENSE) © 2026 Manoj Mallick

---

<div align="center">

MIT © 2026 [Manoj Mallick](https://github.com/manojmallick) · Made in Amsterdam 🇳🇱

</div>
