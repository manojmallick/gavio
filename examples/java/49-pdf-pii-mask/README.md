# PDF PII masking contract (Java)

This offline example shows how an app-provided PDF scanner and masker fit into
Gavio's request pipeline. A custom adapter declares PDF support and sees the
replacement bytes after masking.

The scanner and masker are deterministic doubles. Their bytes are not a valid
PDF, and the example does not perform OCR or real PDF redaction. Replace them
with an application integration built on a PDF renderer and a redaction library
before using this path on documents.

From a source checkout, install the current SDK modules into the local Maven
repository, then run:

```bash
mvn -q -f packages/gavio-java/pom.xml install -DskipTests
mvn -q -f examples/java/49-pdf-pii-mask/pom.xml compile exec:java
```
