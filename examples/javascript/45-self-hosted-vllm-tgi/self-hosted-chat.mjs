import { createServer } from 'node:http'
import { Gateway } from 'gavio'
import { tgiAdapter, vllmAdapter } from 'gavio/providers'

const engine = (process.env.GAVIO_SELF_HOSTED_ENGINE ?? 'vllm').toLowerCase()
if (!['vllm', 'tgi'].includes(engine)) throw new Error("GAVIO_SELF_HOSTED_ENGINE must be 'vllm' or 'tgi'")
const model = process.env.GAVIO_SELF_HOSTED_MODEL ?? 'fixture-chat-model'
const messages = [
  { role: 'system', content: 'Answer clearly and briefly.' },
  { role: 'user', content: 'Give one practical tip for debugging an agent tool call.' },
]
const live = process.env.GAVIO_SELF_HOSTED_LIVE === '1'

async function run(baseUrl) {
  const adapter = (engine === 'vllm' ? vllmAdapter : tgiAdapter)({
    baseUrl,
    apiKey: live ? undefined : '',
    timeoutMs: 30_000,
  })
  const response = await new Gateway({ adapter, model }).complete({
    messages,
    options: { maxTokens: 64 },
  })
  console.log(JSON.stringify({
    mode: live ? 'self-hosted-live' : 'scripted-local',
    provider: response.provider,
    model: response.model,
    modelVersion: response.modelVersion,
    responseContent: response.content,
    usage: {
      promptTokens: response.usage.promptTokens,
      completionTokens: response.usage.completionTokens,
      totalTokens: response.usage.totalTokens,
    },
    usageBasis: response.metadata['usageBasis'],
    costAssessment: response.metadata['gavioCostAssessment'],
    providerRequestId: response.metadata['providerRequestId'] ?? null,
    endpointRegions: adapter.endpointRegions,
  }, null, 2))
}

if (live) {
  const port = engine === 'vllm' ? '8000' : '8080'
  await run(process.env[`${engine.toUpperCase()}_BASE_URL`] ?? `http://localhost:${port}`)
} else {
  const server = createServer((request, response) => {
    if (request.method === 'GET' && request.url === '/health') {
      response.writeHead(200).end()
      return
    }
    if (request.method !== 'POST' || request.url !== '/v1/chat/completions') {
      response.writeHead(404).end()
      return
    }
    request.resume()
    request.on('end', () => {
      response.writeHead(200, {
        'Content-Type': 'application/json',
        'x-request-id': 'scripted-self-hosted-request',
      }).end(JSON.stringify({
        id: 'scripted-local-call',
        model: 'fixture-chat-model-v2',
        choices: [{
          index: 0,
          message: { role: 'assistant', content: 'Keep the tool schema and tool result visible in the trace.' },
          finish_reason: 'stop',
        }],
        usage: { prompt_tokens: 31, completion_tokens: 13, total_tokens: 44 },
      }))
    })
  })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  const address = server.address()
  try {
    await run(`http://127.0.0.1:${address.port}`)
  } finally {
    await new Promise((resolve, reject) => server.close((error) => error ? reject(error) : resolve()))
  }
}
