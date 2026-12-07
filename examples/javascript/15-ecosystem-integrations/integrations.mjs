import { integrationAdapterPayload } from 'gavio/integrations'

const adapters = [
  'litellm',
  'promptfoo',
  'langfuse',
  'openlit',
  'langchain',
  'langgraph',
  'vercel-ai-sdk',
]
const event = {
  traceId: 'trace_adapter_tour',
  type: 'trace.end',
  data: {
    status: 'ok',
    latencyMs: 73,
    costUsd: 0.0184,
    provider: 'openai',
    model: 'gpt-4o-mini',
    content: 'synthetic response text that must not appear in output',
  },
}
const metadata = {
  tenant: 'acme',
  feature: 'support-chat',
  environment: 'dev',
  workflow: 'adapter-tour',
  prompt: 'synthetic prompt text that must not appear in output',
}
const forbidden = [event.data.content, metadata.prompt]

for (const adapter of adapters) {
  const result = integrationAdapterPayload(adapter, event, {
    metadata,
    operation: 'support.release',
  })
  const serialized = JSON.stringify(result)
  if (forbidden.some((text) => serialized.includes(text))) {
    throw new Error(`${adapter} payload exposed raw prompt or response content`)
  }
  console.log(`${adapter}: ${result.kind}; payload keys=${Object.keys(result.payload).join(',')}; raw content omitted`)
}
