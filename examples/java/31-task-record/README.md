# TaskRecord aggregation (Java)

Shows a planner and two child agents grouped by request metadata `runId`, prints
the content-free totals, and opens the Inspector Tasks tab.

From the repository root, install the local Java SDK modules and run:

```bash
mvn -f packages/gavio-java/pom.xml install -DskipTests
mvn -f examples/java/31-task-record/pom.xml compile exec:java
```

The example uses the mock provider and needs no API key.
