// Offline persisted cost attribution and provider-fallback walkthrough.

import { readFile } from 'node:fs/promises'
import { buildCostAttributionReport } from 'gavio/inspector'

const root = new URL('../../../', import.meta.url)
const fixtureUrl = new URL('test-vectors/cost-governance/cost-attribution.json', root)
const fixture = JSON.parse(await readFile(fixtureUrl, 'utf8'))
const report = buildCostAttributionReport(fixture.events, fixture.groupBy)
const expected = fixture.expected

for (const [key, value] of Object.entries(expected)) {
  if (key === 'groups' || key === 'attempts') continue
  if (JSON.stringify(report[key]) !== JSON.stringify(value)) {
    throw new Error(`${key}: expected ${JSON.stringify(value)}, got ${JSON.stringify(report[key])}`)
  }
}
const actualGroups = report.groups.map((group) => ({
  value: group.value,
  requests: group.requests,
  providerAttempts: group.providerAttempts,
  retries: group.retries,
  knownModeledSubtotalByCurrency: group.knownModeledSubtotalByCurrency,
}))
if (JSON.stringify(actualGroups) !== JSON.stringify(expected.groups)) {
  throw new Error(`unexpected provider groups: ${JSON.stringify(actualGroups)}`)
}
if (JSON.stringify(report.attempts) !== JSON.stringify(expected.attempts)) {
  throw new Error('attempt-level report did not match the shared vector')
}

const byProvider = new Map(report.groups.map((group) => [group.value, group]))
const primary = byProvider.get('primary').knownModeledSubtotalByCurrency.USD
const backup = byProvider.get('backup').knownModeledSubtotalByCurrency.USD
console.log('Synthetic persisted runtime events; no LLM provider was called.')
console.log(`Primary attempt: ${primary} USD. Backup retry: ${backup} USD.`)
console.log(`Known modeled subtotal: ${report.knownModeledSubtotalUsd} USD; ${report.coverage.toUpperCase()} coverage.`)
console.log('These modeled values cover this event window, not a provider invoice.')
