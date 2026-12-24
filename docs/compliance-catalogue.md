# EU Compliance Control Catalogue

Feature ID: `F-COMP-01`

The versioned catalogue maps selected regulatory articles to Gavio artifacts
and identifies the evidence an organization must supply separately. It covers
DORA Articles 28–30, GDPR Articles 5, 25, 30 and 32, EU AI Act Articles 12 and
13, and NIS2 Article 21. The canonical data is
[`test-vectors/compliance/control-catalogue.json`](../test-vectors/compliance/control-catalogue.json),
validated against
[`spec/ComplianceControlCatalogue.schema.json`](../spec/ComplianceControlCatalogue.schema.json).

## Assurance boundary

The catalogue is an engineering evidence aid. It is not legal advice, a legal
interpretation for a specific organization, or a determination that an entity
complies with any law. Applicability depends on the organization, processing,
AI system, jurisdiction, and current legal requirements. The mappings identify
selected evidence Gavio can produce when configured; they also name gaps and
external records needed for a fuller review.

The `integrity.value` field is a lowercase SHA-256 digest. To calculate it,
SDKs recursively sort object keys, preserve array order, serialize compact JSON
as UTF-8, replace `integrity.value` with JSON `null`, and hash those bytes. The
digest detects edits to the catalogue. It is unkeyed, does not identify a
publisher, and is not a private-key signature.

## Verify the catalogue

Python:

```python
import json
from pathlib import Path
from gavio.interceptors.pii import verify_compliance_catalogue

catalogue = json.loads(Path("test-vectors/compliance/control-catalogue.json").read_text())
if not verify_compliance_catalogue(catalogue):
    raise ValueError("catalogue structure or integrity check failed")
```

JavaScript:

```javascript
import { readFileSync } from 'node:fs'
import { verifyComplianceCatalogue } from 'gavio/interceptors/pii'

const catalogue = JSON.parse(readFileSync('test-vectors/compliance/control-catalogue.json', 'utf8'))
if (!verifyComplianceCatalogue(catalogue)) throw new Error('catalogue verification failed')
```

Java:

```java
import io.gavio.interceptors.pii.policy.ComplianceCatalogueVerifier;
import io.gavio.json.Json;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;

Map<String, Object> catalogue = Json.parseObject(
        Files.readString(Path.of("test-vectors/compliance/control-catalogue.json")));
if (!ComplianceCatalogueVerifier.verify(catalogue)) {
    throw new IllegalStateException("catalogue verification failed");
}
```

`verify_compliance_catalogue`, `verifyComplianceCatalogue`, and
`ComplianceCatalogueVerifier.verify` return false when the supported structure
is invalid, the digest is malformed, or content no longer matches the digest.
The digest helpers can calculate the value for a structurally valid catalogue
whose `integrity.value` is `null`.

## Regulatory sources and scope notes

Each catalogue row points to the official EUR-Lex instrument text:

- [DORA — Regulation (EU) 2022/2554](https://eur-lex.europa.eu/eli/reg/2022/2554/oj/eng), Articles 28–30: third-party risk, concentration assessment, and contract provisions for in-scope financial entities.
- [GDPR — Regulation (EU) 2016/679](https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng), Articles 5, 25, 30 and 32: processing principles, design and default, processing records, and security measures.
- [EU AI Act — Regulation (EU) 2024/1689](https://eur-lex.europa.eu/eli/reg/2024/1689/oj/eng), Articles 12–13: logging and transparency/information duties for high-risk AI systems, as applicable.
- [NIS2 — Directive (EU) 2022/2555](https://eur-lex.europa.eu/eli/dir/2022/2555/oj/eng), Article 21: cybersecurity risk-management measures for in-scope essential and important entities, subject to national implementation.

The catalogue preserves the article boundaries. For example, Gavio runtime
events do not establish complete lifetime logging under the AI Act, and
provider-region metadata does not establish DORA concentration risk or required
contract clauses. Review the `applicability`, `limitations`, and
`externalEvidenceRequired` fields before using a mapping in an assessment.

The shared cross-SDK vector is also exercised by runnable example 34 in
[Python](../examples/python/34-compliance-catalogue/),
[JavaScript](../examples/javascript/34-compliance-catalogue/), and
[Java](../examples/java/34-compliance-catalogue/).

For a complete framework- and period-specific evidence file that embeds this
catalogue and a verified residency Trust Bundle, see
[Compliance Evidence Export](./compliance-evidence-export.md) (F-COMP-02).
