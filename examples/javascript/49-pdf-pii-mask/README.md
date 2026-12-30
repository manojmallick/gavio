# PDF PII masking contract (JavaScript)

This offline example shows how an app-provided PDF scanner and masker fit into
Gavio's request pipeline. The custom adapter explicitly opts in to PDF support
and sees only the replacement bytes after masking.

The scanner and masker are deterministic doubles. Their bytes are not a valid
PDF, and the example does not perform OCR or real PDF redaction. Replace them
with an application integration built on a PDF renderer and a redaction library
before using this path on documents.

```bash
npm install
npm start
```
