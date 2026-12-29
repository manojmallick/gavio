import assert from 'node:assert/strict'

import { generateText, streamText, wrapLanguageModel } from 'ai'
import { Gateway } from 'gavio'
import { createGavioVercelAiSdkMiddleware } from 'gavio/frameworks/vercel-ai-sdk'
import { mockProvider } from 'gavio/providers'

const gateway = new Gateway({
  adapter: mockProvider({ response: 'A governed local response.' }),
})

const providerModel = {
  specificationVersion: 'v4',
  provider: 'example.mock',
  modelId: 'mock-model',
  supportedUrls: {},
  doGenerate() {
    throw new Error('the wrapped provider should be bypassed')
  },
  doStream() {
    throw new Error('the wrapped provider should be bypassed')
  },
}

const model = wrapLanguageModel({
  model: providerModel,
  middleware: createGavioVercelAiSdkMiddleware({
    gateway,
    metadata: { tenant: 'demo', feature: 'vercel-ai-sdk-example' },
  }),
})

const generated = await generateText({ model, prompt: 'What did Gavio govern?' })
assert.equal(generated.text, 'A governed local response.')
assert.equal(generated.providerMetadata?.gavio?.provider, 'mock')
assert.equal(generated.providerMetadata?.gavio?.model, 'mock-1')

const streamedResult = streamText({ model, prompt: 'Show the same response as a stream.' })
let streamedText = ''
for await (const delta of streamedResult.textStream) streamedText += delta
assert.equal(streamedText, 'A governed local response.')

console.log(JSON.stringify({
  generate: {
    text: generated.text,
    usage: generated.usage,
    gavio: generated.providerMetadata?.gavio,
  },
  stream: { text: streamedText },
}, null, 2))
