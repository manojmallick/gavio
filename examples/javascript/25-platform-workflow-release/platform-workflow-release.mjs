import { writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { buildPlatformRuntimeProfile, buildProductionTrustBundle } from 'gavio'
import { AuditRecord } from 'gavio/interceptors/audit'
import { runPlatformWorkflowReleaseFile } from 'gavio/workflow'

const here = new URL('.', import.meta.url)
const writeJson = (name, value) => writeFileSync(new URL(name, here), `${JSON.stringify(value, null, 2)}\n`)

const first = new AuditRecord({
  traceId: 'trace-release',
  provider: 'mock',
  model: 'mock',
  timestampUtc: '2026-07-12T12:00:00Z',
  promptHash: AuditRecord.hashText('support question'),
  responseHash: AuditRecord.hashText('support answer'),
})
const trust = buildProductionTrustBundle({
  bundleId: 'trust-platform-workflow',
  generatedAt: '2026-07-12T12:00:00Z',
  release: { version: '3.2.2', tag: 'v3.2.2', commit: 'local-example' },
  runtime: { environment: 'production', policySource: 'project:prod-support', controlPlaneEnabled: true, eventExportMode: 'metadata_only' },
  auditRecords: [first],
  runtimeEvents: [
    { type: 'provider.call.end', data: { status: 'ok' } },
    { type: 'trace.end', data: { status: 'ok', costUsd: 0.0 } },
  ],
  controls: [{ type: 'release_gate', id: 'release-gate', status: 'pass' }],
})
writeJson('trust.json', trust)

const profile = buildPlatformRuntimeProfile({
  profileId: 'platform-prod-support',
  generatedAt: '2026-07-12T12:00:00Z',
  sdk: { name: 'gavio', version: '3.2.2' },
  runtime: { environment: 'production', eventExportMode: 'metadata_only', controlPlaneEnabled: true, policySource: 'project:prod-support' },
  surfaces: ['runtime_events', 'audit_hashes', 'policy_packs', 'cost_governance', 'tool_runtime', 'trust_evidence'],
  controls: [{ id: 'support-policy', type: 'policy_pack', status: 'pass' }],
  evidence: {
    auditChain: { recordCount: 1, verified: true },
    runtimeEvents: { eventCount: 2, contentFree: true },
  },
})
writeJson('profile.json', profile)

const result = await runPlatformWorkflowReleaseFile(fileURLToPath(new URL('workflow.json', here)))
writeJson('workflow-release.json', result.artifact)
if (!result.passed) throw new Error(`workflow failed: ${result.reasons.join(', ')}`)
console.log(`passed=${result.passed} workflowHash=${result.artifact.workflowHash}`)
