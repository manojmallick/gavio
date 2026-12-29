import { HumanMessage } from '@langchain/core/messages'
import { Gateway } from 'gavio'
import { auditInterceptor } from 'gavio/interceptors/audit'
import { mockProvider } from 'gavio/providers'
import { GavioChatModel } from 'gavio/frameworks/langchain'

const gateway = new Gateway({
  adapter: mockProvider({ response: 'Gavio governed this LangChain call.' }),
})
gateway.use(auditInterceptor())

const model = new GavioChatModel({
  gateway,
  modelName: 'langchain-offline',
  agentId: 'langchain-demo',
  sessionId: 'offline-session',
  metadata: { tenant: 'example', feature: 'framework-integration' },
})
const response = await model.invoke([new HumanMessage('Show the governed model path.')])
console.log(response.content)
console.log({ usage: response.usage_metadata, gavio: response.response_metadata['gavio'] })
