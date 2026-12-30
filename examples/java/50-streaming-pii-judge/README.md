# Streaming PII judge (Java)

This offline F-REL-10 example splits a checksum-valid IBAN across scripted
provider chunks. The judge holds a bounded suffix, detects the IBAN, cancels the
provider subscription, emits only the safe prefix, and then reports
`PiiBlockedException`. It also demonstrates that no chunk after the breach was
consumed.

The provider is a local test double. No network request is made.

From the repository root, install the current SDK into your local Maven
repository, then run the example:

```bash
mvn -q -f packages/gavio-java/pom.xml install -DskipTests
mvn -q -f examples/java/50-streaming-pii-judge/pom.xml compile exec:java
```

The example uses the current source checkout because F-REL-10 is not part of the
published v4.1.0 package yet.
