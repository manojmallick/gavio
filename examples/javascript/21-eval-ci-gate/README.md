# 21 · Eval CI Gate (JavaScript)

Runs the same deterministic prompt-release gate as the Python API example:
candidate score threshold, baseline regression check, prompt/eval link, and a
metadata-safe report. The Python-only `gavio eval run` CLI is not used here.

```bash
npm install gavio@3.2.2
node eval-ci-gate.mjs
```
