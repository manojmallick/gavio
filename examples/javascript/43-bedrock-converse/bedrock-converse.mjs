import { Gateway, GavioRequest, Provider } from 'gavio'
import { bedrockAdapter, bedrockToProviderPayload } from 'gavio/providers'

const model = process.env.BEDROCK_MODEL_ID ?? 'anthropic.claude-3-5-haiku-20241022-v1:0'
const messages = [
  { role: 'system', content: 'Answer clearly and briefly.' },
  { role: 'user', content: 'What information should an LLM audit record omit?' },
]

if (process.env.GAVIO_BEDROCK_LIVE !== '1') {
  const request = new GavioRequest({
    messages,
    model,
    provider: Provider.BEDROCK,
    residency: 'eu',
  })
  console.log('Offline preview. No LLM provider was called.')
  console.log(JSON.stringify(bedrockToProviderPayload(request), null, 2))
  console.log('Set GAVIO_BEDROCK_LIVE=1 to explicitly enable a real request.')
} else {
  const gateway = new Gateway({
    adapter: bedrockAdapter(),
    model,
  })
  const response = await gateway.complete({ messages, residency: 'eu' })
  console.log(response.content)
  console.log(JSON.stringify({
    provider: response.provider,
    model: response.model,
    modelVersion: response.modelVersion,
    usage: response.usage,
    usageBasis: response.metadata['usageBasis'],
    costAssessment: response.metadata['gavioCostAssessment'],
    providerRequestId: response.metadata['providerRequestId'],
  }, null, 2))
}
