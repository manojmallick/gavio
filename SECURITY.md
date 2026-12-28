# Security Policy

Gavio is security infrastructure — it guards PII, credentials, and audit trails
on the path between applications and LLM providers. We take vulnerabilities
seriously.

## Supported versions

| Version | Supported |
|---|---|
| 4.x | Current release line (`v4.0.0`). Support scope and end date await owner confirmation |
| 3.x | Support scope and end date await owner confirmation |
| 2.x | Support scope and end date await owner confirmation |
| 1.x | LTS through 2028-07-12 |
| pre-1.0 minors | Not supported after 1.0.0 |

The detailed release-line scope, security contact, date, and migration-reference
matrix is maintained in [STABILITY.md](./STABILITY.md#supported-release-lines).
Dates for 2.x, 3.x, and 4.x are not inferred from release dates.

## Reporting a vulnerability

**Do not open a public issue for security vulnerabilities.**

Report privately via GitHub's [Security Advisories](https://github.com/manojmallick/gavio/security/advisories/new)
(preferred) or email `security@gavio.io`.

Please include:
- affected SDK(s) and version(s),
- a description and impact assessment,
- reproduction steps or a proof of concept,
- any suggested remediation.

### What to expect

- **Acknowledgement** within 3 business days.
- **Triage + severity assessment** within 7 business days.
- **Fix timeline** shared after triage. Critical fixes ship as a patch release
  within 24 hours where feasible.
- **Credit** in the advisory and `CHANGELOG.md` (opt-out available).

## Handling of sensitive data

Gavio is designed so that:
- when `PiiGuard` is registered, configured scanners can redact recognized
  supported patterns before provider dispatch (F-SEC-01). Unsupported formats
  may be missed and benign text may be matched;
- audit records store **content hashes only** (SHA-256), never raw prompt or
  response text (F-OBS-01);
- API keys and secrets are detected by the secret scanner (F-SEC-04).

If you find a path where a value that the configured scanner is expected to
recognize reaches a provider or retained output unredacted, or where credentials
reach a provider, log, or audit sink unexpectedly, treat it as a **high-severity**
report. Follow the [documented detector and capture limits](./docs/interceptors.md#pii-guard-f-sec-01).

## Disclosure

We follow coordinated disclosure. Once a fix is released, we publish an advisory
with a CVE where applicable and a `### Security` entry in the changelog.
