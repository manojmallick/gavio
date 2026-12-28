---
description: "Gavio v4.1.0 release plan, implementation gates, evidence boundaries, package publication, and verification checklist."
---

# Gavio v4.1.0 release plan

**Status — not ready to release.** As of 2026-12-28, v4.0.0 is the latest
release. B1 and B2 are merged, along with Bedrock F-ADP-04 in [PR #186](https://github.com/manojmallick/gavio/pull/186)
and Mistral F-ADP-06 in [PR #188](https://github.com/manojmallick/gavio/pull/188).
Those two adapters passed their hosted checks. The planned v4.1 scope still
has three unfinished feature IDs and eight of the nine target inference paths.

Do not create the `v4.1.0` tag until the implementation and release gates below
are met, or the release scope is explicitly revised and documented. Track this
work in [issue #190](https://github.com/manojmallick/gavio/issues/190).

## Release scope and status

| Scope item | Current status | Release evidence needed |
|---|---|---|
| B1 cost attribution foundation | Merged in PR #182 | Retain its current runtime-event scope and compatibility limits. AuditRecord persistence remains a separate open design question in [issue #119](https://github.com/manojmallick/gavio/issues/119) |
| B2 provider inventory | Merged in PR #184 | Keep the accepted six-path baseline and separate Discovery Engine retrieval from inference-path counts |
| `F-ADP-04` Bedrock | Merged in PR #186 | Preserve the non-streaming, bearer-key-only scope and the absence of live or billing evidence |
| `F-ADP-06` Mistral | Merged in PR #188 | Preserve text-only streaming limits, estimated stream usage, and the absence of live or rate-card evidence |
| `F-ADP-07` vLLM/TGI | Not implemented | One maintained self-hosted compatibility path with pinned engine/version evidence and shared vectors |
| `F-ROUTE-01` policy routing | Not implemented | Deterministic capability, region, budget, and weight decisions with a recorded selection reason |
| `F-ROUTE-02` bounded fallback | Not implemented | Ordered fallback, bounded retries, and circuit breaking with fault-injection proof that residency and budget rules hold |

The target count is nine maintained inference paths. It includes the six B2
paths, Bedrock, Mistral, and one combined vLLM/TGI compatibility path.
Discovery Engine remains a separate retrieval integration. The current
provider status and feature acceptance criteria are recorded in the
[roadmap](/guide/roadmap) and [provider capability matrix](/guide/provider-matrix).

## Release gates

### 1. Complete provider coverage

- Implement F-ADP-07 with an explicit compatibility contract. Record the
  supported vLLM and TGI versions, model/tool requirements, and differences
  between engine variants. TGI's maintenance status must be stated clearly.
- Add shared request, response, tool, streaming, error, timeout, cancellation,
  and region-declaration vectors where those capabilities are supported.
- Pass the accepted vectors in Python, JavaScript, and Java. Unsupported
  behavior must reject before dispatch.
- Update the provider matrix to nine paths and keep Discovery Engine separate.

### 2. Complete routing and failover

- Implement F-ROUTE-01 so the same shared input produces the same selected
  provider and reason across all three SDKs. Include capability, region,
  budget, and configured-weight constraints.
- Implement F-ROUTE-02 with ordered fallback, bounded retries, and circuit
  breaking. Inject timeout, rate-limit, authentication, and server failures.
- Prove that retries and fallback cannot bypass residency or budget policy,
  erase uncertain dispatched spend, or misreport the selected provider.
- Publish reproducible routing and failure-path benchmark results with the
  commands, environment, seed, and interpretation limits.

### 3. Finish examples and documentation

- Add or update runnable examples for route selection and constrained
  fallback. Run them through the cross-SDK example matrix.
- Update the canonical provider matrix, roadmap, SDK guides, comparison,
  changelog, and VitePress pages from the merged implementation and evidence.
- Keep live compatibility, invoice accuracy, and regional processing claims
  separate from scripted-transport and mock evidence. Document unsupported
  capabilities and provider-specific limits.
- Review and resolve the docs build-tool dependency audit before release
  sign-off, or record a bounded owner-approved exception.

A fresh `npm audit` on `docs-vp` reports eight findings in the documentation
build dependency tree, including one critical, five high, and two moderate
advisories. The critical Vite advisory applies when a Vite development server
is exposed to the network. The production static build passed, and the finding
does not affect the published SDK runtime. This checkout resolves VitePress
1.6.4 to Vite 5.4.21, and npm reports no compatible automatic fix. Upgrade to a
compatible patched toolchain and rerun the audit and build, or record owner
approval with development servers restricted to loopback. See the [Vite
advisory](https://github.com/advisories/GHSA-p4f5-76q4-ffq7).
- Carry the Mistral status refresh from [PR #189](https://github.com/manojmallick/gavio/pull/189)
into the final release notes and site. The docs-only change passed 15 of 15
  hosted checks and records the merged adapter separately from release readiness.

### 4. Validate a release candidate

Run the full CI matrix and review its artifacts, including Python 3.10–3.12,
Node.js 18/20/22, Java 17/21, shared conformance vectors, examples, docs truth,
production documentation build, stable release gate, and benchmark checks.

The final release branch must pass at least these local checks:

```bash
python3 scripts/stable_release_gate.py --version 4.1.0 # docs-truth:ignore
node scripts/check-docs-truth.mjs
node --test scripts/check-docs-truth.test.mjs
```

Also run the full SDK test suites, example parity, and VitePress production
build. Upload the machine-readable benchmark and conformance evidence to CI.

The v4.1.0 stable gate currently fails because package versions and the docs
navigation still say 4.0.0, and the 4.1.0 changelog section and comparison
links do not exist yet. Those failures are expected before release preparation.
They must all pass on the release candidate.

### 5. Prepare and publish the release

1. Merge all accepted feature work and freeze the scope and evidence language.
2. Prepare a release PR that bumps Python, JavaScript, Java, runtime constants,
   lockfiles, all Java modules, examples, version maps, and install snippets in
   lockstep to 4.1.0.
3. Move the completed v4.1 changelog entries into a dated `4.1.0` section and
   keep a new `[Unreleased]` section with correct comparison links.
4. Pass the stable release gate and required hosted checks on the release PR.
5. Merge the release PR. Create and push annotated tag `v4.1.0` from that exact
   merged `main` commit.
6. Monitor tag workflows. The main release workflow publishes PyPI, npm, and
   Maven Central and creates the GitHub Release. The GitHub Packages workflow
   publishes the scoped npm package separately.
7. Verify workflow completion, registry versions, release notes, provenance,
   and fresh installs for all three SDKs. Record the commit, tag, workflow
   links, package results, and any propagation delay in this plan.

The required publishing secret names are configured in the repository as of
this plan's preparation. Recheck their validity and release permissions at the
release cut. Do not copy secret values into this document or logs.

## Evidence boundaries and decision rule

The current adapters have offline fixture evidence. PR #188's green CI and
scripted transports do not demonstrate live Mistral compatibility or billing.
The Bedrock adapter likewise has no live AWS or provider-bill evidence. Mistral
EU/US declarations cover supported inference endpoints only. They do not prove
where account, API-key, billing, or analytics data is handled.

The roadmap currently lists external provider evidence among the open v4.1
gates. Keep v4.1 on hold until that evidence is supplied, or record an explicit
owner-approved release exception that narrows the claims and leaves those
evidence goals visibly open. Do not describe a provider as live-validated or
claim a 4/5 evidence score without the required proof.

The older v3.2 adopter and independent benchmark rerun, the v3.4 TaskRecord
case study in [issue #156](https://github.com/manojmallick/gavio/issues/156),
and broader compliance studies are separate roadmap evidence goals. Carry
them forward transparently. Do not mark them complete as part of the v4.1
implementation work.

## Release decision

**Current decision — hold.** F-ADP-07, F-ROUTE-01, and F-ROUTE-02 are
unfinished, the nine-path inventory is incomplete, and external provider
evidence remains open. Begin version bumps and tag preparation only after the
implementation and evidence gates pass or the release exception is approved
and documented.
