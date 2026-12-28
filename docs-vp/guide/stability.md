---
description: "The Gavio 1.0 stable release gate, API compatibility guarantee, LTS policy, and release-readiness checks."
---

# Stability

Gavio `1.0.0` established the stable API and release gate for the Python,
JavaScript, and Java SDKs. The current published release is `4.0.0`. This page
records the compatibility policy, dated LTS commitment, and support terms that
are still awaiting confirmation.

## API stability

After `1.0.0`, public APIs follow Semantic Versioning:

| Release | Compatibility promise |
|---|---|
| Patch | backward-compatible bug and security fixes |
| Minor | backward-compatible features and documented additions |
| Major | breaking changes |

The stable surface includes documented SDK imports/exports, Java artifacts,
request/response models, JSON schemas in `spec/`, shared test vectors, documented
configuration, and Inspector endpoints.

## LTS

The `1.x` line receives LTS coverage from 2026-07-12 through 2028-07-12.
Critical security fixes target patch releases within 24 hours where
feasible, and compatibility fixes prioritize the supported Python, Node.js, and
Java versions exercised by CI.

## Supported release lines

The only dated support commitment beyond the current release label is the `1.x`
LTS end date. Terms for other lines await owner confirmation.

| Line | Status | Supported scope | End date | Security contact | Migration or release reference |
|---|---|---|---|---|---|
| `1.x` | LTS | Security and compatibility fixes described above | `2028-07-12` | [`security@gavio.io`](mailto:security@gavio.io) or [GitHub Security Advisories](https://github.com/manojmallick/gavio/security/advisories/new) | [Changelog](https://github.com/manojmallick/gavio/blob/main/CHANGELOG.md), historical notes only |
| `2.x` | Owner confirmation pending | Owner confirmation pending | Owner confirmation pending | Same security routes above | [Changelog](https://github.com/manojmallick/gavio/blob/main/CHANGELOG.md), no dedicated migration guide is published |
| `3.x` | Owner confirmation pending | Owner confirmation pending | Owner confirmation pending | Same security routes above | [Changelog](https://github.com/manojmallick/gavio/blob/main/CHANGELOG.md), no dedicated migration guide is published |
| `4.x` | Current published release is `v4.0.0`; v4.1.0 publication is authorized under a scoped owner exception while external Bedrock/Mistral evidence remains open | Owner confirmation pending | Owner confirmation pending | Same security routes above | [Changelog](https://github.com/manojmallick/gavio/blob/main/CHANGELOG.md), no dedicated migration guide is published |

The changelog is a release reference and does not replace version-specific
upgrade instructions. A published package does not imply a support window.

## Stable release gate

Maintainers run the release gate before publishing. The version argument must
match the candidate being validated. The following command validates the v4.1.0 release candidate:

```bash
python3 scripts/stable_release_gate.py --version 4.1.0
```

The tag workflow runs the same check with the pushed tag:

```bash
python3 scripts/stable_release_gate.py --tag "$GITHUB_REF_NAME"
```

The gate checks lockstep SDK versions, changelog links, release docs, security
and stability docs, benchmark evidence, workflow wiring, package hygiene, and
zero mandatory Python core dependencies.

See [`STABILITY.md`](https://github.com/manojmallick/gavio/blob/main/STABILITY.md)
for the full policy.
