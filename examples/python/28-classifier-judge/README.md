# 28 - Classifier Judge + Fallback

Runs a classifier judge with a deliberately unavailable primary backend and a
local mock fallback. The report stores the classifier metadata and output hash,
not the rendered prompt or generated response.

```bash
pip install -r requirements.txt
python classifier_judge.py
```

See [Prompt Registry + Evals](../../../docs/prompt-registry-evals.md#classifier-judge-v33-preview)
and the shared contract in `spec/ClassifierJudge.schema.json`.
