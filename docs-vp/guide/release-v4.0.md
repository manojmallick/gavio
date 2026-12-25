---
description: "Gavio v4.0.0 release plan covering feature scope, open evidence goals, validation, packaging, and tag workflow."
---

# Gavio v4.0.0 release plan

**Status — release candidate prepared.** SDK manifests and current install
examples now target 4.0.0. Local release checks pass. Release PR #170 is open.
Supported-runtime CI, the tag, and registry publication are still pending.

**Release decision.** v4.0.0 is proceeding under direct user direction with
the evidence gates below still open. This is a documented exception to the
roadmap's proof-before-breadth principle. Release materials keep those gaps
visible and do not present missing external evidence as completed.

This plan covers the v4.0.0 release scope. The v4.1, v4.2, and v4.3 work in
the roadmap belongs to later releases.

## Release scope

| Feature | Current source-tree state | Release condition |
|---|---|---|
| `F-RES-01` request-level residency | Implemented with shared vectors and example 32 | All three SDK suites pass and the residency example runs against the release candidate |
| `F-RES-02` residency evidence report | Implemented in the Production Trust Bundle with a shared report vector and example 33 | Period boundaries, incomplete audit chains, and report tampering are covered by cross-SDK tests |
| `F-COMP-01` through `F-COMP-04` compliance evidence | Implemented with shared vectors, Python CLI support, and examples 34 through 37 | Export, verification, gap, provider-register, and invalid-input vectors pass in the supported APIs |
| `F-COST-03` and `F-COST-06` pricing and attempt evidence | Implemented with pricing vectors, reconciliation APIs, and example 38 | Modeled totals, unknown prices, event-window scope, and provider-attempt identity are verified across SDKs |
| `F-COST-07` strict budget reservations | Implemented with memory and same-host journal stores and examples 39 and 40 | Reservation, settlement, streaming, restart, and mixed-SDK vectors pass. Store limits are explicit in docs |
| `F-REL-09` progress-aware loop governance | Implemented with shared loop vectors and example 41 | Progress signals, repeated calls, blocked dispatch, and audit evidence pass in all three SDKs |
| `F-TOOL-09` MCP governance carried from v3.4 | Implemented in merged PR #155 with the shared Tool Runtime example path | MCP redaction, server allow-list, and audit vectors pass in all three SDKs. The TaskRecord case study remains an open evidence goal tracked in issue #156 |

## Tracked implementation issue

The cross-SDK cost-evidence and strict-budget work is tracked in [issue
#169](https://github.com/manojmallick/gavio/issues/169). Local SDK tests,
builds, examples, docs checks, and mixed-SDK journal contention checks now
pass. The Java reactor also passes `mvn -o -B clean verify`. Issue #169 remains
open until CI confirms the supported Python, Node.js, and Java runtime matrix.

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
- Issues [#156](https://github.com/manojmallick/gavio/issues/156) and
  [#169](https://github.com/manojmallick/gavio/issues/169) remain open. No
  result is linked here for the participant studies, independent savings
  study, external review, or regulated pilot.

## Release sequence

1. **Keep the earlier evidence gaps visible.** The user directed the release to
   proceed while the v3.2 adopter and benchmark evidence and the v3.4 TaskRecord
   case study remain open. Preserve the merged `F-TOOL-09` entry in the v4.0.0
   release notes as carried-forward work.
2. **Finish and freeze v4.0 scope.** Resolve every implementation gap in the
   feature table above. Keep v4.1 and later features out of the v4.0 release
   candidate.
3. **Record evidence status accurately.** Do not claim that external review,
   benchmark data, pilot reports, or study results exist when they do not.
   Keep follow-up work linked from the roadmap.
4. **Run release-candidate validation.** Pass the Python, JavaScript, and Java
   CI suites, shared vectors, package builds, examples 32 through 41, the
   example matrix check, docs-truth check, documentation link check, and the
   production docs build.
5. **Prepare package metadata.** Bump Python, JavaScript, and every Java module
   to `4.0.0` in lockstep. Update runtime version constants, JavaScript
   lockfiles, example manifests, changelog links, install snippets, version
   tables, and generated release notes. Verify the PyPI, npm, and Maven Central
   namespaces and the release workflow secrets described in `RELEASING.md`.
6. **Run the stable release gate.** From the release-preparation branch, run
   `python3 scripts/stable_release_gate.py --version "$RELEASE_VERSION"` and
   `node scripts/check-docs-truth.mjs`. Resolve every failure before opening
   the release PR. Set `RELEASE_VERSION` to `4.0.0` for this release.
7. **Merge the release PR.** Wait for the required CI checks and merge the
   release-preparation PR to `main`.
8. **Tag the merged commit.** Follow [RELEASING.md](https://github.com/manojmallick/gavio/blob/main/RELEASING.md) to create
   and push the annotated `v4.0.0` tag from the merged `main` commit.
9. **Verify publication.** Monitor the tag workflow through completion. Check
   PyPI, npm, Maven Central, the GitHub Release, package versions, and install
   smoke tests for all three SDKs.

## Local validation checkpoint (2026-12-25)

The 4.0.0 release candidate passed the local checks below.

- Python 3.11 Ruff checks passed and all 732 Python tests passed.
- JavaScript typecheck passed, all 708 unit tests passed, and the package build and smoke test passed on Node.js 25.6.0.
- `mvn -o -B clean verify` passed all 685 Java tests and built all 18 modules on OpenJDK 26.0.1.
- All 34 examples passed in Python, JavaScript, and Java, for 102 successful runs. The examples ran with provider credentials removed, so examples with a provider fallback used their documented mock.
- The 100-schedule, 8-worker mixed-SDK strict-budget journal interop check passed across JavaScript, Python, and Java.
- The stable release gate passed for `4.0.0`. Docs truth and the example matrix passed, with 34 examples available in each SDK. The combined docs-truth and matrix regression suite passed all 37 tests.
- The VitePress production build passed with VitePress 1.6.4.
- The chain-overhead benchmark was regenerated for `4.0.0` using the default seed and iteration counts. Its JSON schema validation passed. These runs are local and do not close the independent outside-rerun goal.
- JavaScript example lockfiles reference the 4.0.0 tarball and its verified SHA-512 integrity. Local `npm pack` output matched the integrity in all 21 registry-backed example locks.

These are local results. CI still needs to confirm Python 3.10 and 3.12, Node.js 18, 20, and 22, and OpenJDK 17 and 21. Local checks do not close the independent evidence goals below.

## Open follow-up and release verification

The release is proceeding under direct user direction while the following evidence goals stay open and visible.

- v3.2 still needs three verifiable adopters and an independent chain-overhead benchmark rerun.
- The v3.4 TaskRecord case study tracked in [issue #156](https://github.com/manojmallick/gavio/issues/156) remains open.
- The independent 300-case evaluation, provider-bill reconciliation, full six-variant G5d benchmark, six-participant usability study, 120-label DEV privacy suite, independent savings study, external compliance review, and regulated-industry pilot remain open.
- Issue [#169](https://github.com/manojmallick/gavio/issues/169) remains open for supported-runtime verification of the cross-SDK cost-evidence work.
- The local governance-store pilot is diagnostic evidence from one fresh process per SDK. It does not cover the full six-variant G5d protocol.

The software tests establish local behavior for the tested cases. They do not establish legal compliance, independent product accuracy, provider-invoice accuracy, production performance, or customer adoption.

## Remaining release operations

1. Keep release PR [#170](https://github.com/manojmallick/gavio/pull/170) open and ready for review.
2. Wait for the required GitHub CI matrix and documentation checks. Fix any failures before merging.
3. Merge the release PR, then create and push the annotated `v4.0.0` tag from the merged `main` commit.
4. Monitor the release workflow and verify PyPI, npm, Maven Central, the GitHub Release, and install smoke tests for all three SDKs.
5. After publication is verified, update the README and release-plan status from candidate to published. Preserve the open evidence list above.
