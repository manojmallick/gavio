# Vercel AI SDK integration

Since: metadata helpers in `1.9.0`, runtime bridge planned for `4.2.0`

The optional JavaScript bridge implements Vercel AI SDK language-model
middleware and routes model requests through a configured Gavio Gateway. Gavio
owns provider dispatch, policy, residency checks, runtime events, and response
accounting. The wrapped AI SDK model supplies the model ID. Its provider call
methods are bypassed.

## Compatibility and stability

The repository example and CI currently test `ai@7.1.22` on Node 22. Vercel
documents language-model middleware as an experimental API. The bridge uses
the V4 middleware specification and should be revalidated when the AI SDK
changes its middleware or model specification.

Install Gavio, the AI SDK, and the provider package used to create the wrapped
model. Configure provider credentials on the Gavio side. The tested versions
and framework compatibility notes are in the
[framework compatibility matrix](./framework-compatibility.md).

## Configure a governed model

Configure the Gavio Gateway with the provider adapter, credentials, and
interceptors your application requires. The AI SDK model object is used for
model identity and SDK compatibility. Calls are dispatched by Gavio.

```javascript
import { generateText, streamText, wrapLanguageModel } from 'ai'
import { openai } from '@ai-sdk/openai'
import { Gateway } from 'gavio'
import { createGavioVercelAiSdkMiddleware } from 'gavio/frameworks/vercel-ai-sdk'

const gateway = new Gateway({ provider: 'openai', model: 'gpt-4o' })
const model = wrapLanguageModel({
  model: openai('gpt-4o'),
  middleware: createGavioVercelAiSdkMiddleware({
    gateway,
    agentId: 'support-agent',
    sessionId: 'support-session',
    metadata: { tenant: 'acme', feature: 'support-chat' },
  }),
})

const generated = await generateText({ model, prompt: 'Summarize the approved sources.' })
console.log(generated.text, generated.providerMetadata?.gavio)

const streamed = streamText({ model, prompt: 'Summarize the approved sources.' })
for await (const delta of streamed.textStream) process.stdout.write(delta)
```

Gavio trace ID, provider, model, token usage, latency, cost, cache status, and
interceptor names are returned as `providerMetadata.gavio`. Common generation
settings and provider options for the configured Gavio provider are forwarded.
Function tools and tool history are normalized through Gavio.

Streaming is buffered until Gavio post-interceptors finish, then emitted as an
AI SDK stream. The bridge currently supports text prompts and client-executed
function tools. Multimodal inputs, provider-executed tools, and tool-approval
messages fail explicitly. The offline example shows the same path with a local
mock provider.

```bash
bash scripts/run-vercel-ai-sdk-example.sh
```

The example does not require provider credentials or network access.

## Metadata helper

The dependency-light catalog helper remains available for applications that
only need stable labels.

```javascript
import { integrationMetadata } from 'gavio/integrations'

const metadata = integrationMetadata('vercel-ai-sdk', {
  tenant: 'acme',
  feature: 'support-chat',
  environment: 'prod',
})
```

For middleware details, see Vercel's
[language-model middleware guide](https://ai-sdk.dev/docs/ai-sdk-core/middleware)
and the [middleware API reference](https://ai-sdk.dev/docs/reference/ai-sdk-core/language-model-v2-middleware).
