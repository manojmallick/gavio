import { webcrypto } from 'node:crypto'
import { HumanMessage } from '@langchain/core/messages'
import { END, MessagesAnnotation, START, StateGraph } from '@langchain/langgraph'
import { Gateway } from 'gavio'
import { auditInterceptor } from 'gavio/interceptors/audit'
import { mockProvider } from 'gavio/providers'
import { GavioChatModel } from 'gavio/frameworks/langchain'

if (!globalThis.crypto) {
  Object.defineProperty(globalThis, 'crypto', { value: webcrypto })
}

const gateway = new Gateway({
  adapter: mockProvider({ response: 'Gavio governed this LangGraph call.' }),
})
gateway.use(auditInterceptor())

const model = new GavioChatModel({
  gateway,
  modelName: 'langgraph-offline',
  agentId: 'langgraph-demo',
  sessionId: 'offline-session',
  metadata: { tenant: 'example', feature: 'framework-integration' },
})

const graph = new StateGraph(MessagesAnnotation)
  .addNode('gavio_model', async (state) => ({ messages: [await model.invoke(state.messages)] }))
  .addEdge(START, 'gavio_model')
  .addEdge('gavio_model', END)
  .compile()
const result = await graph.invoke({ messages: [new HumanMessage('Show the governed graph path.')] })
const answer = result.messages.at(-1)
console.log(answer.content)
console.log({ usage: answer.usage_metadata, gavio: answer.response_metadata['gavio'] })
