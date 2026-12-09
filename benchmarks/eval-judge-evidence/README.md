# v3.3 judge evidence

`latest.json` is generated from `fixtures.json`:

```sh
node benchmarks/eval-judge-evidence/generate.mjs
node benchmarks/eval-judge-evidence/generate.mjs --check
python3 benchmarks/eval-judge-evidence/validate.py
```

See [classifier judge audit setup](../../docs/classifier-judge-audit.md) for
cross-SDK wiring instructions and how to read the report.

The report publishes agreement and recorded cost per 1,000 cases for the
deterministic, classifier, criteria and frontier tiers. Agreement compares each
fixture's expected label with its recorded judge label. Cost is summed from
integer micro-USD values in the fixtures and scaled to 1,000 cases.

These are deterministic offline fixture values. The classifier examples are
checked against the known-good and deliberately bad rubric calibration outcomes
in `test-vectors/prompts/classifier-rubric-calibration.json`; its digest is in
the report. The other tier rows are checked-in golden fixtures used to verify
the report calculations. The recorded costs are not measured provider bills or current price estimates, and
the report makes no production accuracy claim. CI checks the generated file,
validates its schema and uploads `latest.json` as the
`eval-judge-evidence-latest-json` artifact.
