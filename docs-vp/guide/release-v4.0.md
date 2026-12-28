---
description: "Gavio v4.0.0 release record covering shipped scope, verification, and open evidence goals."
---

# Gavio v4.0.0 release plan

**Status — released.** v4.0.0 was merged through
[PR #170](https://github.com/manojmallick/gavio/pull/170), tagged on merge
commit `8927ca0`, and published on 2026-12-25. The
[release workflow](https://github.com/manojmallick/gavio/actions/runs/51774155373)
passed. PyPI, npm, and Maven Central serve v4.0.0. Fresh package checks passed
for Python 3.11, Node.js, and Java.

**Release decision.** v4.0.0 shipped under direct user direction with
the evidence gates below still open. This is a documented exception to the
roadmap's proof-before-breadth principle. Release materials keep those gaps
visible and do not present missing external evidence as completed.

This plan covers the v4.0.0 release scope. The v4.1, v4.2, and v4.3 work in
the roadmap belongs to later releases.

## Release scope

| Feature | Current source-tree state | Release condition |
|---|---|---|
| `F-RES-01` request-level residency | Implemented with shared vectors and example 32 | All three SDK suites pass and the residency example runs against v4.0.0 |
| `F-RES-02` residency evidence report | Implemented in the Production Trust Bundle with a shared report vector and example 33 | Period boundaries, incomplete audit chains, and report tampering are covered by cross-SDK tests |
| `F-COMP-01` through `F-COMP-04` compliance evidence | Implemented with shared vectors, Python CLI support, and examples 34 through 37 | Export, verification, gap, provider-register, and invalid-input vectors pass in the supported APIs |
| `F-COST-03` and `F-COST-06` pricing and attempt evidence | Implemented with pricing vectors, reconciliation APIs, and example 38 | Modeled totals, unknown prices, event-window scope, and provider-attempt identity are verified across SDKs |
| `F-COST-07` strict budget reservations | Implemented with memory and same-host journal stores and examples 39 and 40 | Reservation, settlement, streaming, restart, and mixed-SDK vectors pass. Store limits are explicit in docs |
| `F-REL-09` progress-aware loop governance | Implemented with shared loop vectors and example 41 | Progress signals, repeated calls, blocked dispatch, and audit evidence pass in all three SDKs |
| `F-TOOL-09` MCP governance carried from v3.4 | Implemented in merged PR #155 with the shared Tool Runtime example path | MCP redaction, server allow-list, and audit vectors pass in all three SDKs. The TaskRecord case study remains an open evidence goal tracked in issue #156 |

## Tracked implementation issue

The cross-SDK cost-evidence and strict-budget work was tracked in [issue
#169](https://github.com/manojmallick/gavio/issues/169). Local SDK tests,
builds, examples, docs checks, and mixed-SDK journal contention checks passed.
The Java reactor passed `mvn -o -B clean verify`. The supported Python,
Node.js, and Java runtime matrix also passed in CI, and issue #169 was closed
after its acceptance criteria were met.

The direct v4.0.0 target carries the merged `F-TOOL-09` implementation and its
existing `[Unreleased]` changelog entry forward from v3.4. The v3.4 TaskRecord
case study remains open and is carried as a disclosed evidence goal. This plan
does not schedule a separate v3.4.0 tag.

## Open evidence gates and goals

These gates remain open evidence goals as the release proceeds. Their status is
not represented as complete in the release notes.

- Close the v3.2 gate with three verifiable adopters and an independent rerun
  of the chain-overhead benchmark.
- Close the v3.4 gate with the real multi-agent TaskRecord case study tracked
  in [issue #156](https://github.com/manojmallick/gavio/issues/156).
- Publish the independent 300-case evaluation results with judge agreement and
  cost per case.
- Reconcile modeled cost with provider bills and publish the method and limits.
- Complete the six-variant G5d benchmark with ten fresh processes per SDK on
  reviewed runtimes. The current one-process pilot does not satisfy this gate.
- Complete the six-participant usability study and publish its findings.
- Complete the 120-label DEV privacy suite with false-positive and
  false-negative results.
- Complete the independent savings study.
- Record an external compliance or risk review of the article mappings.
- Complete one regulated-industry pilot of the evidence workflow.

### Evidence currently on hand

The checked-in artifacts do not close the independent gates above.

- The repository has no adopter register. [The chain-overhead results](https://github.com/manojmallick/gavio/blob/main/benchmarks/RESULTS.md)
  identify their runs as local, so they do not supply the outside rerun.
- [The current judge report](https://github.com/manojmallick/gavio/blob/main/benchmarks/eval-judge-evidence/latest.json)
  contains four offline recorded cases per tier. Its [method notes](https://github.com/manojmallick/gavio/blob/main/benchmarks/eval-judge-evidence/README.md)
  say the report has no live provider calls and makes no production accuracy
  claim, so it is not the independent 300-case evaluation.
- Current cost reconciliation describes modeled Inspector usage. The SDK docs
  explicitly distinguish it from provider invoices.
- [The governance-store pilot](https://github.com/manojmallick/gavio/blob/main/benchmarks/governance-store/README.md) is
  diagnostic evidence from one fresh process per SDK. It does not cover the
  full six-variant G5d protocol.
- Issue [#156](https://github.com/manojmallick/gavio/issues/156) remains open.
  No result is linked here for the participant studies, independent savings
  study, external review, or regulated pilot.

## Completed release sequence

1. **Keep the earlier evidence gaps visible.** The release proceeded while the
   v3.2 adopter and benchmark evidence and the v3.4 TaskRecord case study
   remained open. The release notes preserve merged `F-TOOL-09` as carried work.
2. **Freeze v4.0 scope.** The feature table above records the completed v4.0
   implementation. v4.1 and later features stayed out of this release.
3. **Record evidence status accurately.** External reviews, benchmark data,
   pilot reports, and study results remain unclaimed where unavailable.
   Follow-up work is linked from the roadmap.
4. **Run release-candidate validation.** Python, JavaScript, and Java CI suites,
   shared vectors, package builds, examples 32 through 41, matrix and docs
   checks, and the production docs build passed.
5. **Prepare package metadata.** Python, JavaScript, and every Java module were
   set to `4.0.0` in lockstep. Runtime constants, lockfiles, example manifests,
   changelog links, install snippets, version tables, and release notes were
   synchronized. Package namespaces and release workflow configuration were
   checked.
6. **Run the stable release gate.** The release-preparation branch passed
   `python3 scripts/stable_release_gate.py --version 4.0.0` and <!-- docs-truth:ignore -->
   `node scripts/check-docs-truth.mjs`.
7. **Merge the release PR.** Required CI checks passed and release PR #170 was
   merged to `main`.
8. **Tag the merged commit.** The annotated `v4.0.0` tag points to merge commit
   `8927ca0` on `main`.
9. **Verify publication.** The tag workflow completed successfully. PyPI, npm,
   and Maven Central serve version `4.0.0`, and fresh install checks passed for
   all three SDKs.

## Local validation checkpoint (2026-12-25)

The release-preparation branch passed the local checks below.

- Python 3.11 Ruff checks passed and all 732 Python tests passed.
- JavaScript typecheck passed, all 708 unit tests passed, and the package build and smoke test passed on Node.js 25.6.0.
- `mvn -o -B clean verify` passed all 685 Java tests and built all 18 modules on OpenJDK 26.0.1.
- All 34 examples passed in Python, JavaScript, and Java, for 102 successful runs. The examples ran with provider credentials removed, so examples with a provider fallback used their documented mock.
- The 100-schedule, 8-worker mixed-SDK strict-budget journal interop check passed across JavaScript, Python, and Java.
- The stable release gate passed for `4.0.0`. Docs truth and the example matrix passed, with 34 examples available in each SDK. The combined docs-truth and matrix regression suite passed all 37 tests.
- The VitePress production build passed with VitePress 1.6.4.
- The chain-overhead benchmark was regenerated for `4.0.0` using the default seed and iteration counts. Its JSON schema validation passed. These runs are local and do not close the independent outside-rerun goal.
- JavaScript example lockfiles reference the 4.0.0 tarball and its verified SHA-512 integrity. Local `npm pack` output matched the integrity in all 21 registry-backed example locks.

The release workflow's supported-runtime matrix also passed for Python 3.10,
3.11, and 3.12, Node.js 18, 20, and 22, and OpenJDK 17 and 21. The workflow's
stable release gate, docs-truth check, examples, chain-overhead benchmark, and
Inspector-overhead benchmark passed. These checks do not close the independent
evidence goals below.

## Open follow-up goals

The release shipped under direct user direction while the following evidence goals stay open and visible.

- v3.2 still needs three verifiable adopters and an independent chain-overhead benchmark rerun.
- The v3.4 TaskRecord case study tracked in [issue #156](https://github.com/manojmallick/gavio/issues/156) remains open.
- The independent 300-case evaluation, provider-bill reconciliation, full six-variant G5d benchmark, six-participant usability study, 120-label DEV privacy suite, independent savings study, external compliance review, and regulated-industry pilot remain open.
- The local governance-store pilot is diagnostic evidence from one fresh process per SDK. It does not cover the full six-variant G5d protocol.

The software tests establish local behavior for the tested cases. They do not establish legal compliance, independent product accuracy, provider-invoice accuracy, production performance, or customer adoption.

## Release verification

- Release PR [#170](https://github.com/manojmallick/gavio/pull/170) merged on
  2026-12-25. The annotated `v4.0.0` tag points to merge commit `8927ca0`.
- [Release workflow run 51774155373](https://github.com/manojmallick/gavio/actions/runs/51774155373)
  passed, including the stable release gate and all three package publish jobs.
- [GitHub Release v4.0.0](https://github.com/manojmallick/gavio/releases/tag/v4.0.0)
  is published.
- [PyPI](https://pypi.org/project/gavio/) serves `gavio==4.0.0`, which installs <!-- docs-truth:ignore -->
  and imports in a clean Python 3.11 environment.
- [npm](https://www.npmjs.com/package/gavio) serves `gavio@4.0.0`, which <!-- docs-truth:ignore -->
  installs in a clean directory and whose ESM entry point loads.
- The Java quickstart builds using a fresh local Maven repository and the
  [Maven Central](https://central.sonatype.com/artifact/io.github.manojmallick/gavio-core)
  `io.github.manojmallick:gavio-core:4.0.0` artifact. <!-- docs-truth:ignore -->
- The v4.0.0 Maven publish job completed after Central bundle validation. A
  separate fresh Maven build passed once the artifact was publicly available.
  This release-status update changes the Maven gate to wait for publication in
  future tag workflows, before GitHub creates the release page.

Preserve the open evidence list above. A successful release and SDK test suite
do not establish legal compliance, independent product accuracy, provider-bill
accuracy, production performance, or customer adoption.
