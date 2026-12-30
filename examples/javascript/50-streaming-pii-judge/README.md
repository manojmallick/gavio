# Streaming PII judge (JavaScript)

This offline F-REL-10 example splits a checksum-valid IBAN across scripted
provider chunks. The judge holds a bounded suffix, detects the IBAN, cancels the
provider iterator, emits only the safe prefix, and then reports `PiiBlockedError`.
It also demonstrates that no chunk after the breach was consumed.

The provider is a local test double. No network request is made.

```bash
npm install
npm start
```

The example uses the current source checkout because F-REL-10 is not part of the
published v4.1.0 package yet.
