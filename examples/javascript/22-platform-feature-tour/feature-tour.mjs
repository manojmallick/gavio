import {
  Gateway,
  buildProductionTrustBundle,
  verifyProductionTrustBundle,
} from 'gavio'
import { auditInterceptor, verifyChain } from 'gavio/interceptors/audit'
import { hashingEmbedder, semanticCache } from 'gavio/interceptors/cache'
import { metricsInterceptor } from 'gavio/interceptors/metrics'
import { corePolicyPack, fintechPolicyPack, piiGuard, policyPackScanners } from 'gavio/interceptors/pii'
import { buildCostGovernanceReport } from 'gavio/interceptors/governance'
import { analyzeToolRuntime } from 'gavio/interceptors/tool-runtime'
import { jsonlRuntimeExporter, otelSpanExporter } from 'gavio/exporters'
import { integrationAdapterPayload } from 'gavio/integrations'
import { buildPlatformRuntimeProfile, verifyPlatformRuntimeProfile } from 'gavio/platform-runtime'
import { EvalSuite, PromptRegistry, PromptTemplate } from 'gavio/prompts'

const auditRecords = []
const eventLines = []
const spans = []
const policyPacks = [corePolicyPack(), fintechPolicyPack()]
const metrics = metricsInterceptor()
const gateway = new Gateway({
  devMode: true,
  exporters: [
    jsonlRuntimeExporter({ write: (line) => eventLines.push(line) }),
    otelSpanExporter({ write: (span) => spans.push(span), serviceName: 'gavio-platform-feature-tour' }),
  ],
})
  .use(auditInterceptor({ sink: { write: async (record) => auditRecords.push(record) }, hashChain: true }))
  .use(piiGuard({ scanners: policyPackScanners(...policyPacks) }))
  .use(semanticCache({ embedder: hashingEmbedder() }))
  .use(metrics)

const messages = [{ role: 'user', content: 'Summarise the support account for jan@example.com and IBAN NL91 ABNA 0417 1643 00.' }]
const metadata = { tenant: 'acme', feature: 'support-chat', environment: 'dev', workflow: 'feature-tour' }
const first = await gateway.complete({ messages, metadata, agentId: 'support-agent' })
const second = await gateway.complete({ messages, metadata, agentId: 'quality-agent', parentTraceId: first.traceId })
if (!second.cacheHit || !verifyChain(auditRecords)) throw new Error('cache or audit-chain verification failed')

const costSummaries = auditRecords.map((record) => ({
  traceId: record.traceId,
  provider: record.provider,
  model: record.model,
  status: 'ok',
  latencyMs: record.latencyMs,
  costUsd: record.costUsd,
  cacheHit: record.cacheHit,
  tenant: 'acme',
  feature: 'support-chat',
}))
const costReport = buildCostGovernanceReport(costSummaries, {
  groupBy: 'tenant',
  policies: [{
    id: 'tenant-acme-daily',
    scopeType: 'tenant',
    scopeValue: 'acme',
    window: 'daily',
    limitUsd: 0.01,
    softLimitRatio: 0.8,
    hardLimitAction: 'block',
  }],
  usageElapsedRatio: 0.5,
})
if (costReport.budgets?.[0]?.policyId !== 'tenant-acme-daily') throw new Error('cost budget rollup missing')

const events = eventLines.map((line) => JSON.parse(line))
const eventData = JSON.stringify(events.map((event) => event.data))
const contentFree = !['messages', 'content', 'diff'].some((key) => eventData.includes(`"${key}"`))
if (!contentFree) throw new Error('runtime events unexpectedly contain request content')
const metricsLineCount = metrics.metrics.render().split('\n').filter(Boolean).length
if (spans.length === 0 || metricsLineCount === 0) throw new Error('OTel spans or Prometheus metrics were not emitted')

const registry = new PromptRegistry([
  new PromptTemplate({
    id: 'support.reply',
    version: '1.0.0',
    messages: [
      { role: 'system', content: 'Reply briefly and safely.' },
      { role: 'user', content: 'Help {{ customer }} with {{ topic }}.' },
    ],
    requiredVariables: ['customer', 'topic'],
  }),
])
const suite = new EvalSuite({
  id: 'platform-tour-smoke',
  cases: [{
    id: 'reply-has-topic',
    templateId: 'support.reply',
    variables: { customer: 'Avery', topic: 'refund' },
    assertions: [{ type: 'contains', value: 'refund' }],
  }],
})
const evalReport = await suite.run(registry, () => 'Avery, your refund request is being reviewed.')
if (evalReport.score !== 1) throw new Error('deterministic prompt eval failed')

const toolDecision = analyzeToolRuntime({
  now: '2026-12-07T12:00:30Z',
  permissions: ['crm.read'],
  calls: [{
    id: 'customer-lookup',
    name: 'crm.lookup',
    source: 'crm',
    created_at: '2026-12-07T12:00:20Z',
    confidence: 0.98,
    risk: 'high',
    permissions: ['crm.read'],
    requires_approval: true,
    result: { customer_tier: 'gold' },
    output_schema: { required: ['customer_tier'], properties: { customer_tier: 'string' } },
  }],
  approvals: [{
    toolId: 'customer-lookup',
    approved: true,
    approvedBy: 'support-lead',
    expiresAt: '2026-12-07T12:10:00Z',
  }],
})
if (toolDecision.violations.length) throw new Error('tool runtime rejected the approved CRM lookup')

const adapter = integrationAdapterPayload('promptfoo', {
  traceId: first.traceId,
  type: 'trace.end',
  data: { status: 'ok', provider: 'mock', model: first.model, content: 'private response text' },
}, { ...metadata, prompt: 'private prompt text' }, 'support.release')
if (JSON.stringify(adapter).includes('private response text')) throw new Error('integration payload exposed response content')

const trustBundle = buildProductionTrustBundle({
  bundleId: 'trust-platform-tour-2026-12-07',
  generatedAt: '2026-12-07T12:00:00Z',
  release: { version: '3.2.1', tag: 'v3.2.1', commit: 'local-example' },
  runtime: { environment: 'dev', policySource: 'example', controlPlaneEnabled: false, eventExportMode: 'metadata_only' },
  auditRecords,
  runtimeEvents: events,
  controls: [
    { type: 'eval_suite', id: evalReport.suiteId, status: 'pass', source: 'feature-tour.mjs' },
    { type: 'tool_runtime', id: 'customer-lookup', status: 'pass', source: 'feature-tour.mjs' },
  ],
  documents: [{ name: 'Platform Feature Tour', path: 'README.md' }],
})
const trustVerification = verifyProductionTrustBundle(trustBundle)
if (!trustVerification.valid) throw new Error('production trust bundle did not verify')

const profile = buildPlatformRuntimeProfile({
  profileId: 'platform-feature-tour',
  generatedAt: '2026-12-07T12:00:00Z',
  sdk: { name: 'gavio', version: '3.2.1' },
  runtime: { environment: 'dev', provider: 'mock', model: first.model, eventExportMode: 'metadata_only', controlPlaneEnabled: false, policySource: 'example' },
  surfaces: ['runtime_events', 'audit_hashes', 'policy_packs', 'cost_governance', 'tool_runtime', 'trust_evidence', 'prompt_evals', 'integration_catalog'],
  exporters: ['jsonl'],
  integrations: ['promptfoo'],
  controls: [
    { id: 'gavio.core-pii', type: 'policy_pack', status: 'pass' },
    { id: 'tenant-acme-daily', type: 'budget_policy', status: 'pass' },
    { id: evalReport.suiteId, type: 'eval_suite', status: 'pass' },
    { id: 'customer-lookup', type: 'tool_runtime', status: 'pass' },
  ],
  evidence: {
    auditChain: { recordCount: auditRecords.length, verified: verifyChain(auditRecords) },
    runtimeEvents: { eventCount: events.length, contentFree },
    trustBundle: { present: true, verified: trustVerification.valid },
  },
})
const profileVerification = verifyPlatformRuntimeProfile(profile)
if (!profileVerification.valid) {
  throw new Error(`runtime profile did not verify: ${profileVerification.errors.join(', ')}`)
}

console.log(JSON.stringify({
  featuresCovered: ['audit_privacy_policy_packs_cache', 'cost_governance', 'runtime_export_otel_metrics', 'prompt_evals', 'tool_runtime', 'ecosystem_integrations', 'production_trust', 'platform_runtime_profile'],
  requests: { firstModel: first.model, secondCacheHit: second.cacheHit, auditChainValid: verifyChain(auditRecords) },
  runtime: { eventCount: events.length, contentFree, otelSpans: spans.length, metricsLines: metricsLineCount, integrationKind: adapter.kind },
  evals: { suite: evalReport.suiteId, score: evalReport.score },
  governance: { budgetStatus: costReport.budgets[0].status, tenantRequests: costReport.groups.acme.requests },
  trust: { bundleValid: trustVerification.valid, profileValid: profileVerification.valid, platformReady: profile.readiness.ready, readinessGaps: profile.readiness.gaps },
}, null, 2))
