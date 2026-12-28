import { Gateway, GavioRequest, Provider } from 'gavio'
import { mistralAdapter, mistralToProviderPayload } from 'gavio/providers'

const model = process.env.MISTRAL_MODEL ?? 'mistral-small-latest'
const region = process.env.MISTRAL_REGION ?? 'global'
const messages = [
  { role: 'system', content: 'Answer clearly and briefly.' },
  { role: 'user', content: 'Give one practical tip for debugging an agent tool call.' },
]
const adapter = mistralAdapter({ region })
const request = new GavioRequest({ messages, model, provider: Provider.MISTRAL })

if (process.env.GAVIO_MISTRAL_LIVE !== '1') {
  console.log('Offline preview. No LLM provider was called.')
  console.log(JSON.stringify({ endpointRegions: adapter.endpointRegions, request: mistralToProviderPayload(request) }, null, 2))
  console.log('Set GAVIO_MISTRAL_LIVE=1 to explicitly enable a real request.')
} else {
  const gateway = new Gateway({ adapter, model })
  const response = await gateway.complete({ messages, model })
  console.log(JSON.stringify({
    provider: response.provider,
    model: response.model,
    modelVersion: response.modelVersion,
    usage: {
      promptTokens: response.usage.promptTokens,
      completionTokens: response.usage.completionTokens,
      totalTokens: response.usage.totalTokens,
    },
    usageBasis: response.metadata['usageBasis'],
    costAssessment: response.metadata['gavioCostAssessment'],
    providerRequestId: response.metadata['providerRequestId'] ?? null,
  }, null, 2))
}
