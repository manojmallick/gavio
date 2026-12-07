# 21 · Eval CI Gate (Java)

Runs a deterministic prompt-release gate with a candidate score threshold,
baseline regression check, prompt/eval link, and metadata-safe report. The
Python-only `gavio eval run` CLI is not used here.

```bash
mvn -q compile exec:java
```
