# Loop progress governance

This offline example uses a synthetic mock provider to show how the loop guard treats repeated
polling when a caller reports a monotonic state change. It also shows a stalled repeated action,
the blocked decision and recovery after a later signal. The `loopGuardProgressCounter` is
caller-declared. Gavio does not verify that it reflects real task progress. No tools are executed.

Run with a locally installed 4.0.0 Java SDK:

```bash
mvn -o compile exec:java
```
