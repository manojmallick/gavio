# Mistral chat and token accounting

This example previews the native Mistral Chat Completions request without
making a provider call. A real, potentially billable request requires the
explicit `GAVIO_MISTRAL_LIVE=1` opt-in and `MISTRAL_API_KEY`.

From a source checkout with Python 3.10+:

```bash
PYTHONPATH=packages/gavio-py python3 examples/python/44-mistral-chat/mistral_chat.py
```

For a live call, set `MISTRAL_REGION` to `global`, `eu`, or `us` as appropriate
for the model and feature you use:

```bash
export MISTRAL_API_KEY='...'
export MISTRAL_REGION='eu'
GAVIO_MISTRAL_LIVE=1 PYTHONPATH=packages/gavio-py \
  python3 examples/python/44-mistral-chat/mistral_chat.py
```

The live output reports the model, provider-reported input/output token counts,
usage basis, structured cost assessment, and provider request ID without
printing prompt or response contents. Gavio has no bundled Mistral rate card,
so cost can remain unknown until a caller configures pricing. The text-only
stream API estimates usage from text, even though Mistral can include usage in
its final SSE event. Tool-bearing streaming requests are rejected.

Official EU/US endpoint declarations apply to inference only, where the model
and feature are supported. They do not establish regional location for Mistral
account, API-key, billing, or usage-analytics data. Global and arbitrary custom
base URLs remain region-unknown. Offline output proves local mapping only.
