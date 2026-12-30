# PDF PII masking contract (Python)

This offline example shows the F-SEC-11 boundary: a PDF scanner returns OCR
text and page-relative boxes, Gavio maps the configured PII detectors to those
boxes, and a masker returns replacement bytes before a PDF-capable adapter
receives the request.

The scanner and masker below are deterministic doubles. Their bytes are not a
valid PDF, and the example does not perform OCR or real PDF redaction. Replace
them with an application integration built on a PDF renderer and a redaction
library before using this path on documents.

```bash
pip install -e packages/gavio-py
python examples/python/49-pdf-pii-mask/pdf_pii_mask.py
```
