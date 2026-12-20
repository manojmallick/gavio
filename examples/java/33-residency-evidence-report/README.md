# Residency Evidence Report

```bash
mvn -q compile exec:java
```

Builds a metadata-only report for a UTC half-open period from a complete audit
chain, verifies the trust bundle, and prints decision totals by outcome and
endpoint region. The bundle hash detects edits; it is not a private-key
signature.
