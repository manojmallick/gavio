import { buildResidencyEvidenceReport, verifyProductionTrustBundle } from 'gavio'
import { AuditRecord } from 'gavio/interceptors/audit'

function record(traceId, timestampUtc, previousHash, dataResidency) {
  return new AuditRecord({
    traceId,
    provider: 'mock',
    model: 'mock',
    timestampUtc,
    previousHash,
    promptHash: AuditRecord.hashText(`prompt-${traceId}`),
    responseHash: AuditRecord.hashText(`response-${traceId}`),
    dataResidency,
  })
}

const before = record('before-period', '2026-07-11T23:59:59Z', '', [
  { requestedResidency: 'eu', endpointRegions: [{ id: 'eu-west-1', jurisdiction: 'eu' }], outcome: 'allow' },
])
const atStart = record('at-period-start', '2026-07-12T00:00:00Z', before.contentHash(), [
  { requestedResidency: 'eu', endpointRegions: [{ id: 'eu-west-1', jurisdiction: 'eu' }], outcome: 'allow' },
  { requestedResidency: 'eu', endpointRegions: [{ id: 'us-east-1', jurisdiction: 'us' }], outcome: 'would_block' },
])
const during = record('during-period', '2026-07-12T12:00:00Z', atStart.contentHash(), [
  {
    requestedResidency: 'eu',
    endpointRegions: [
      { id: 'eu-west-1', jurisdiction: 'eu' },
      { id: 'us-east-1', jurisdiction: 'us' },
    ],
    outcome: 'deny',
  },
])
const atEnd = record('at-period-end', '2026-07-13T00:00:00Z', during.contentHash(), [
  { requestedResidency: 'eu', endpointRegions: [{ id: 'eu-west-1', jurisdiction: 'eu' }], outcome: 'allow' },
])

const report = buildResidencyEvidenceReport({
  bundleId: 'residency-prod-2026-07-12',
  periodStart: '2026-07-12T00:00:00Z',
  periodEnd: '2026-07-13T00:00:00Z',
  generatedAt: '2026-07-13T01:00:00Z',
  release: { version: '3.3.0', tag: 'v3.3.0' },
  runtime: {
    environment: 'production',
    policySource: 'project:prod',
    eventExportMode: 'metadata_only',
  },
  auditRecords: [before, atStart, during, atEnd],
})
const verification = verifyProductionTrustBundle(report)
if (!verification.valid) throw new Error(`residency evidence did not verify: ${verification.errors.join(', ')}`)

console.log('valid:', verification.valid)
console.log('bundleHash:', report.bundleHash)
console.log('source records:', report.evidence.auditChain.recordCount)
console.log('period decisions:', report.evidence.residencyPeriod?.decisionCount)
console.log('outcomes:', report.evidence.residencyPeriod?.outcomeCounts)
console.log('regions:', report.evidence.residencyPeriod?.regions)
