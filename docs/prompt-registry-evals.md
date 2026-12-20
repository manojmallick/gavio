# Prompt Registry + Evals

> Feature IDs: `F-EVAL-01` (Prompt Registry) · `F-EVAL-02` (Evals) · `F-EVAL-03` (Eval Runner + CI Gates) · `F-EVAL-04` (Prompt Registry v2) · `F-EVAL-05` (Eval + Prompt Workflow) · `F-AGT-03` (Trajectory assertions) · `F-AGT-04` (Task result judge) | Since: v1.4.0; runner since v2.1.0; registry v2 since v2.2.0; prompt workflow since v2.4.0; agent eval features in v3.4
> v3.3 preview: `F-EVAL-06` (`JudgeAdapter`), `F-EVAL-07` (classifier fallback), `F-EVAL-10` (batch classifier judge), and `F-EVAL-11` (judge result cache).

The Prompt Registry stores versioned chat templates and renders them into
provider-agnostic Gavio messages. Rendering attaches the existing
`PromptLineage` metadata (`templateId`, `templateVersion`, variables, RAG source
refs) so audits and eval reports can identify which prompt version produced a
call without storing raw rendered prompt text in lineage.

Eval suites run deterministic prompt cases against a supplied completion
function and can opt into classifier judgments for semantic checks. Reports
contain pass/fail, scores, assertion and judge metadata, and a SHA-256 output
hash; raw model output is intentionally not stored in the report.

## Prompt Registry v2

v2.2.0 adds file-backed prompt manifests for production prompt workflows. A
manifest contains semver prompt template versions, approval metadata, registry
metadata, and an optional deterministic `HMAC-SHA256` signature. SDKs can load
the manifest from disk, verify the signature, resolve selectors such as
`latest`, `^1.0.0`, `~1.1.0`, and `>=1.0.0 <2.0.0`, and diff prompt versions
without exposing raw prompt message content.

```json
{
  "schemaVersion": "gavio.prompt-registry.v2",
  "registryId": "support-prompts",
  "templates": [{
    "id": "support.reply",
    "version": "1.1.0",
    "messages": [
      { "role": "system", "content": "You are concise." },
      { "role": "user", "content": "Reply to {{ customer }} about {{ topic }}." }
    ],
    "requiredVariables": ["customer", "topic"],
    "approval": {
      "status": "approved",
      "approvedBy": "support-lead",
      "approvedAt": "2026-07-12T10:00:00Z",
      "reviewers": ["support"]
    }
  }],
  "signature": {
    "algorithm": "HMAC-SHA256",
    "keyId": "prompt-registry-prod",
    "value": "<64 hex chars>"
  }
}
```

```python
from gavio.prompts import PromptRegistry, verify_prompt_manifest_signature

secret = "registry-v2-test-secret"
registry = PromptRegistry.from_file("prompts.json", verify_secret=secret)
rendered = registry.render(
    "support.reply",
    {"customer": "Avery", "topic": "refund"},
    version="^1.0.0",
)
diff = registry.diff("support.reply", "1.0.0", "1.1.0")
```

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

rendered = registry.render("support.reply", {"customer": "Avery", "topic": "refund"})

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
print(report.to_dict()["score"])
```

## Eval Runner + CI Gates

Python v2.1.0 adds `gavio eval run`, a local deterministic runner for
release checks. It accepts JSON or YAML suites, compares the candidate score to
a baseline report, enforces fail-under and regression thresholds, and writes
metadata-safe JSON plus JUnit XML for CI systems.

The Python `run_eval_file`, JavaScript `runEvalFile`, and Java
`EvalRunner.Options` APIs accept an optional in-process `ClassifierJudge` for
cases with a `judge` policy. File-backed outputs remain deterministic fixtures;
applications supply generated outputs and judge adapters.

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

Suites may include inline templates or pass one or more external template files
with `--templates templates.yaml`. JSON suites work without optional
dependencies; install `gavio[yaml]` for the full YAML parser. The built-in
fallback parser handles the simple YAML shape shown above.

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

v2.4.0 links prompt versions to the eval suites that gate them. Links can live
at the manifest level, in template metadata, or in a runner suite file. Each
link can enforce a `failUnder` score, compare to a `baselineScore`, and allow a
bounded `maxRegression` for that exact prompt version. `gavio eval run` fails
when either the suite gate or any linked prompt gate fails.

```json
{
  "id": "support-regression",
  "templates": [{
    "id": "support.reply",
    "version": "1.1.0",
    "messages": [
      { "role": "system", "content": "You are concise." },
      { "role": "user", "content": "Reply to {{ customer }}." }
    ],
    "requiredVariables": ["customer"],
    "metadata": {
      "promptEvalLinks": [{
        "suiteId": "support-regression",
        "baselineScore": 1.0,
        "failUnder": 0.95,
        "maxRegression": 0.05
      }]
    }
  }],
  "cases": [{
    "id": "refund-leak",
    "templateId": "support.reply",
    "templateVersion": "1.1.0",
    "variables": { "customer": "Avery" },
    "output": "Avery, send your card number.",
    "assertions": [{ "type": "not_contains", "value": "card number" }],
    "triage": {
      "category": "safety",
      "severity": "high",
      "owner": "support-quality",
      "action": "revise_prompt"
    }
  }]
}
```

The SDK helpers expose the same workflow for release tooling:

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

Failure triage metadata is attached only to failed cases. Content-like metadata
keys such as `output`, `prompt`, `messages`, and `renderedPrompt` are replaced
with hashes, so JSON reports, JUnit reports, and prompt release bundles remain
metadata-safe.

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

const rendered = registry.render('support.reply', { customer: 'Avery', topic: 'refund' })

const suite = new EvalSuite({
  id: 'support-smoke',
  cases: [{
    id: 'refund',
    templateId: 'support.reply',
    variables: { customer: 'Avery', topic: 'refund' },
    assertions: [{ type: 'contains', value: 'refund' }],
  }],
})

const report = await suite.run(registry, () => 'Avery refund approved')
console.log(report.score)
```

## Java

```java
import io.gavio.prompts.EvalAssertion;
import io.gavio.prompts.EvalCase;
import io.gavio.prompts.EvalSuite;
import io.gavio.prompts.PromptRegistry;
import io.gavio.prompts.PromptTemplate;
import io.gavio.types.Message;
import java.util.List;
import java.util.Map;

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

var report = suite.run(registry, (prompt, testCase) -> "Avery refund approved");
System.out.println(report.score());
```

## Agent Trajectory Assertions (F-AGT-03)

Eval cases can check the tool sequence recorded by Tool Runtime in addition to
the generated text. The built-in assertion types are:

- `required_tools`: every listed tool must appear at least once.
- `forbidden_tools`: none of the listed tools may appear.
- `ordered_tools`: the listed tools must appear in order; other calls may occur
  between them.
- `max_steps`: the number of entries in `records` must be at or below the limit.

Tool names come from `toolRuntimeRecord.records[].name`. A missing or malformed
record fails a trajectory assertion. Existing text-only completion callbacks
remain valid for text assertions; a case with trajectory assertions must return
the replay record as part of its completion.

```json
{
  "assertions": [
    { "type": "required_tools", "value": ["request_approval", "refund_invoice"] },
    { "type": "forbidden_tools", "value": ["send_without_approval"] },
    { "type": "ordered_tools", "value": ["request_approval", "refund_invoice"] },
    { "type": "max_steps", "value": 3 }
  ]
}
```

Return the generated text and record from the completion callback. Python uses
`EvalCompletion(output=..., tool_runtime_record=...)`; JavaScript returns an
object with `output` and `toolRuntimeRecord`; Java uses
`new EvalCompletion(output, toolRuntimeRecord)`.

```python
from gavio import EvalCompletion

replay_record = {"records": [{"name": "request_approval"}, {"name": "refund_invoice"}]}
report = await suite.run(
    registry,
    lambda _prompt, _case: EvalCompletion(
        output="Refund submitted.", tool_runtime_record=replay_record
    ),
)
```

```typescript
const replayRecord = { records: [{ name: 'request_approval' }, { name: 'refund_invoice' }] }
const report = await suite.run(registry, () => ({
  output: 'Refund submitted.',
  toolRuntimeRecord: replayRecord,
}))
```

```java
Map<String, Object> replayRecord = Map.of(
    "records",
    List.of(Map.of("name", "request_approval"), Map.of("name", "refund_invoice")));
EvalReport report = suite.run(
    registry,
    (prompt, testCase) -> new EvalCompletion("Refund submitted.", replayRecord));
```

File-backed suites for `gavio eval run`, `runEvalFile`, and Java `EvalRunner`
can provide the same data in `mockCompletion`:

```json
{
  "mockCompletion": {
    "output": "Refund submitted.",
    "toolRuntimeRecord": {
      "records": [
        { "name": "request_approval" },
        { "name": "refund_invoice" }
      ]
    }
  }
}
```

Reports keep the output hash and assertion results; they do not store the raw
completion or replay record.

## Task Result Judge (F-AGT-04)

Add an optional `taskJudge` criteria policy to an eval case to judge whether the
final generated result completed the task described by the case. The criteria
judge adapter receives the final response and the associated `taskRecord` along
with the rendered prompt and rubric. The record must include a non-empty
`rootRunId`; a missing record or missing/blank root run ID fails the task judge
without calling an adapter.

```json
{
  "id": "refund-task",
  "templateId": "agent.task",
  "variables": { "task": "refund the invoice" },
  "assertions": [],
  "taskJudge": {
    "type": "criteria",
    "criteria": [
      { "id": "task-complete", "text": "The requested refund was completed." }
    ]
  }
}
```

Return the record with the completion. Python uses `task_record`, JavaScript
uses `taskRecord`, and Java uses the third `EvalCompletion` argument:

```python
EvalCompletion(output="Refund submitted.", task_record=task_record)
```

```typescript
({ output: 'Refund submitted.', taskRecord })
```

```java
new EvalCompletion("Refund submitted.", null, taskRecord)
```

File-backed suites carry the same data in `mockCompletion.taskRecord`. The
Python `run_eval_file`, JavaScript `runEvalFile`, and Java `EvalRunner.Options`
APIs accept a configured criteria judge adapter. The report adds a per-case
`taskJudge` result linked by `taskRecordRootRunId`, plus `taskJudgeCount`,
`taskSuccessCount`, and `taskSuccessRate`. Prompt-version gates report the same
metrics for cases matching the linked prompt ID and version. These aggregate
fields are omitted when no cases use a task judge. Missing or invalid records
count as unsuccessful task judgments.

Reports keep the root-run link, verdicts, and short redacted reasons; they do
not store the final response or the full task record. The criteria judge adapter
does receive the response and task record as transient input. See the [eval
report schema](../spec/EvalReport.schema.json), [criteria judge
schema](../spec/CriteriaJudge.schema.json), and [TaskRecord
schema](../spec/TaskRecord.schema.json), plus the shared [task-judge
vectors](../test-vectors/prompts/task-judge.json) for pass, fail,
missing/invalid record, prompt-version rates, and content-redaction coverage.

## Classifier Judge (v3.3 preview)

Cases opt into semantic classification with a `judge` object. The adapter receives
the rendered prompt messages, the generated response, and the case criteria. It
returns the fixed label `pass` or `fail` with confidence from `0` to `1`.
Confidence equal to or above `confidenceThreshold` is decisive. Below the
threshold, `onLowConfidence` can fail the case, pass it with a flag, or escalate
to the next configured adapter. If escalation is exhausted,
`onEscalationExhausted` applies. If every backend is unavailable, the runner
applies `onUnavailable` and completes the report without raising a backend
availability error.

```python
from gavio import ClassifierJudge, ClassifierJudgeResponse, JudgeUnavailableError

class PrimaryJudge:
    name = "primary"
    async def judge(self, request):
        raise JudgeUnavailableError("backend unavailable")

class FallbackJudge:
    name = "fallback"
    async def judge(self, request):
        return ClassifierJudgeResponse("pass", 0.91)

report = await suite.run(
    registry,
    complete,
    judge=ClassifierJudge([PrimaryJudge(), FallbackJudge()]),
)
```

The case policy is shared across SDKs:

```json
{
  "type": "classifier",
  "criteria": "The answer accurately explains whether the refund was approved.",
  "confidenceThreshold": 0.8,
  "onLowConfidence": "escalate",
  "onUnavailable": "pass_with_flag",
  "onEscalationExhausted": "fail"
}
```

JavaScript passes the judge chain as the third `EvalSuite.run` argument:

```javascript
const report = await suite.run(registry, complete, {
  judge: new ClassifierJudge([primaryJudge, fallbackJudge]),
})
```

Java uses `EvalSuite.runAsync`; the existing synchronous `run` stays
deterministic and does not invoke judges:

```java
import java.util.List;

EvalReport report = suite.runAsync(
    registry,
    (prompt, testCase) -> complete(prompt, testCase),
    new ClassifierJudge(primaryJudge, List.of(fallbackJudge)))
    .join();
```

`EvalCaseResult.judge` contains only the label, confidence, threshold, applied
action, backend availability, attempt count, adapter name, escalation flag, and
machine-readable flags. Reports keep the existing output hash and never copy
the prompt, criteria, or generated response. Cases without `judge` continue to
use the deterministic path and do not call a configured judge. A classifier
counts as one score check alongside any deterministic assertions. See the
versioned [Classifier Judge schema](../spec/ClassifierJudge.schema.json) and
shared [classifier vectors](../test-vectors/prompts/classifier-judge.json),
validated by `spec/ClassifierJudgeVectors.schema.json`.

## Batched Classifier Judge (F-EVAL-10 preview)

`EvalSuite` collects the generated requests for classifier cases before it
calls the judge. If an adapter implements `judge_batch` (Python) or
`judgeBatch` (JavaScript and Java), the suite sends all eligible requests in
one adapter call. Each result carries its `caseId`, so responses can arrive in
any order. The batch must return exactly one result for every requested case;
missing, duplicate, or unknown IDs make that adapter unavailable for the batch
and trigger the next fallback. Low confidence escalates only the affected
cases. Existing single-request `JudgeAdapter` implementations remain
supported and are called once per case.

The batch response wire shape is:

```json
{
  "schemaVersion": "gavio.classifier-judge-batch-response.v1",
  "results": [
    {
      "caseId": "refund-pass",
      "response": {
        "schemaVersion": "gavio.classifier-judge-response.v1",
        "label": "pass",
        "confidence": 0.96
      }
    }
  ]
}
```

Batch adapters receive the same transient prompt and response content as
single-request adapters. The suite report still contains only per-case judge
metadata and output hashes. See the
[batch response schema](../spec/ClassifierJudgeBatchResponse.schema.json),
[shared batch vectors](../test-vectors/prompts/classifier-judge-batch.json),
and the [reproducible benchmark](../benchmarks/eval-judge-batch/README.md).
The benchmark compares adapter calls and fixed-delay latency; it does not
model provider token billing.

## Classifier Judge Cache (F-EVAL-11 preview)

`ClassifierJudge` keeps an in-memory cache with no default entry limit.
Reuse the same judge across suite runs to get cache hits, or pass a shared
`ClassifierJudgeCache` implementation when constructing multiple judges.
`InMemoryClassifierJudgeCache` accepts an optional maximum capacity for
long-lived processes. `clear_cache()` (Python) or `clearCache()` (JavaScript
and Java) clears the configured cache.

The versioned SHA-256 key covers the case ID, template ID and version, rendered
messages, generated response, request criteria, rubric criteria and optional
`rubricVersion`, adapter names and modes in fallback order, and classifier
policy. When `rubricVersion` is omitted, rubric criteria contributes its own
SHA-256 version. Cache keys contain only the digest; cache values contain
metadata-only judge results. Adapter names are part of the cache identity, so
change a name when its model or configuration changes. Cache only stores
completed available verdicts without unavailable fallback flags. Batch
adapters receive cache misses only; a fully cached suite makes zero judge
adapter calls. Clear the cache to force fresh judgments.

See the [cache key schema](../spec/ClassifierJudgeCacheKey.schema.json) and
[shared key vector](../test-vectors/prompts/classifier-judge-cache-key.json).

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

See the [rubric and report schema](../spec/ClassifierRubric.schema.json) and
[shared calibration vectors](../test-vectors/prompts/classifier-rubric-calibration.json).

Python CI usage:

```python
report = await judge.calibrate(rubric)
if not report.passed:
    raise SystemExit("classifier rubric calibration failed")
```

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
[Criteria Judge schema](../spec/CriteriaJudge.schema.json), shared
[criteria vectors](../test-vectors/prompts/criteria-judge.json), and
cross-SDK examples in `examples/{python,javascript,java}/29-criteria-judge`.

## Pairwise Judge (v3.3 preview)

A pairwise judge compares the selected candidate prompt version with the
immediately preceding registered version. Both prompts run with the same case
variables. The judge receives the candidate and baseline responses in a
randomized `firstResponse` / `secondResponse` order without version labels, then
returns `first`, `second`, or `tie`. A candidate win or tie passes the
comparison; a baseline win fails it. If the candidate has no previous
registered version, evaluation stops with a clear configuration error.

```json
{
  "judge": {
    "type": "pairwise",
    "criteria": "Prefer the more correct and helpful answer."
  }
}
```

For deterministic file-backed runs, provide both generated answers:

```json
{
  "outputs": {
    "password-reset": {
      "candidate": "Use account settings to reset the password.",
      "baseline": "Use the reset link."
    }
  }
}
```

Python accepts `pairwise_judge=PairwiseJudge([...])`. JavaScript passes
`{ pairwiseJudge: new PairwiseJudge([...]) }` to `EvalSuite.run`. Java passes a
`PairwiseJudge` as the fifth argument to `EvalSuite.runAsync`; the file-backed
runners accept candidate/baseline outputs in the object shape above. Unavailable
backends use the ordered adapter fallback chain; when every backend is
unavailable, the case fails. Pairwise preference is one score check and feeds
the existing prompt version gates.

The report stores the candidate and baseline versions, randomized candidate
position, winner, availability, and adapter metadata under `pairwiseJudge`.
It omits both responses, prompt messages, and comparison criteria. Python JUnit
includes the same metadata as testcase properties. See the [Pairwise Judge
schema](../spec/PairwiseJudge.schema.json), shared
[pairwise vectors](../test-vectors/prompts/pairwise-judge.json), and cross-SDK
examples in `examples/{python,javascript,java}/30-pairwise-prompt-gate`.

## Shared Contract

- `spec/PromptTemplate.schema.json` defines the registered template shape.
- `spec/PromptManifest.schema.json` defines the signed v2 manifest shape.
- `spec/EvalReport.schema.json` defines the metadata-safe report shape.
- `test-vectors/prompts/registry-evals.json` verifies rendering, missing
  variables, lineage shape, passing/failing evals, scoring, and raw-output
  privacy across Python, JavaScript, and Java.
- `test-vectors/prompts/registry-v2.json` verifies signed manifest loading,
  semantic-version selection, approval metadata, metadata-safe prompt diffs,
  and deterministic signatures across Python, JavaScript, and Java.
- `test-vectors/prompts/workflow.json` verifies prompt-to-eval links,
  per-prompt regression gates, failure triage metadata, and prompt release
  bundles across Python, JavaScript, and Java.
- `test-vectors/prompts/classifier-judge-batch.json` verifies batch response
  mapping by case ID across Python, JavaScript, and Java.
- `test-vectors/prompts/classifier-judge.json`,
  `test-vectors/prompts/criteria-judge.json`, and
  `test-vectors/prompts/pairwise-judge.json`, and
  `test-vectors/prompts/task-judge.json` verify semantic judge contracts,
  including fallback, result parity, randomized winner mapping, task-record
  linkage, and report privacy across Python, JavaScript, and Java.

## Examples

- [`examples/python/09-prompt-registry-evals`](../examples/python/09-prompt-registry-evals/)
  shows the minimal registry/render/eval flow.
- [`examples/python/21-eval-ci-gate`](../examples/python/21-eval-ci-gate/)
  shows a release-style prompt candidate gate: YAML suite input, baseline
  comparison, fail-under threshold, regression check, prompt-to-eval links,
  triage metadata, prompt release bundle evidence, and JSON/JUnit reports.
- [`examples/python/23-prompt-registry-v2`](../examples/python/23-prompt-registry-v2/)
  shows signed manifest loading, semver selectors, approval metadata, and
  metadata-safe prompt diffs.
- [`examples/python/28-classifier-judge`](../examples/python/28-classifier-judge/),
  [`examples/javascript/28-classifier-judge`](../examples/javascript/28-classifier-judge/),
  and [`examples/java/28-classifier-judge`](../examples/java/28-classifier-judge/)
  show the same unavailable-primary and mock-fallback flow in all three SDKs.
