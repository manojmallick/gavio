import { Gateway } from 'gavio'
import { auditInterceptor, verifyChain } from 'gavio/interceptors/audit'
import { hashingEmbedder, semanticCache } from 'gavio/interceptors/cache'
import { rateLimiter } from 'gavio/interceptors/governance'
import { guardrails, regexDenylist } from 'gavio/interceptors/guardrails'
import { piiGuard } from 'gavio/interceptors/pii'

const records = []
const sink = { write: async (record) => { records.push(record) } }
const gateway = new Gateway({ devMode: true })
  .use(auditInterceptor({ sink, hashChain: true }))
  .use(piiGuard())
  .use(rateLimiter({ maxRequestsPerMinute: 60 }))
  .use(guardrails({ validators: [regexDenylist([/forbidden/i])], onFailure: 'warn' }))
  .use(semanticCache({ embedder: hashingEmbedder() }))

const messages = [{ role: 'user', content: 'Summarise the account for jan@example.com' }]
const first = await gateway.complete({ messages, agentId: 'demo' })
const second = await gateway.complete({ messages, agentId: 'demo' })
const chainValid = verifyChain(records)
if (!second.cacheHit || !chainValid) throw new Error('cache or audit-chain check failed')

console.log(`first : cache_hit=${first.cacheHit}`)
console.log(`second: cache_hit=${second.cacheHit} (${second.cacheType ?? 'none'})`)
console.log(`pii   : ${first.audit?.piiEntityTypes.join(', ') ?? 'none'}; guardrail=${first.audit?.guardrailOutcome}`)
console.log(`audit records=${records.length} chain_valid=${chainValid}`)
