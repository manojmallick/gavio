# 28 - Classifier Judge + Fallback

Runs a classifier judge with a deliberately unavailable primary backend and a
local mock fallback. The report stores classifier metadata and an output hash,
not the rendered prompt or generated response.

```bash
cd ../../../packages/gavio-js && npm install && npm run build
cd ../../examples/javascript/28-classifier-judge && npm install && npm start
```

See [Prompt Registry + Evals](../../../docs/prompt-registry-evals.md#classifier-judge-v33-preview)
and the shared contract in `spec/ClassifierJudge.schema.json`.
