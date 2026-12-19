# 30 - Pairwise Prompt Gate

Compares candidate prompt version `2.0.0` with its immediate predecessor using
a local pairwise judge. Response order is randomized, the winner is mapped back
to candidate/baseline, and the result feeds a prompt version gate. Reports keep
only version and verdict metadata.

```bash
cd examples/python/30-pairwise-prompt-gate && python -m pip install -r requirements.txt && python pairwise_prompt_gate.py
```

See [Prompt Registry + Evals](../../../docs/prompt-registry-evals.md#pairwise-judge-v33-preview)
and the shared contract in `spec/PairwiseJudge.schema.json`.
