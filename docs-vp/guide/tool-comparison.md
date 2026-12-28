---
description: "An evidence-based capability comparison of Gavio, LiteLLM, Portkey, Langfuse, and Guardrails AI across ten categories."
---

# AI runtime tools comparison

**Snapshot date: 2026-12-25.** This is a capability-fit review of Gavio and the
four tools from the earlier comparison. It uses public product documentation and
the Gavio repository. It is not a production bake-off, security assessment, or
independent compliance audit.

Gavio has two columns. `Gavio 3.3.0` describes the previous published package,
while `Gavio v4.0.0` scores the release published on 2026-12-25. The v4 scores
are conditional where independent evidence remains open. Cost accounting
remains at 3 until shared-store concurrency and performance evidence close the
gap exposed by the local journal pilot.

## Scores

Scores use a 1–5 scale. One means little documented coverage, three means
useful coverage with visible gaps, four means broad documented coverage across
the target use cases, and five means category-leading or unusually broad
coverage. Categories have equal weight because no category weights were
supplied. Scores are informed judgment from the cited product surfaces, not
measured head-to-head results.

| Category | Gavio 3.3.0 | Gavio v4.0.0 | LiteLLM | Portkey | Langfuse | Guardrails AI |
|---|---:|---:|---:|---:|---:|---:|
| Policy enforcement and guardrails | 4 | 4 | 4 | 5 | 4 | 4 |
| Provider breadth | 2 | 2 | 5 | 5 | 4 | 1 |
| Routing and failover | 2 | 2 | 5 | 5 | 4 | 1 |
| Observability and tracing | 3 | 4 | 3 | 4 | 5 | 1 |
| Evaluation and quality workflows | 4 | 4 | 2 | 2 | 5 | 2 |
| Cost accounting and budgets | 3 | 3 | 5 | 5 | 4 | 1 |
| Agent and tool governance | 4 | 4 | 4 | 5 | 4 | 1 |
| Regulatory evidence artifacts | 2 | 4 | 2 | 2 | 3 | 1 |
| Deployment and data control | 3 | 4 | 5 | 4 | 5 | 4 |
| Ecosystem and integrations | 3 | 3 | 5 | 5 | 5 | 3 |
| **Equal-weight mean** | **3.0 / 5** | **3.4 / 5** | **4.0 / 5** | **4.2 / 5** | **4.3 / 5** | **1.9 / 5** |

## What the scores say

- **Gavio** is strongest when an application needs embedded policy checks,
  agent-level records, and reviewable evidence across Python, JavaScript, and
  Java. The v4 work adds strict per-attempt budget reservations,
  cost-reconciliation reports, residency evidence, compliance exports, and
  progress-aware loop decisions. Provider breadth and routing remain its main
  product gaps. Its file journal is same-host only and replays its history on
  each operation. The local pilot is not production-performance evidence.
- **LiteLLM** leads provider breadth, gateway routing, identity-scoped spend
  limits, and self-hosted gateway operations. Its current docs describe 100+
  providers plus MCP and A2A support. Evaluation and article-level regulatory
  evidence are smaller parts of the reviewed product surface.
- **Portkey** scores strongly for provider choice, conditional routing,
  fallbacks, observability, budgets, guardrails, and MCP tool provisioning. Its
  documented Promptfoo integration supports evaluation workflows, but the
  reviewed docs do not show a first-party end-to-end evaluation platform on the
  same depth as Langfuse.
- **Langfuse** now combines tracing and evaluation with a first-party AI
  Gateway, provider routing, budgets, guardrails, MCP routing, and self-hosted
  deployment. This is a significant change from the earlier comparison, where
  it had a low provider-routing score. Its regulatory score reflects general
  audit and deployment controls. Article-level evidence exports are not
  documented in the reviewed feature set.
- **Guardrails AI** is a focused validator and guardrail library. Its Hub
  provides reusable validators for concerns such as PII leakage. The reviewed
  product surface does not document broad provider routing, budgets,
  end-to-end traces, or regulatory evidence exports.

The means are summaries, not universal rankings. LiteLLM or Portkey fit teams
that prioritize broad model access and gateway controls. Langfuse fits teams
that prioritize traces, evaluations, and the AI engineering feedback loop.
Gavio is a closer fit for teams prioritizing embedded cross-SDK governance and
reviewable regulatory evidence, after the v4 evidence and review gates are met.

## Similarity and uniqueness indexes

These indexes compare the ten-category score profiles above. They do not measure
source-code similarity, feature originality, or intellectual-property
uniqueness. The scale is ordinal and the result depends on the selected
categories and equal weighting.

Similarity is calculated as `100 × (1 − mean absolute score difference ÷ 4)`.
The divisor 4 is the largest possible difference between two scores on the
1–5 scale. The uniqueness index is `100 − mean similarity` across the four
competitors. A higher index means Gavio's score profile is less like the
competitor set overall.

| Compared profile | Gavio 3.3.0 similarity | Gavio v4.0.0 similarity | Gavio v4.2 target similarity |
|---|---:|---:|---:|
| LiteLLM | 65.0% | 60.0% | 75.0% |
| Portkey | 60.0% | 60.0% | 75.0% |
| Langfuse | 67.5% | 72.5% | 87.5% |
| Guardrails AI | 67.5% | 62.5% | 47.5% |
| **Mean similarity** | **65.00%** | **63.75%** | **71.25%** |
| **Uniqueness index** | **35.00%** | **36.25%** | **28.75%** |

Langfuse is the closest score profile for both conditional v4 and the v4.2
target. The all-4 target has 87.5% similarity to Langfuse and a 28.75% uniqueness
index. Its lower index means the category scores would resemble the broader
platforms more closely as Gavio closes gaps. It says nothing about code
originality.

## Roadmap to 4/5 or higher in every category

The v4.0 score is now 3.4/5. I lowered cost and budget governance from 4 to 3
because the local file-journal pilot has high tail latency, replays a growing
history on each operation, and does not prove atomic reservations across
processes. A shared-store implementation and the full benchmark are required
before that category returns to 4.

| Release target | Main score changes | Target equal-weight mean |
|---|---|---:|
| v4.0.0 | Current conditional score. Provider breadth 2, routing 2, cost and budgets 3, ecosystem 3 | 3.4 / 5 |
| v4.1 | Conditional target: provider breadth 2 → 4 and routing 2 → 4. PR #184 accepted the six-path B2 baseline, Bedrock merged in PR #186, and Mistral merged in PR #188. Main contains eight inference paths. The working-tree candidate adds the ninth vLLM/TGI path and routing/failover. Keep the 3.8 target conditional until the candidate merges and its release gates pass | 3.8 / 5 |
| v4.2 | Cost and budgets 3 → 4, ecosystem 3 → 4, and evidence gates keep the other six categories at 4 | 4.0 / 5 |
| v5.0 | Plugin SDK, conformance kit, registry, and outside maintainers sustain and extend the 4/5 floor | At least 4.0 / 5 |

These are roadmap targets, not scores for current code. The category-by-category
acceptance evidence is in the [roadmap score gates](./roadmap.md#score-gates-for-a-45-minimum).
Re-score Gavio only after the release evidence is published, using the same
rubric and current documentation for every tool.

## Evidence and sources

- Gavio: [roadmap](./roadmap), [package guides](https://github.com/manojmallick/gavio/tree/main/docs/packages),
  [Inspector guide](./inspector), and [examples index](https://github.com/manojmallick/gavio/blob/main/examples/README.md).
- LiteLLM: [provider catalog](https://docs.litellm.ai/docs/providers),
  [gateway overview](https://docs.litellm.ai/docs/simple_proxy),
  [budgets](https://docs.litellm.ai/docs/proxy/ai_tool_budgets),
  [MCP gateway](https://docs.litellm.ai/docs/mcp/), and
  [MCP permissions](https://docs.litellm.ai/docs/proxy/access_management/mcp).
- Portkey: [feature overview](https://portkey.ai/docs/introduction/feature-overview),
  [AI Gateway](https://portkey.ai/docs/product/ai-gateway),
  [observability](https://portkey.ai/docs/product/observability),
  [guardrail integrations](https://portkey.ai/docs/aigw/integrations/guardrails/bring-your-own-guardrails),
  [MCP tool provisioning](https://portkey.ai/docs/aigw/product/mcp-gateway/tool-provisioning), and
  [Promptfoo evaluation integration](https://portkey.ai/docs/aigw/integrations/libraries/promptfoo).
- Langfuse: [AI Gateway overview](https://langfuse.com/docs/gateway/overview),
  [budgets](https://langfuse.com/docs/gateway/features/budgets),
  [guardrails](https://langfuse.com/docs/gateway/features/guardrails),
  [tracing](https://langfuse.com/docs/gateway/features/tracing),
  [routing and failover](https://langfuse.com/docs/gateway/features/virtual-models),
  [evaluation](https://langfuse.com/docs/evaluation/overview), and
  [self-hosted feature set](https://langfuse.com/pricing-self-host).
- Guardrails AI: [Hub](https://guardrailsai.com/guardrails/docs/concepts/hub)
  and [validator installation guide](https://guardrailsai.com/hub/keys).

Review vendor docs again before using these values in a purchase decision.
