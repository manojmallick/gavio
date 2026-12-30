# Architecture

Gavio is a thin, deterministic pipeline around a provider call. Understanding
three things — the **chain**, the **context**, and the **data model** — is enough
to use or extend any part of it.

- [Request lifecycle](#request-lifecycle)
- [The interceptor chain (onion model)](#the-interceptor-chain-onion-model)
- [Executor policies (retry / timeout / fallback)](#executor-policies)
- [InterceptorContext](#interceptorcontext)
- [Data model](#data-model)
- [Provider adapters](#provider-adapters)

---

## Request lifecycle

```
  gw.complete(messages, agent_id, …)
        │
        ▼
  build GavioRequest  ── assign trace_id (UUID v7, time-sortable)
        │
        ▼
  ┌──────────────────────────── InterceptorChain ────────────────────────────┐
  │  before()  in registration order   →   PiiGuard, Audit, …               │
  │        │                                                                  │
  │        ▼                                                                  │
  │  ┌── executor policies (wrap the provider call) ──┐                       │
  │  │   Retry( Timeout( Fallback( provider ) ) )      │                      │
  │  └─────────────────────────────────────────────────┘                     │
  │        │                                                                  │
  │        ▼                                                                  │
  │  after()  in REVERSE order          →   …, PiiRestore, Audit             │
  └───────────────────────────────────────────────────────────────────────────┘
        │
        ▼
  GavioResponse  (content, cost, usage, interceptors_fired, audit)
```

The rule of thumb: **`before` runs left-to-right, `after` runs right-to-left**
(an onion). Register PII Guard before Audit so the audit record sees the
redacted prompt hash, never raw PII.

---

## The interceptor chain (onion model)

An interceptor implements up to three hooks (all optional except `name`):

| Hook | When | Purpose |
|---|---|---|
| `before(request, ctx)` | pre-call, in order | inspect/modify the request, or raise to abort |
| `after(response, ctx)` | post-call, reverse order | inspect/modify the response |
| `on_error(error, ctx)` | on any failure | observe; the error still propagates |

`dry_run_safe` (default `true`) controls whether the interceptor runs in
dry-run mode. If any `before` raises, the call aborts and every interceptor's
`on_error` fires.

---

## Executor policies

Retry, timeout, and fallback can't be plain `before`/`after` hooks — they need to
**re-invoke** (or race) the provider call. They implement `ExecutorPolicy`
(`around(request, ctx, call_next)`), and the Gateway composes them *around* the
provider executor, **first-registered = outermost**:

```
.use(RetryInterceptor)      ← outermost: retries the whole thing
.use(TimeoutPolicy)         ← each attempt gets its own timeout
.use(FallbackChain)         ← innermost: swaps provider on failure
```

They still appear in `interceptors_fired` and the audit trail.

## Strict budget reservation stores

Strict budget admission wraps each selected provider attempt. An application
supplies the operation's upper USD bound and a resolver for final usage. The
in-memory store provides atomic holds within one shared instance. The optional
file store shares a synced append-only journal across SDK processes on one
host, using a local POSIX filesystem and an atomic directory lock. A stale lock
fails closed for manual recovery. The optional PostgreSQL store uses atomic
transactions and row locks to coordinate scopes across processes and hosts.
All three adapters use the shared [versioned migration](../schemas/postgres/V001__strict_budget_reservations.sql).
See the [PostgreSQL store guide](./postgres-strict-budget.md) for setup and
operational limits.

Every file-store operation replays and validates the journal while holding the
lock. Its work grows with the record count, so this backend fits local,
low-volume deployments and cross-SDK demonstrations. The governance-store
benchmark records this separately from complete Gateway latency. Use a
database-backed implementation for high-volume or latency-sensitive workloads.
The PostgreSQL adapter has a dedicated CI integration run that includes
cross-SDK shared-cap concurrency.

---

## InterceptorContext

One `InterceptorContext` is created **per request** (never shared across
requests or threads). It's the scratch space interceptors use to pass signals to
the audit interceptor at the end of the chain:

- `interceptors_fired`, `pii_entity_types`, `pii_entity_counts`
- `cache_hit`, `cache_type`, `risk_score`, `guardrail_outcome`
- `state` — arbitrary inter-interceptor state (e.g. the PII replacement map used
  to restore values in the response)

The `Gateway` instance itself is safe to share across threads/tasks.

---

## Data model

Canonical shapes live in [`spec/`](../spec/) as JSON Schema. The wire format is
**camelCase** (Java/JS native); Python exposes the same fields in snake_case.

**GavioRequest** — `trace_id`, `messages`, `model`, `provider`, `agent_id`,
`parent_trace_id` (multi-agent DAG), `session_id`, `options`, `metadata`.

**GavioResponse** — `trace_id`, `content`, `model_version`, `usage`
(prompt/completion/total tokens), `cost_usd`, `latency_ms`, `cache_hit`,
`cache_type`, `interceptors_fired`, `audit`.

**AuditRecord** — metadata **and content hashes only**, never raw text:
`prompt_hash` / `response_hash` (SHA-256), token usage, cost, latency,
`pii_entity_types` / `pii_entity_counts`, `interceptors_fired`, `cache_hit` /
`cache_type`, `guardrail_outcome`, `risk_score`, `schema_version`.
`previous_hash` links each record into the v0.2.0 tamper-evident hash-chain
(`F-OBS-02`) when `hash_chain=True`.

---

## Provider adapters

A `ProviderAdapter` implements `complete(request) → response`, optional
`stream(...)`, and `health_check()`. Gavio ships **OpenAI**, **Anthropic**, and
**Mock** (v0.1.0), plus **Gemini**, **Azure OpenAI**, and **Ollama** (v0.2.0),
**OpenRouter** (v0.13.0), and **Google Vertex AI Search / Discovery Engine**
(`F-ADP-05`) — all over stdlib HTTP or native fetch, with no vendor SDK. None
of the current non-mock adapters implements provider-native streaming; see the
[provider capability matrix](./provider-matrix.md) for per-path evidence.
Provider response metadata records whether token usage is provider-reported,
estimated from text, or unknown. Missing provider usage leaves the legacy
numeric token fields at zero while the structured cost assessment is marked
unknown with no amount.
The legacy numeric cost estimate uses the bundled pricing table. The structured
pricing assessment API resolves explicit rate cards and preserves unknown or
ambiguous prices, cache token classes, currencies, and source labels. Inspector
attempt reconciliation builds a modeled subtotal from those assessments. It
does not validate a provider invoice. Discovery Engine's Google Cloud charges
are not captured by the token-based estimate.
Adding a provider is a single class; see [interceptors.md](./interceptors.md)
and each package guide.
