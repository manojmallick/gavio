# Gavio v4.2.0 release plan

**Status — on hold.** The five v4.2 feature implementations are merged in
PRs #203, #205, #207, #209, and #211. The release exit gate remains open for
the full G5d benchmark and the timed first-time-user study. The current
package manifests remain at 4.1.0. No v4.2 version bump or tag has been
prepared.

The current `main` branch also contains v4.3 feature work from PRs #213–#219
and release-evidence verification from PR #221. A scope-controlled source
snapshot is required before preparing a v4.2.0 candidate. This plan records
the release work and evidence boundaries. It does not authorize publication.

## Release scope

| Feature | Merged implementation and evidence | Remaining limits |
|---|---|---|
| `F-INT-04` | [PR #203](https://github.com/manojmallick/gavio/pull/203) adds optional Python and JavaScript LangChain/LangGraph bridges, offline examples, and minimum/current-version CI. The [framework compatibility matrix](./integrations/framework-compatibility.md) records tested versions. | Framework packages remain optional. Multimodal inputs are rejected by the current bridges. |
| `F-INT-05` | [PR #205](https://github.com/manojmallick/gavio/pull/205) adds the optional Spring AI `ChatModel` decorator, Boot auto-configuration, and a credential-free mock example with PII, audit, and residency assertions. | The sample uses a local mock model. It is not live-provider or billing evidence. |
| `F-INT-06` | [PR #207](https://github.com/manojmallick/gavio/pull/207) adds Vercel AI SDK middleware and metadata-only LlamaIndex instrumentation, examples, compatibility evidence, and CI. | LlamaIndex records lifecycle and usage facts without prompt, response, retrieved, or tool-argument content. Vercel stream calls are buffered by the integration. |
| `F-GOV-10` | [PR #209](https://github.com/manojmallick/gavio/pull/209) adds the versioned PostgreSQL schema and Python, JavaScript, and Java stores. Shared lifecycle vectors and the dedicated PostgreSQL CI job include a synchronized cross-SDK reservation race. | CI correctness does not replace the G5d performance and durability study. No general production latency claim follows from the integration tests. |
| `F-TOOL-10` | [PR #211](https://github.com/manojmallick/gavio/pull/211) adds a shared MCP replica schedule and Example 48 across all three SDKs. The schedule checks independent interceptor configurations, interleaved calls, and request-state isolation. | Tests run in-process. They do not measure separate processes or a network load balancer. |

## Release gate status

| Gate | Status | Evidence required to close |
|---|---|---|
| Framework compatibility and examples | Implemented and covered by CI | Re-run the published compatibility matrix and all release examples on the final candidate. |
| Shared strict-budget correctness | Implemented and covered by shared vectors and PostgreSQL CI | Keep the CI evidence tied to the exact candidate. Complete the separate G5d durability and overhead measurements before making performance claims. |
| MCP replica behavior | Shared in-process schedule passes in CI | Preserve the documented scope. Any separate-process or load-balancer claim needs a distinct test. |
| G5d runtime overhead and durability | Open | Complete all six variants and the separate store scaling study below. |
| G5g timed usability | Open | Run the six-participant first-time developer study with the predeclared success criteria below. |
| Release source and version boundary | Open | Select a v4.2-only source snapshot before changing package versions or creating a tag. |

The broader G5h adoption evidence and the v4.2 competitive score target remain
separate from implementation status. They require outside adopters and
independent evidence. No score of 4/5 or higher is claimed by this plan.

## G5d runtime overhead and durability protocol

The machine-readable [G5d protocol](../benchmarks/g5d/spec.json) and
[evidence validator](../benchmarks/g5d/README.md) validate the six-variant
process matrix and artifact shape, and emit percentile summaries,
restart-level stable-build comparisons, A/A noise classifications, and
provisional target results. The Python, JavaScript, and Java process adapters
exercise direct mock, metadata-only, durable local audit, PostgreSQL
shared-budget, and buffered streaming paths. The dedicated PostgreSQL CI job
runs each SDK's shared-budget path with an isolated schema and a fresh-process
baseline comparison.

The cross-SDK scaling harness now covers 36 conditions across the three
`FileStrictBudgetStore` implementations, with source/runtime/host-pinned
preflight and a checksummed sample budget. The full release runner combines all
three SDK process bundles and scaling results. Validator scoring separately
reports evidence completeness and the candidate-metadata performance decision,
including an inconclusive outcome when A/A noise prevents a conclusion. These
tools and their reduced CI smoke checks are implemented. The G5d release gate
remains open until the release-sized protocol is run against a clean, named
candidate and its raw evidence is reviewed.

The current [`governance-store` pilot](../benchmarks/governance-store/README.md)
measures a paired reservation and settlement against the in-memory store and
the same-host file journal. The recorded pilot used one fresh process per SDK.
It did not measure a complete Gateway request, durable audit, shared-store
scaling, or streaming. Its Node.js 25 and OpenJDK 26 runtimes fall outside the
reviewed matrix. Treat those figures as diagnostic evidence only.

The release protocol covers these six variants.

| Variant | Operation isolated |
|---|---|
| Direct mock | Raw transport and fixed delay |
| Existing stable build | Current equivalent feature set from the selected stable baseline |
| Candidate metadata-only | New normalization and task aggregation |
| Candidate with durable local audit | JSONL writes, flush, and shutdown behavior |
| Candidate with shared budget | Reservation and settlement round trips |
| Candidate streaming | First event and complete stream measured separately |

For each candidate variant and language, run ten fresh baseline/candidate
process pairs with 100 warmups and 1,000 observations per process. Randomize
the order within each pair and retain both processes under the same pair ID.
The validator recomputes a balanced order schedule from the manifest seed.
Include identical-binary A/A blocks. Pin the OS, CPU, runtime, warmup/JIT
behavior, concurrency, fixture digest, payload size, mock delay, persistence
mode, flush behavior, and system load. Keep different mock delays, durability
modes, and streaming workloads separate.

Before interpreting timings, validate mock call counts, policy results, result
digests, and durable audit row counts. Preserve raw samples and failed runs.
Report p50, p95, and p99 using nearest rank, throughput, peak RSS, CPU time,
errors, dropped audit events, queue backlog, shutdown drain time, and
restart-level paired deltas. If A/A drift is comparable to the measured
difference, report the comparison as inconclusive.

The five candidate variants require 300,000 measured baseline/candidate
requests across the three SDKs. A/A controls add 60,000 measured requests for
360,000 total, before warmups. The separate store scaling study adds journal sizes
of 0, 1,000, 10,000, and 100,000 prior entries with 1, 8, and 32 workers. Fix
journal size before each block. Measure lock wait, reserve, settle, recovery,
storage growth, and tail latency. Compare repeated reopen with long-running
operation. Do not mix store-only timing with end-to-end overhead.

The current Python, JavaScript, and Java `Gateway.stream` implementations
buffer provider chunks until post-interceptors finish, then emit the completed
response. Record provider first-chunk latency separately from the first
caller-visible event and total completion. The first caller-visible event can
therefore coincide with completion. Report this as buffered Gateway output,
not incremental user-visible streaming.

PR [#228](https://github.com/manojmallick/gavio/pull/228) adds opt-in file sync
to the Python, JavaScript, and Java JSONL sinks. The durable-audit variant is
eligible only when that mode and its tests are present in the selected v4.2
source snapshot. The benchmark must report the sync setting and must not imply
protection from power loss beyond the documented operating-system and storage
guarantees.

For the original counter-only scope, the proposed target is less than 1 ms
median added latency against the direct mock and no more than 15% p95
regression against the old complete request path for each SDK. For new
persistence paths, predeclare acceptable latency and durability limits after
DEV profiling. A promised durable mode must lose no events after acknowledged
flush. Keep existing project thresholds in force and disclose any
inconclusive result.

## G5g usability and G5h adoption evidence

Earlier roadmap wording compressed these goals into a three-user timed
adoption study. The detailed engineering protocol distinguishes a six-person
G5g usability study from G5h external adoption evidence. This plan uses that
distinction and updates both roadmap pages accordingly.

For G5g, recruit six first-time developers, ideally two per SDK. Start at the
rendered homepage in a prepared runtime. Record install start, first useful
result, and successful explanation. Ask each participant to run the demo,
enable the privacy control, configure a spending limit, explain a denial, and
distinguish missing usage from a billed zero. Do not coach before the timed
endpoint. Include dropouts and assisted runs in the denominator. The
predeclared bar is 6/6 installs, at least 5/6 first useful results within five
minutes, at least 5/6 correct explanations of both denial and unknown price,
zero invoice confusion, and at most one assisted user. Report counts and
observations without population claims.

G5h remains a distinct outside-evidence goal. It calls for three verifiable
external adopters, one reproducible independent benchmark rerun, and one
sanitized multi-agent TaskRecord case study tracked in [issue #156](https://github.com/manojmallick/gavio/issues/156).
Use only approved activity from distinct external teams and consented
descriptions. An owner demo has no qualifying status. These items remain open
and separate from the timed usability study.

## Release source and version boundary

The roadmap's next planned release is v4.2.0, while `main` already contains
v4.3 implementation work. Tagging the current `main` as v4.2.0 would assign
v4.3 features to the earlier version. The package manifests have not yet been
updated for either version.

The recommended sequence is to complete the v4.2 evidence gates, create a
scope-controlled v4.2 release branch based on the feature-complete state at
[PR #211](https://github.com/manojmallick/gavio/pull/211), audit intervening
commits, and review backports of the release-workflow changes from PRs #219
and #221, plus the stable-gate and roadmap updates from PR #223. Run the full
release checks on that candidate. Include PR #228 in the v4.2 source audit and
backport it with its cross-SDK tests before running the durable-audit variant.
This recommendation
preserves the roadmap's version order while keeping v4.3 work for its own
release. The owner must confirm the source boundary before any version bump.

An alternate direct release from current `main` would need a version and scope
decision, including an explicit owner decision about carrying the open v4.2
evidence gates forward. This plan selects neither an exception nor a v4.3
release.

## Candidate checklist after gates pass

1. Freeze the v4.2-only source branch and confirm the exact scope and evidence
   language in this plan.
2. Record G5d raw data, manifests, checksums, runtime details, and the final
   classification. Publish the G5g study counts and limitations. Keep G5h
   evidence and other broader score gates visibly open until completed.
3. Synchronize Python, JavaScript, and Java versions, runtime constants,
   lockfiles, example install metadata, and the dated changelog section to
   4.2.0. Update release-facing docs and both roadmap pages.
4. After the owner confirms the source boundary and the candidate version is
   synchronized, set `RELEASE_VERSION` and run
   `python3 scripts/stable_release_gate.py --version "$RELEASE_VERSION"`,
   docs-truth, example-matrix, supported SDK/runtime suites, PostgreSQL
   integration tests, shared vectors, package builds, and the VitePress
   production build.
5. Require hosted CI to pass on the release candidate. Any owner-approved
   exception must name the exact open evidence gate and be recorded before
   tagging.
6. Publish from the authorized release branch through the tag workflow. Verify
   GitHub provenance and SPDX attestations, registry attestations/signatures,
   Maven GPG signatures, and fresh installation or dependency resolution from
   each registry.
7. Record the exact tag commit, workflow runs, artifacts, and registry
   verification results in a publication outcome section.

The release workflow now contains the verification added in PR #221. A real
v4.2 tag run has not exercised those checks. PyPI Trusted Publisher setup is
still an external prerequisite and must be completed before the PyPI
attestation check can pass.
