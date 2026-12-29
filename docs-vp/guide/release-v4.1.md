---
description: "Gavio v4.1.0 release plan, implementation gates, evidence boundaries, package publication, and verification checklist."
---

# Gavio v4.1.0 release plan

**Status — v4.1.0 was published on 2026-12-28 under a scoped owner exception.**
PR #199 merged at
[`3322ebd`](https://github.com/manojmallick/gavio/commit/3322ebd71f0ced5da2b3a28f8ab5344a1535eb35), and all 16 hosted checks passed. B1 and B2, Bedrock
F-ADP-04, Mistral F-ADP-06, F-ADP-07/F-ROUTE-01/02, and the Inspector
F-DX-10 work are merged. PR #197
merged at [commit `e65e5f5`](https://github.com/manojmallick/gavio/commit/e65e5f5a0d49eeb959667bc32e619ad9728564bf).
Targeted local tests pass in all three SDKs, both new examples run, the example
matrix passes, the serial routing benchmark runs, and the documentation
audit/build pass. The full local Python (888), JavaScript (855), and Java
reactor suites pass. A live vLLM v0.36.0 ARM64 CPU smoke test with
Qwen2.5-0.5B-Instruct passes through all three SDKs, with a JavaScript
text-stream smoke test as well. All 15 hosted PR checks passed. CI and
benchmark results are recorded in [run 52350586097](https://github.com/manojmallick/gavio/actions/runs/52350586097)
and [run 52350586008](https://github.com/manojmallick/gavio/actions/runs/52350586008).
A separate narrow TGI live smoke passed in [run 52350620177](https://github.com/manojmallick/gavio/actions/runs/52350620177).
External Bedrock/Mistral live and billing evidence remains open. On
2026-12-28, the repository owner directed publication under a scoped
exception. The release may claim the merged SDK behavior, local conformance,
and the exact vLLM/TGI smoke results recorded below. It does not claim live
Bedrock or Mistral validation, provider billing accuracy, invoice
reconciliation, or the location of provider account and billing data.

The scoped exception permitted the `v4.1.0` tag while those evidence goals
remained open and visible in release notes and provider documentation. Track the
remaining evidence in [issue #190](https://github.com/manojmallick/gavio/issues/190).

## Release scope and status

| Scope item | Current status | Release evidence needed |
|---|---|---|
| Inspector provider and agent-flow diagnostics (`F-DX-10`) | Merged in PRs #173, #177, and #179 | Keep operation spans content-free, tool arguments hashed, and built-in HTTP streaming limits explicit |
| Cost-report missing-dimension diagnostics | Merged in PR #181 | Warnings remain aggregate stderr output. Audit rows, JSON output, and hash-chain inputs are unchanged |
| B1 cost attribution foundation | Merged in PR #182 | Retain its current runtime-event scope and compatibility limits. AuditRecord persistence remains a separate open design question in [issue #119](https://github.com/manojmallick/gavio/issues/119) |
| B2 provider inventory | Merged in PR #184 | Keep the accepted six-path baseline and separate Discovery Engine retrieval from inference-path counts |
| `F-ADP-04` Bedrock | Merged in PR #186 | Preserve the non-streaming, bearer-key-only scope and the absence of live or billing evidence |
| `F-ADP-06` Mistral | Merged in PR #188 | Preserve text-only streaming limits, estimated stream usage, and the absence of live or rate-card evidence |
| `F-ADP-07` vLLM/TGI | Merged in PR #197; hosted checks pass; narrow live smokes pass for vLLM v0.36.0 ARM64 CPU and TGI v3.3.7 x86_64 CPU with Qwen2.5-0.5B-Instruct | Keep compatibility claims tied to the exact tested engine, model, and CPU platform pairs below |
| `F-ROUTE-01` policy routing | Merged in PR #197; shared weighted-selection vectors pass in all three SDKs and hosted checks pass | Preserve the demonstrated capability, residency, estimated-cost, UTF-8 ordering, and Inspector evidence boundaries |
| `F-ROUTE-02` bounded fallback | Merged in PR #197; local tests cover 429, timeout, 5xx, auth rejection, bounded retries, fallback, circuit exclusion, and route filters; hosted checks pass | Preserve the demonstrated boundary that every dispatched attempt stays under the Gateway's request policies |

The target count is nine maintained inference paths. It includes the six B2
paths, Bedrock, Mistral, and one combined vLLM/TGI compatibility path.
Discovery Engine remains a separate retrieval integration. The current
provider status and feature acceptance criteria are recorded in the
[roadmap](/guide/roadmap) and [provider capability matrix](/guide/provider-matrix).

## Release gates

### 1. Complete provider coverage

- The candidate uses OpenAI-compatible `/v1/chat/completions`, supports tools
  on complete calls and text-only streams, and accepts only operator-declared
  endpoint regions. Tool-bearing streams reject before dispatch. Stream usage
  is estimated because the shared stream contract returns text only.
- Shared local vectors cover request/response, tools, usage, finish reasons,
  stream deltas, HTTP errors, health, and endpoint declarations in all SDKs.
- A live vLLM v0.36.0 ARM64 CPU image test with Qwen2.5-0.5B-Instruct passed
  complete calls in Python, JavaScript, and Java. JavaScript text streaming
  also passed. Provider-reported usage was preserved and the unpriced cost
  assessment remained unknown. The endpoint region stayed undeclared. The
  exact image digest and invocation are recorded below. This smoke does not
  prove all models, templates, tool parsers, or production deployments.
- TGI v3.3.7 has one narrow live result from the opt-in
  [TGI live smoke run 52350620177](https://github.com/manojmallick/gavio/actions/runs/52350620177).
  The hosted workflow built the pinned TGI source commit
  `dfb3fbe78e0d1d69251bd33065591c61bafdfaa8` as a CPU backend image with
  local image ID `sha256:2c19b0d271eac369216bb6d7e5d7f010082e9d6a2058eb3a14c79b923b426534`,
  then served `Qwen/Qwen2.5-0.5B-Instruct` at revision
  `7ae557604adf67be50417f59c2c2f167def9a775` on `linux/amd64`. Example 45
  returned non-empty assistant content and provider-reported usage of 29
  prompt tokens and 11 completion tokens. Cost stayed unknown because no
  operator rate card was configured. The uploaded artifact is
  [`tgi-v3.3.7-cpu-live-smoke`](https://github.com/manojmallick/gavio/actions/runs/52350620177).
  This result covers only that pinned CPU/model pair. Keep it separate from
  vLLM evidence. TGI remains in maintenance mode and is documented separately.
- An opt-in [TGI live smoke workflow](https://github.com/manojmallick/gavio/blob/main/.github/workflows/tgi-live-smoke.yml)
  now builds pinned TGI v3.3.7 CPU source and calls example 45 against a pinned
  public model. It is triggered with the `tgi-live-smoke` PR label. The
  successful run and evidence artifact are linked above. Reruns rebuild the
  source with Rust 1.91.1 because the pinned upstream Dockerfile's Rust 1.85.1
  cannot compile the currently locked `cargo-chef` dependency.
- The vLLM test used `vllm/vllm-openai-cpu:v0.36.0-arm64` with image digest
  `sha256:285fc0a44769c35eb97b5e8f024fd3d7226fa3a59c7fff2a3cfdad77e7838d12`,
  Qwen2.5-0.5B-Instruct, Docker Desktop on ARM64, a 1 GiB shared-memory mount,
  and `--max-model-len=256`. Example 45 set `maxTokens` to 64 to fit the
  configured server limit. The limit and local CPU setup are smoke-test
  settings, not deployment recommendations.
- The provider matrix lists nine merged implementation paths and keeps
  Discovery Engine separate. The nine-path inventory is in `main`, and the
  v4.1.0 release is published. External provider evidence gates remain open.

### 2. Complete routing and failover

- Shared selection vectors now match across Python, JavaScript, and Java,
  including UTF-8 route-ID ordering. Inspector records the selected route,
  exclusions, a hash of the stable request key, fallback order, and attempts.
- Local scripted tests cover timeout, rate-limit, server, authentication,
  retry bounds, circuit exclusion, residency, tool capability, and estimated
  cost filtering. Each attempt goes through the Gateway executor. Estimates
  are caller-supplied route filters and do not reserve spend.
- The repository benchmark at `benchmarks/policy-routing/README.md` runs
  local healthy and rate-limit-fallback cases in all three SDKs. Results
  measure synthetic in-process overhead only. They are not provider throughput,
  provider failure, savings, or billing evidence. The serial baseline results
  and complete runtime details are recorded in
  `benchmarks/policy-routing/RESULTS.md`.

### 3. Examples and documentation verified

- Examples 45 and 46 now cover a scripted self-hosted request and constrained
  route selection/fallback. `node scripts/check-example-matrix.mjs --check`
  passes. The examples run in all three SDKs; example 45 also passed live
  against the pinned vLLM image and model above.
- The provider matrix, roadmap, SDK READMEs, comparison notes, changelog, and
  VitePress pages now describe the candidate APIs and evidence boundaries.
- Keep live compatibility, invoice accuracy, and regional processing claims
  separate from scripted-transport and mock evidence. Document unsupported
  capabilities and provider-specific limits.
- The local docs build and `npm audit` pass with zero reported vulnerabilities.
  Both are also covered by the green hosted checks on PR #197. The release
  candidate documentation build passed with the recorded Vite override.

`docs-vp` now overrides VitePress 1.6.4's Vite dependency to patched Vite
6.4.6. A fresh `npm audit` reports zero vulnerabilities and the production
static build passes. The override is documented in `docs-vp/package.json` and
the lockfile. Recheck it when upgrading VitePress.
- The Mistral status refresh from [PR #189](https://github.com/manojmallick/gavio/pull/189)
  passed 15 of 15 hosted checks and is reflected in the provider matrix. Keep
  its merged-adapter status separate from live-evidence and release gates.

### 4. Validate the release candidate

The full CI matrix passed on PR #197 at commit `bbbb0cf`, including Python
3.10–3.12, Node.js 18/20/22, Java 17/21, shared conformance vectors, examples,
docs truth, production documentation build, stable release gate, and benchmark
checks. See [the hosted CI run](https://github.com/manojmallick/gavio/actions/runs/52350586097)
and [benchmark run](https://github.com/manojmallick/gavio/actions/runs/52350586008).
The separate TGI live smoke passed in
[run 52350620177](https://github.com/manojmallick/gavio/actions/runs/52350620177).

The release candidate passed these local checks before publication:

```bash
python3 scripts/stable_release_gate.py --version 4.1.0 # docs-truth:ignore
node scripts/check-docs-truth.mjs
node --test scripts/check-docs-truth.test.mjs
```

The full SDK suites, example parity checks, and VitePress production build
passed. Hosted benchmark and conformance evidence is linked above.

PR #199 synchronized all SDK versions, Java modules, example install metadata,
release-facing snippets, navigation, and the dated changelog section to 4.1.0.
The stable release gate and all 16 hosted checks passed before merge. The
owner-approved exception applies to external Bedrock/Mistral live and billing
evidence only. Those evidence goals remain open and must stay visible.

### 5. Release publication record

1. All accepted feature work is merged and the scope and evidence language are
   frozen in this plan.
2. PR #199 synchronized Python, JavaScript, Java, runtime constants, lockfiles,
   Java modules, examples, version maps, and install snippets to 4.1.0.
3. PR #199 added the dated `4.1.0` changelog section and retained a new
   `[Unreleased]` section with correct comparison links.
4. The stable release gate and all required hosted checks passed on PR #199.
5. PR #200 records the scoped publication exception and merged at `0471ace`. The
   annotated `v4.1.0` tag points to that exact `main` commit.
6. The tag release and GitHub Packages workflows passed. The GitHub Release was
   published at [v4.1.0](https://github.com/manojmallick/gavio/releases/tag/v4.1.0).
7. Registry visibility and distribution-resolution results are recorded in the
   publication outcome below.

The tag workflows completed with the configured publishing credentials. Secret
values were not accessed or recorded in this document.

## Publication outcome

The annotated `v4.1.0` tag points to
`0471acec97bdc318eb1d3eff94dc1f076f728adc`, the PR #200 merge commit on
`main`. The tag-triggered [release workflow](https://github.com/manojmallick/gavio/actions/runs/52407841490)
and [GitHub Packages workflow](https://github.com/manojmallick/gavio/actions/runs/52407841471)
completed successfully. The [GitHub Release](https://github.com/manojmallick/gavio/releases/tag/v4.1.0)
was published on 2026-12-28.

| Distribution | Verified outcome |
|---|---|
| PyPI | `gavio==4.1.0` is visible and a fresh install/import passed under Python 3.11 |
| npmjs.com | `gavio@4.1.0` is visible and a fresh install/import passed under Node.js 20.20.0 |
| Maven Central | `io.github.manojmallick:gavio-core:4.1.0` is visible. A fresh Maven dependency resolution passed |
| GitHub Packages | The scoped package publish workflow passed. The package listing was not independently read-verified in this session |

npm registry metadata exposes an attestations field. Maven Central serves
the POM and JAR plus their `.asc` signature files. Signature verification against
a trusted key was not performed. PyPI file metadata did not expose a provenance
record in this check, so PyPI provenance was not independently verified. The
Maven dependency-resolution check used Maven 3.9.16 with Java 26.0.1, outside
the supported Java CI matrix. Supported Java 17 and 21 test jobs passed in the
pre-release hosted checks.

## Evidence boundaries and decision rule

The current adapters have offline fixture evidence. PR #188's green CI and
scripted transports do not demonstrate live Mistral compatibility or billing.
The Bedrock adapter likewise has no live AWS or provider-bill evidence. Mistral
EU/US declarations cover supported inference endpoints only. They do not prove
where account, API-key, billing, or analytics data is handled.

External provider evidence remains an open v4.1 goal under the owner-approved
publication exception recorded above. Do not describe Bedrock or Mistral as
live-validated, claim billing accuracy, or claim a 4/5 evidence score without
the required proof.

The older v3.2 adopter and independent benchmark rerun, the v3.4 TaskRecord
case study in [issue #156](https://github.com/manojmallick/gavio/issues/156),
and broader compliance studies are separate roadmap evidence goals. Carry
them forward transparently. Do not mark them complete as part of the v4.1
implementation work.

## Release decision

**Current decision — v4.1.0 is published under a scoped owner exception.** PR #199
merged at `3322ebd` after the stable release gate and all 16 hosted checks
passed. PR #200 records the exception and merged at `0471ace`. The annotated
`v4.1.0` tag and tag-triggered publication workflows succeeded. Local SDK suites,
examples, docs checks, public registry visibility, PyPI/npm install checks, and
Maven dependency resolution are recorded above. Narrow live CPU smokes remain limited to the exact vLLM
v0.36.0 ARM64 and TGI v3.3.7 x86_64 model pairs documented here. External
Bedrock/Mistral live and billing evidence remains open. Do not expand those
claims or mark the external evidence goals complete.
