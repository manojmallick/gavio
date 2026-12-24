# DORA Provider Register

Gavio can turn operator-maintained provider metadata and supplied runtime-event JSONL into
observed-provider rows for DORA information-register template B_05.01. The export ties each
row to one or more actual Gavio `provider.call.start` events, including the provider key, model,
attempt, trace ID, and event ID.

The templates are set by Commission Implementing Regulation (EU) 2024/2956. B_05.01 contains
provider identity, legal-name, person-type, headquarters, annual-cost, currency, and ultimate
parent fields. Its type-code instructions below reflect the [2025 corrigendum](https://eur-lex.europa.eu/eli/reg_impl/2024/2956/corrigendum/2025-09-19/oj/eng). The [EBA reporting FAQ](https://eba.europa.eu/sites/default/files/2025-02/5276b0df-4711-443f-a900-61b8a680ff67/20250214%20-%20DORA%20RoI%20reporting%20FAQ.pdf#page=14) addresses reporting preparation and data formats. See the [regulation and templates](https://eur-lex.europa.eu/eli/reg_impl/2024/2956/oj/eng) and the [EBA DORA reporting preparation page](https://www.eba.europa.eu/activities/direct-supervision-and-oversight/digital-operational-resilience-act/preparation-dora-application).

## Scope and assurance

The export is a B_05.01 provider-table input. It does not create the complete DORA register of
information. It does not cover contractual arrangements, services, functions, supply chains,
subcontractors, classifications, or other templates such as B_05.02. It does not determine
whether an arrangement is in scope or whether a provider is direct, intra-group, or a
subcontractor.

Provider names, identifiers, person type, headquarters, annual expense, and currency are
operator-supplied. Gavio checks their shape and selected relationships, but it does not verify
the identity, business-register records, country/currency membership, LEI/EUID validity, or
the provider's establishment jurisdiction. In particular, legal-person code selection must
follow the regulation's establishment rule, including LEI-only for legal persons not
established in the Union. Annual expense is required in this input and must reflect the
financial entity's own applicable accounting currency and reported amount.

The `sha256` values detect accidental or subsequent changes when compared with a trusted copy.
They are not digital signatures, publisher authentication, or a compliance finding. The
export retains the digest of the complete source register while including only observed
provider records in its `providers` and `doraRows` arrays. Keep the source register if you need
to verify its digest independently. Export verification checks the output digest, route
evidence, and derived rows.

## B_05.01 field mapping

| Source register field | B_05.01 column | Meaning |
|---|---|---|
| `identificationCode` | `.0010` | Provider identification code |
| `identificationCodeType` | `.0020` | `LEI`, `EUID`, `CRN`, `VAT`, `PNR`, or `NIN` |
| `additionalIdentificationCode` | `.0030` | Optional additional code |
| `additionalIdentificationCodeType` | `.0040` | Optional type for the additional code |
| `legalName` | `.0050` | Legal name in original Latin, Cyrillic, or Greek alphabet |
| `latinName` | `.0060` | Name in Latin alphabet |
| `personType` | `.0070` | `legal_person` or `individual_business`, mapped to the template wording |
| `headquartersCountry` | `.0080` | ISO 3166-1 alpha-2 code |
| `currency` | `.0090` | ISO 4217 alphabetic currency code for `.0100` |
| `annualExpense` | `.0100` | Annual expense or estimated cost, in units |
| `ultimateParentIdentificationCode` | `.0110` | Optional ultimate parent code |
| `ultimateParentIdentificationCodeType` | `.0120` | Optional code type matching the parent's identifier |

The current data-type instructions for `.0020` and `.0040` use the code types shown above.
The corrigendum changed `.0020` from a country-prefixed code-type form to the plain code
type values and corrected the `.0090` cross-reference to `.0100`.

## Runtime evidence

The exporter reads each JSONL record as a Gavio Inspector event. All records must have the
Inspector event envelope and a known Inspector event type. `provider.call.start` records must
also have a non-empty provider and model and an integer attempt of at least one. Other
well-formed Inspector events are ignored.
The export never copies content-bearing fields from other event types.

Gavio emits `provider.call.start` immediately before invoking the selected adapter. Therefore
the event records the provider actually selected, the model after `CostRouter` routing, and
each attempt that reached a provider call. The event file must still be complete for the
period or application you mean to represent. Calls made without an active runtime exporter
are absent from the supplied JSONL and cannot appear in the export.

Only providers seen in at least one valid `provider.call.start` event appear in `providers`
and `doraRows`. A configured but unused register entry is omitted. Each route-evidence record
contains `eventId`, `traceId`, `providerKey`, `model`, and `attempt`. Non-provider events such
as `trace.start` are not copied into the export.

## CLI

```bash
gavio compliance providers \
  --register provider-register.json \
  --events runtime-events.jsonl \
  --output dora-b05-01-input.json --pretty

gavio compliance verify provider-register.json
gavio compliance verify dora-b05-01-input.json
```

Use `--generated-at UTC_TIMESTAMP` for a deterministic output timestamp. Omit `--output` to
write JSON to stdout. The CLI refuses to overwrite the input register or event file.

## SDK APIs

Python exposes `build_dora_provider_register`, `verify_dora_provider_register`,
`dora_provider_register_digest`, `build_dora_provider_register_export`,
`verify_dora_provider_register_export`, and `dora_provider_register_export_digest` from
`gavio.interceptors.pii`. JavaScript exposes the camelCase names from
`gavio/interceptors/pii`. Java exposes the corresponding static methods on
`io.gavio.interceptors.pii.policy.DoraProviderRegister`.

The shared source register, event JSONL, and expected export are in
[`test-vectors/compliance/`](../test-vectors/compliance/). Example 37 exercises the same
vector across all three SDKs.
