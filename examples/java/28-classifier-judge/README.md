# 28 - Classifier Judge + Fallback

This example uses a mock judge fallback after an unavailable primary backend.
It prints the metadata-only classifier decision and verifies that the generated
response is absent from the report.

From the repository root:

```bash
cd packages/gavio-java && mvn -pl gavio-core -am install -DskipTests
cd ../../examples/java/28-classifier-judge && mvn compile exec:java
```

See [Prompt Registry + Evals](../../../docs/prompt-registry-evals.md#classifier-judge-v33-preview)
and `spec/ClassifierJudge.schema.json`.
