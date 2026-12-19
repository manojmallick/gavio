# Task records and per-agent task budgets (Java)

Shows a planner and coder with separate `$0.03` budgets inside one request
metadata `runId`. The planner's third call is blocked when its estimated spend
would exceed its cap; the coder's separate budget still allows its call. Prints each agent's
spend and the content-free task totals, then opens the Inspector Tasks tab.

From the repository root, install the local Java SDK modules and run:

```bash
mvn -f packages/gavio-java/pom.xml install -DskipTests
mvn -f examples/java/31-task-record/pom.xml compile exec:java
```

The example uses a locally priced mock provider and needs no API key.
