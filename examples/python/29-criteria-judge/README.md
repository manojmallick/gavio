# 29 - Criteria Judge + Rubric Results

Runs a criteria judge with an unavailable primary backend and a local mock
fallback. The report includes criterion IDs, verdicts, and short reasons while
omitting the rendered prompt, rubric text, and generated response.

```bash
cd examples/python/29-criteria-judge && python -m pip install -r requirements.txt && python criteria_judge.py
```

See [Prompt Registry + Evals](../../../docs/prompt-registry-evals.md#criteria-judge-v33-preview)
and the shared contract in `spec/CriteriaJudge.schema.json`.
