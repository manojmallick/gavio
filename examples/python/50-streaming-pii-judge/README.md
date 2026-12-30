# Streaming PII judge (Python)

This offline F-REL-10 example splits a checksum-valid IBAN across scripted
provider chunks. The judge holds a bounded suffix, detects the IBAN, closes the
provider iterator, emits only the safe prefix, and then reports `PiiBlockedError`.
It also demonstrates that no chunk after the breach was consumed.

The provider is a local test double. No network request is made.

```bash
pip install -e packages/gavio-py
python examples/python/50-streaming-pii-judge/streaming_pii_judge.py
```

The example uses the current source checkout because F-REL-10 is not part of the
published v4.1.0 package yet.
