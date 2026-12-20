// Request-level residency enforcement and metadata-only audit evidence.

import {
  Gateway,
  ResidencyPolicyBlockedError,
  withEndpointRegions,
} from 'gavio'
import { AuditInterceptor } from 'gavio/interceptors/audit'
import { mockProvider } from 'gavio/providers'

class MemorySink {
  records = []
  async write(record) {
    this.records.push(record)
  }
}

const sink = new MemorySink()
const messages = [{ role: 'user', content: 'process this request' }]
const euAdapter = withEndpointRegions(mockProvider({ response: 'processed in EU' }), [
  { id: 'eu-west-1', jurisdiction: 'eu' },
])
const usAdapter = withEndpointRegions(mockProvider({ response: 'must not be returned' }), [
  { id: 'us-east-1', jurisdiction: 'us' },
])

const euGateway = new Gateway({ adapter: euAdapter }).use(new AuditInterceptor({ sink }))
const euResponse = await euGateway.complete({ messages, residency: 'eu' })
console.log(`EU request: ${euResponse.content}`)
console.log(`EU audit decision: ${JSON.stringify(sink.records.at(-1).dataResidency[0])}`)

const usGateway = new Gateway({ adapter: usAdapter }).use(new AuditInterceptor({ sink }))
try {
  await usGateway.complete({ messages, residency: 'eu' })
} catch (error) {
  if (!(error instanceof ResidencyPolicyBlockedError)) throw error
  const record = sink.records.at(-1)
  console.log(`US request blocked before provider call: ${error.reason}`)
  console.log(`Blocked audit status: ${record.status}`)
  console.log(`Blocked audit decision: ${JSON.stringify(record.dataResidency[0])}`)
}
