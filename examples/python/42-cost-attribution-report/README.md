# Persisted cost attribution report (Python)

This v4.1 candidate example reads a shared synthetic runtime-event fixture and
groups modeled spend by the provider attempt that ran. It shows a primary call,
a billed fallback retry, exact currency totals and the report's event-window
boundary. It makes no provider request.

The report builder is not part of the published v4.0.0 package. From a source
checkout with the candidate Python package available, run:

```bash
PYTHONPATH=packages/gavio-py python3 examples/python/42-cost-attribution-report/cost_attribution_report.py
```

Expected output:

```text
Synthetic persisted runtime events; no LLM provider was called.
Primary attempt: 0.001000000000 USD. Backup retry: 0.002000000000 USD.
Known modeled subtotal: 0.003000000000 USD; COMPLETE coverage.
These modeled values cover this event window, not a provider invoice.
```
