# Vercel AI SDK middleware

This example runs `ai@7.1.22` on Node 22 with a local Gavio mock provider.
`generateText` and `streamText` both go through the Gavio Gateway. The sample
model's own provider methods throw if called, proving that Gavio handles the
provider request and policy path.

Vercel documents language-model middleware as experimental. Gavio buffers
streaming output until its post-interceptors finish, then emits the response
through the AI SDK stream. The bridge currently supports text prompts and
client-executed function tools. Multimodal inputs, provider-executed tools, and
tool-approval messages are rejected explicitly.

```bash
bash scripts/run-vercel-ai-sdk-example.sh
```

For application setup and compatibility details, see
[`docs/integrations/vercel-ai-sdk.md`](../../../docs/integrations/vercel-ai-sdk.md).
