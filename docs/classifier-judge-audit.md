# Classifier judge audit records

F-EVAL-13 connects a configured `ClassifierJudge` to the SDK's existing
`AuditInterceptor`. Pass the same chain-enabled interceptor as the judge audit
sink. Each completed verdict is written in order, including cache hits and each
case in a batch.

## Python

```python
audit = AuditInterceptor(sink=my_audit_sink, hash_chain=True)
judge = ClassifierJudge([adapter], audit_sink=audit)
result = await judge.evaluate(request, config)
```

Import `AuditInterceptor` from `gavio.interceptors.audit` and `ClassifierJudge`
from `gavio.prompts`.

## JavaScript

```javascript
const audit = auditInterceptor({ sink, hashChain: true })
const judge = new ClassifierJudge(
  [adapter],
  new InMemoryClassifierJudgeCache(),
  audit,
)
const result = await judge.evaluate(request, config)
```

Import `auditInterceptor` from `gavio/interceptors/audit` and the judge classes
from `gavio/prompts`.

## Java

```java
AuditInterceptor audit = AuditInterceptor.builder()
        .sink(auditSink)
        .hashChain(true)
        .build();
ClassifierJudge judge = new ClassifierJudge(
        List.of(adapter), new InMemoryClassifierJudgeCache(), audit);
ClassifierJudgeResult result = judge.evaluate(request, config).join();
```

Import both audit types from `io.gavio.interceptors.audit` and judge types from
`io.gavio.prompts`.

## Record contents and failure behavior

The audit record has the normal `promptHash` and `responseHash` digests, plus a
`classifierJudge` object containing the case and rubric IDs, rubric version and
metadata-only result. The request prompt, generated answer and rubric criteria
are never included. The shape is defined by
[`ClassifierJudgeAudit.schema.json`](../spec/ClassifierJudgeAudit.schema.json);
Python and Java expose the top-level record key as `classifier_judge` to match
their snake-case audit record fields.

Verdict records require `hash_chain=True` / `hashChain: true`. If a verdict
cannot be appended, evaluation fails so the caller does not receive an
unrecorded result. The interceptor serializes chain appends and advances the
previous hash only after a successful sink write. Older records omit the new
optional member, preserving their existing hashes.

## v3.3 exit evidence

The checked-in [judge evidence report](../benchmarks/eval-judge-evidence/latest.json)
compares recorded labels with fixture labels and scales recorded integer
micro-USD values to cost per 1,000 cases. The classifier tier is cross-checked
against the shared known-good and deliberately bad rubric calibration vectors.
Criteria and frontier rows are golden calculation fixtures. None of these
values is a live provider bill, current price estimate or production accuracy
claim. CI checks the report against its fixtures and schema, then uploads it as
`eval-judge-evidence-latest-json`.
