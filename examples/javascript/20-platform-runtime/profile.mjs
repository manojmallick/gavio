import { buildPlatformRuntimeProfile, verifyPlatformRuntimeProfile } from 'gavio/platform-runtime'

const profile = buildPlatformRuntimeProfile({
  profileId: 'platform-prod-support',
  generatedAt: '2026-07-12T12:00:00Z',
  sdk: { name: 'gavio', version: '3.2.1' },
  runtime: {
    environment: 'production',
    provider: 'openai',
    model: 'gpt-4o',
    eventExportMode: 'metadata_only',
    controlPlaneEnabled: true,
    policySource: 'project:prod-support',
  },
  surfaces: [
    'runtime_events', 'audit_hashes', 'policy_packs', 'cost_governance',
    'tool_runtime', 'trust_evidence', 'integration_catalog',
  ],
  exporters: ['jsonl', 'otel'],
  integrations: ['litellm', 'openlit', 'promptfoo'],
  controls: [
    { id: 'support-policy', type: 'policy_pack', status: 'pass', source: 'policy-packs/support/manifest.json' },
    { id: 'monthly-budget', type: 'budget_policy', status: 'pass', source: 'budgets/prod-support.json' },
    { id: 'tool-approval', type: 'tool_runtime', status: 'pass', source: 'test-vectors/tool-runtime/permissions.json' },
  ],
  evidence: {
    auditChain: { recordCount: 42, verified: true },
    runtimeEvents: { eventCount: 168, contentFree: true },
    trustBundle: { present: true, verified: true },
  },
})
const verification = verifyPlatformRuntimeProfile(profile)
if (!verification.valid || !profile.readiness.ready) {
  throw new Error(`profile verification failed: ${verification.errors.join(', ')}`)
}
console.log(`ready=${profile.readiness.ready} score=${profile.readiness.score} hash=${verification.computedHash}`)
