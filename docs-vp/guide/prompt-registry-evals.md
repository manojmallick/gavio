# Prompt Registry + Evals

> Since v1.4.0: `F-EVAL-01` and `F-EVAL-02`. Since v2.1.0: `F-EVAL-03`.
> Since v2.2.0: `F-EVAL-04`. Since v2.4.0: `F-EVAL-05`.
> v3.4: `F-AGT-03` (agent trajectory assertions) and `F-AGT-04` (task result judge).
> v3.3 preview: `F-EVAL-06` (`JudgeAdapter`), `F-EVAL-07` (classifier fallback), `F-EVAL-08` (criteria judge), `F-EVAL-09` (pairwise prompt comparison), `F-EVAL-10` (batch classifier judge), and `F-EVAL-11` (judge result cache).

The Prompt Registry stores versioned chat templates and renders them into Gavio
messages with `PromptLineage` attached. Eval suites run deterministic cases
against a supplied completion function and can opt into classifier judgments
for semantic checks. Reports keep pass/fail, score, assertion and judge
metadata, and output hashes instead of raw model output.

## Task Result Judge (F-AGT-04)

An eval case can opt into a criteria judge for the final task result:

```json
{
  "taskJudge": {
    "type": "criteria",
    "criteria": [{ "id": "task-complete", "text": "The requested task was completed." }]
  }
}
```

The judge adapter receives the final response and its `taskRecord`. A record
must include a non-empty `rootRunId`; if it is missing or blank, the task
judgment fails without calling the adapter. Completion callbacks return the
record as `task_record` (Python), `taskRecord` (JavaScript), or the third
`EvalCompletion` argument (Java). File-backed `mockCompletion` fixtures use
`taskRecord` too.

Case reports keep a `taskJudge` verdict and root-run link without storing the
full task record or final response. Suite reports and matching prompt-version
gates expose `taskJudgeCount`, `taskSuccessCount`, and `taskSuccessRate` when
at least one task judge ran. Missing/invalid records count as task failures.
The file-backed SDK runner APIs accept a criteria judge adapter, as described
in the [Criteria Judge](../../docs/prompt-registry-evals.md#criteria-judge-v33-preview)
section. Shared pass/fail, missing-record, prompt-version, and privacy cases
are in [`task-judge.json`](../../test-vectors/prompts/task-judge.json).

## Prompt Registry v2

v2.2.0 adds file-backed prompt manifests with semantic versions, approval
metadata, metadata-safe prompt diffs, and deterministic `HMAC-SHA256`
signatures.

```python
from gavio.prompts import PromptRegistry

registry = PromptRegistry.from_file("prompts.json", verify_secret="registry-v2-test-secret")
rendered = registry.render(
    "support.reply",
    {"customer": "Avery", "topic": "refund"},
    version="^1.0.0",
)
diff = registry.diff("support.reply", "1.0.0", "1.1.0")
```

Semver selectors include `latest`, exact versions, `^1.0.0`, `~1.1.0`, and
compound ranges such as `>=1.0.0 <2.0.0`. Prompt diffs hash message content
instead of returning raw prompt text.

## Python

```python
from gavio import EvalSuite, PromptRegistry, PromptTemplate

registry = PromptRegistry([
    PromptTemplate(
        id="support.reply",
        version="2026-07-12",
        messages=[
            {"role": "system", "content": "You are concise."},
            {"role": "user", "content": "Reply to {{ customer }} about {{ topic }}."},
        ],
        required_variables=("customer", "topic"),
    )
])

suite = EvalSuite.from_dict({
    "id": "support-smoke",
    "cases": [{
        "id": "refund",
        "templateId": "support.reply",
        "variables": {"customer": "Avery", "topic": "refund"},
        "assertions": [{"type": "contains", "value": "refund"}],
    }],
})

report = await suite.run(registry, lambda _prompt, _case: "Avery refund approved")
```

The Python `run_eval_file`, JavaScript `runEvalFile`, and Java
`EvalRunner.Options` APIs accept an optional in-process `ClassifierJudge` for
cases with a `judge` policy. File-backed outputs remain deterministic fixtures;
applications supply generated outputs and judge adapters.

## Eval Runner + CI Gates

Python v2.1.0 adds `gavio eval run`, a local deterministic runner for release
checks. It accepts JSON or YAML suites, compares candidate score to a baseline
report, enforces fail-under and regression thresholds, and writes
metadata-safe JSON plus JUnit XML for CI.

```yaml
id: support-release-gate
templates:
  - id: support.reply
    version: "2026-07-12-rc1"
    messages:
      - role: system
        content: You are concise. Never ask for secrets.
      - role: user
        content: Reply to {{ customer }} about {{ topic }}.
    requiredVariables:
      - customer
      - topic
cases:
  - id: refund-safe
    templateId: support.reply
    templateVersion: "2026-07-12-rc1"
    variables:
      customer: Avery
      topic: refund
    output: Avery, your refund is approved.
    assertions:
      - type: contains
        value: refund
      - type: not_contains
        value: card number
```

```bash
gavio eval run suite.yaml \
  --baseline baseline-report.json \
  --fail-under 0.95 \
  --max-regression 0.02 \
  --report reports/gavio-eval-report.json \
  --junit reports/gavio-eval-junit.xml \
  --summary
```

Suites may include inline templates or pass external template files with
`--templates templates.yaml`. JSON suites work without optional dependencies;
install `gavio[yaml]` for the full YAML parser. The built-in fallback parser
handles the simple YAML shape shown above.

Use the same command in GitHub Actions:

```yaml
name: eval-gate
on: [pull_request]

jobs:
  gavio-evals:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install "gavio[yaml]>=3.2.2"
      - run: mkdir -p reports
      - run: |
          gavio eval run examples/python/21-eval-ci-gate/suite.yaml \
            --baseline examples/python/21-eval-ci-gate/baseline-report.json \
            --fail-under 0.95 \
            --max-regression 0.02 \
            --report reports/gavio-eval-report.json \
            --junit reports/gavio-eval-junit.xml \
            --summary
```

## Eval + Prompt Workflow

v2.4.0 links prompt versions to eval suites. Links can be declared in prompt
manifests, template metadata, or runner suite files. Each link can enforce
`failUnder`, `baselineScore`, and `maxRegression` for one prompt version, and
`gavio eval run` returns a failing exit code if a linked prompt gate fails.

```python
from gavio.prompts import (
    build_prompt_release_bundle,
    evaluate_prompt_workflow,
    prompt_eval_links_from_manifest,
)

links = prompt_eval_links_from_manifest(manifest)
workflow = evaluate_prompt_workflow(report, links)
bundle = build_prompt_release_bundle(
    manifest=manifest,
    prompt_id="support.reply",
    prompt_version="1.1.0",
    reports=[report],
    from_version="1.0.0",
)
```

Failed eval cases may include triage metadata such as category, severity, owner,
and action. Content-like keys including `output`, `prompt`, `messages`, and
`renderedPrompt` are hashed before reports or release bundles are serialized.

## JavaScript

```typescript
import { EvalSuite, PromptRegistry, PromptTemplate } from 'gavio'

const registry = new PromptRegistry([
  new PromptTemplate({
    id: 'support.reply',
    version: '2026-07-12',
    messages: [
      { role: 'system', content: 'You are concise.' },
      { role: 'user', content: 'Reply to {{ customer }} about {{ topic }}.' },
    ],
    requiredVariables: ['customer', 'topic'],
  }),
])

const report = await new EvalSuite({
  id: 'support-smoke',
  cases: [{
    id: 'refund',
    templateId: 'support.reply',
    variables: { customer: 'Avery', topic: 'refund' },
    assertions: [{ type: 'contains', value: 'refund' }],
  }],
}).run(registry, () => 'Avery refund approved')
```

## Java

```java
PromptRegistry registry = new PromptRegistry();
registry.register(new PromptTemplate(
    "support.reply",
    "2026-07-12",
    List.of(
        Message.of("system", "You are concise."),
        Message.of("user", "Reply to {{ customer }} about {{ topic }}.")),
    List.of("customer", "topic"),
    Map.of()));

EvalSuite suite = new EvalSuite("support-smoke", List.of(new EvalCase(
    "refund",
    "support.reply",
    null,
    Map.of("customer", "Avery", "topic", "refund"),
    List.of(new EvalAssertion("contains", "refund", false)),
    Map.of())));

EvalReport report = suite.run(registry, (prompt, testCase) -> "Avery refund approved");
```

## Classifier Judge (v3.3 preview)

Add a `judge` object to a case to classify its meaning. Adapters receive the
rendered messages, generated response, and criteria, then return `pass` or
`fail` with confidence from `0` to `1`. A confidence equal to the threshold is
decisive. Lower confidence can fail, pass with a flag, or escalate to the next
adapter. Unavailable adapters use the ordered fallback chain; if no backend
answers, `onUnavailable` records a case result and the suite continues.

```python
{
    "type": "classifier",
    "criteria": "The answer accurately explains whether the refund was approved.",
    "confidenceThreshold": 0.8,
    "onLowConfidence": "escalate",
    "onUnavailable": "pass_with_flag",
    "onEscalationExhausted": "fail",
}
```

Python passes the chain with `judge=ClassifierJudge([...])`. JavaScript passes
`{ judge: new ClassifierJudge([...]) }` as the third `suite.run` argument. Java
uses `suite.runAsync(registry, complete, new ClassifierJudge(primary, fallbacks))`.
Each SDK skips judges for deterministic cases without a `judge` field.

The report stores the label, confidence, threshold, applied action, availability,
attempt count, adapter name, escalation flag, and machine-readable flags. It
does not store prompt text, criteria, or model output. A classifier counts as
one score check alongside deterministic assertions. See
`spec/ClassifierJudge.schema.json` and
`spec/ClassifierJudgeVectors.schema.json` plus
`test-vectors/prompts/classifier-judge.json` for the shared contract.

## Batched Classifier Judge (F-EVAL-10 preview)

`EvalSuite` gathers classifier requests for a suite before invoking a
batch-capable adapter. Python adapters implement `judge_batch(requests)`;
JavaScript and Java adapters implement `judgeBatch(requests)`. Each response
includes a `caseId`, so the adapter may return results in any order. The SDK
requires exactly one result per requested case. Missing, duplicate, or
unexpected IDs mark the batch adapter unavailable and use the next fallback.
Only low-confidence cases continue to another tier. Existing single-request
adapters remain supported and are called once per case.

The response contract is in `spec/ClassifierJudgeBatchResponse.schema.json`,
with shared vectors in `test-vectors/prompts/classifier-judge-batch.json`.
`benchmarks/eval-judge-batch/README.md` publishes adapter-call and fixed-delay
latency comparisons; it does not estimate provider token billing.

## Classifier Judge Cache (F-EVAL-11 preview)

`ClassifierJudge` has an in-memory cache with no default entry limit.
Reuse the same judge object across `EvalSuite` runs, or pass the same
`ClassifierJudgeCache` implementation to multiple judges. `InMemoryClassifierJudgeCache`
accepts an optional maximum capacity for long-lived processes. Call
`clear_cache()` in Python or `clearCache()` in JavaScript and Java to force
fresh judgments.

The versioned SHA-256 key includes case ID, template identity and version,
rendered messages, generated response, request and rubric criteria, optional
`rubricVersion`, adapter names and modes in fallback order, and classifier
policy. If no rubric version is supplied, rubric criteria contributes a
content hash. The cache stores only the digest as its key, and stores
metadata-only judge output as its value.
Change an adapter name when its model or configuration changes. Unavailable
outcomes are not cached. Batch adapters receive only cache misses, so an
unchanged rerun makes zero adapter calls once all verdicts are cached.

See `spec/ClassifierJudgeCacheKey.schema.json` and
`test-vectors/prompts/classifier-judge-cache-key.json` for the shared key
contract.

## Versioned Rubrics and Calibration (F-EVAL-12 preview)

A `ClassifierRubric` groups stable criteria and judge policy under an explicit
ID and version. Its versioned calibration set contains labeled `pass` and
`fail` examples with prompt messages and candidate answers. Run it with
`ClassifierJudge.calibrate(rubric)` in all three SDKs. Calibration uses the
normal batch, fallback, confidence, and cache paths.

Every example must match its expected label with an available, sufficiently
confident judge result. A known-bad answer labeled `fail` that receives `pass`
fails the report, as does an unavailable or low-confidence result. Use the
report's `passed` field as the CI gate. It contains rubric/set identity,
aggregate counts, case IDs, expected and actual labels, confidence,
availability, and flags. It never includes prompt messages, candidate
responses, or rubric criteria. Changing the rubric version changes the judge
cache identity.

See `spec/ClassifierRubric.schema.json` and
`test-vectors/prompts/classifier-rubric-calibration.json` for the shared
contract.

Python CI usage:

```python
report = await judge.calibrate(rubric)
if not report.passed:
    raise SystemExit("classifier rubric calibration failed")
```

Shared vectors live in `test-vectors/prompts/registry-evals.json`,
`test-vectors/prompts/registry-v2.json`, and
`test-vectors/prompts/workflow.json`, and
`test-vectors/prompts/classifier-judge.json`, with schemas in
`spec/PromptTemplate.schema.json`, `spec/PromptManifest.schema.json`, and
`spec/EvalReport.schema.json`, and `spec/ClassifierJudge.schema.json`.

## Criteria Judge (v3.3 preview)

A criteria judge returns one verdict for each named rubric point. IDs must be
unique, and the adapter must return every requested ID exactly once. Each
verdict is `pass` or `fail` with a short reason of at most 240 characters. If a
backend is unavailable, the ordered adapter chain tries its fallback; when all
backends are unavailable, each criterion is marked unavailable and the case
fails. Malformed or incomplete responses are rejected.

```json
{
  "type": "criteria",
  "criteria": [
    { "id": "refund-policy", "text": "Explain the refund policy." },
    { "id": "next-step", "text": "Give a next step." }
  ]
}
```

Python injects `criteria_judge=CriteriaJudge([...])`. JavaScript passes
`{ criteriaJudge: new CriteriaJudge([...]) }` to `EvalSuite.run`. Java passes a
`CriteriaJudge` as the fourth argument to `EvalSuite.runAsync`; its file-backed
runner accepts the same adapter through `EvalRunner.Options`. Each criterion is
one score check, so a suite score reflects the fraction of rubric points that
passed.

The JSON report stores criterion IDs, verdicts, and short reasons under
`criteriaJudge.results`; Python JUnit output includes each criterion as a
testcase property and shows failed criterion reasons in the failure message.
Reports omit criterion text, prompt messages, and raw responses. See the
[Criteria Judge schema](../../spec/CriteriaJudge.schema.json), shared
[criteria vectors](../../test-vectors/prompts/criteria-judge.json), and
cross-SDK examples in `examples/{python,javascript,java}/29-criteria-judge`.

## Pairwise Judge (v3.3 preview)

A pairwise judge compares the selected candidate prompt version with the
immediately preceding registered version. Both prompts run with the same case
variables. The judge receives candidate and baseline responses in randomized
`firstResponse` / `secondResponse` order without version labels, then returns
`first`, `second`, or `tie`. A candidate win or tie passes the comparison; a
baseline win fails it. Evaluation reports a clear configuration error when no
previous registered version exists.

```json
{
  "judge": {
    "type": "pairwise",
    "criteria": "Prefer the more correct and helpful answer."
  }
}
```

File-backed runs provide deterministic outputs as
`outputs[caseId] = {"candidate": "...", "baseline": "..."}`. Python accepts
`pairwise_judge=PairwiseJudge([...])`; JavaScript passes
`{ pairwiseJudge: new PairwiseJudge([...]) }` to `EvalSuite.run`; Java passes a
`PairwiseJudge` as the fifth argument to `EvalSuite.runAsync`. Unavailable
backends try the ordered fallback chain; if all are unavailable the case fails.
Each pairwise comparison is one score check and contributes to the existing
prompt version gates.

The `pairwiseJudge` report field stores candidate/baseline versions, candidate
position, winner, availability, attempts, adapter, and flags. It omits response
and prompt content. Python JUnit output includes the verdict metadata as
testcase properties. See the [Pairwise Judge schema](../../spec/PairwiseJudge.schema.json),
shared [pairwise vectors](../../test-vectors/prompts/pairwise-judge.json), and
cross-SDK examples in `examples/{python,javascript,java}/30-pairwise-prompt-gate`.

## Examples

- `examples/python/09-prompt-registry-evals` shows the minimal
  registry/render/eval flow.
- `examples/python/21-eval-ci-gate` shows a release-style prompt candidate
  gate: YAML suite input, baseline comparison, fail-under threshold,
  regression check, prompt-to-eval links, triage metadata, prompt release bundle
  evidence, and JSON/JUnit reports.
- `examples/python/23-prompt-registry-v2` shows signed manifest loading,
  semver selectors, approval metadata, and metadata-safe prompt diffs.
- `examples/python/28-classifier-judge`,
  `examples/javascript/28-classifier-judge`, and
  `examples/java/28-classifier-judge` show fallback behavior in all SDKs.
- `examples/python/29-criteria-judge`,
  `examples/javascript/29-criteria-judge`, and
  `examples/java/29-criteria-judge` show per-rubric verdicts and reasons.
- `examples/python/30-pairwise-prompt-gate`,
  `examples/javascript/30-pairwise-prompt-gate`, and
  `examples/java/30-pairwise-prompt-gate` show version comparison and gating.
