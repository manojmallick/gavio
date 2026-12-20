import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { AuditRecord } from '../../src/interceptors/audit/index.js'
import { buildResidencyEvidenceReport as buildFromPackageRoot } from '../../src/index.js'
import {
  buildResidencyEvidenceReport,
  buildProductionTrustBundle,
  trustBundleHash,
  verifyProductionTrustBundle,
} from '../../src/trust.js'

const vector = JSON.parse(
  readFileSync(
    fileURLToPath(
      new URL('../../../../test-vectors/trust/production-trust-bundle.json', import.meta.url),
    ),
    'utf8',
  ),
) as Record<string, unknown>
const residencyVector = JSON.parse(
  readFileSync(
    fileURLToPath(
      new URL('../../../../test-vectors/trust/residency-period-report.json', import.meta.url),
    ),
    'utf8',
  ),
) as Record<string, unknown>

function records(): AuditRecord[] {
  const first = new AuditRecord({
    traceId: 'trace-a',
    provider: 'mock',
    model: 'mock',
    timestampUtc: '2026-07-12T12:00:00Z',
    promptHash: AuditRecord.hashText('prompt-a'),
    responseHash: AuditRecord.hashText('response-a'),
  })
  const second = new AuditRecord({
    traceId: 'trace-b',
    provider: 'mock',
    model: 'mock',
    timestampUtc: '2026-07-12T12:00:01Z',
    previousHash: first.contentHash(),
    promptHash: AuditRecord.hashText('prompt-b'),
    responseHash: AuditRecord.hashText('response-b'),
  })
  return [first, second]
}

function residencyRecords(): AuditRecord[] {
  const events = [
    [
      {
        requestedResidency: 'eu',
        endpointRegions: [{ id: 'eu-west-1', jurisdiction: 'eu' }],
        outcome: 'allow',
      },
      {
        requestedResidency: 'eu',
        endpointRegions: [{ id: 'us-east-1', jurisdiction: 'us' }],
        outcome: 'would_block',
      },
    ],
    [
      {
        requestedResidency: 'eu',
        endpointRegions: [{ id: 'eu-west-1', jurisdiction: 'eu' }],
        outcome: 'allow',
      },
      {
        requestedResidency: 'eu',
        endpointRegions: [{ id: 'us-east-1', jurisdiction: 'us' }],
        outcome: 'would_block',
      },
    ],
    [
      {
        requestedResidency: 'eu',
        endpointRegions: [
          { id: 'eu-west-1', jurisdiction: 'eu' },
          { id: 'us-east-1', jurisdiction: 'us' },
        ],
        outcome: 'deny',
      },
    ],
    [],
  ]
  const timestamps = [
    '2026-07-11T23:59:59Z',
    '2026-07-12T00:00:00Z',
    '2026-07-12T12:00:00Z',
    '2026-07-13T00:00:00Z',
  ]
  const result: AuditRecord[] = []
  for (let index = 0; index < timestamps.length; index += 1) {
    const previousHash = result.at(-1)?.contentHash() ?? ''
    result.push(
      new AuditRecord({
        traceId: `residency-${index}`,
        provider: 'mock',
        model: 'mock',
        timestampUtc: timestamps[index] as string,
        previousHash,
        promptHash: AuditRecord.hashText(`prompt-${index}`),
        responseHash: AuditRecord.hashText(`response-${index}`),
        dataResidency: events[index],
      }),
    )
  }
  return result
}

describe('production trust bundles', () => {
  it('exports the residency report builder from the package root', () => {
    expect(buildFromPackageRoot).toBe(buildResidencyEvidenceReport)
  })

  it('builds and verifies a metadata-only trust bundle', () => {
    const bundle = buildProductionTrustBundle({
      bundleId: 'trust-prod-support-2026-07-12',
      generatedAt: '2026-07-12T12:00:00Z',
      sdk: { name: 'gavio-js', version: '1.9.0' },
      release: { version: '1.9.0', tag: 'v1.9.0', commit: 'b1ff1be' },
      runtime: {
        environment: 'production',
        policySource: 'project:prod-support',
        controlPlaneEnabled: true,
        eventExportMode: 'metadata_only',
      },
      auditRecords: records(),
      runtimeEvents: [
        { type: 'trace.start', data: { provider: 'mock' } },
        { type: 'provider.call.end', data: { status: 'ok' } },
      ],
      controls: [
        {
          type: 'policy_pack',
          id: 'support',
          status: 'pass',
          source: 'test-vectors/policy-packs/catalog.json',
        },
      ],
      documents: [{ name: 'Threat model', path: 'docs/trust-package.md#threat-model' }],
    })

    const result = verifyProductionTrustBundle(bundle)

    expect(result.valid).toBe(true)
    expect(result.errors).toEqual([])
    expect(bundle.bundleHash).toBe(result.computedHash)
    expect(bundle.evidence.auditChain.recordCount).toBe(2)
    expect(bundle.evidence.runtimeEvents.contentFree).toBe(true)
  })

  it('verifies the shared production trust vector', () => {
    const result = verifyProductionTrustBundle(vector)

    expect(result.valid).toBe(true)
    expect(result.computedHash).toBe(vector.bundleHash)
  })

  it('verifies the shared residency period vector', () => {
    const result = verifyProductionTrustBundle(residencyVector)

    expect(result.valid).toBe(true)
    expect(result.computedHash).toBe(residencyVector['bundleHash'])
  })

  it('rejects tampered or content-bearing bundles', () => {
    const bundle = buildProductionTrustBundle({
      bundleId: 'trust-prod-support-2026-07-12',
      generatedAt: '2026-07-12T12:00:00Z',
      sdk: { name: 'gavio-js', version: '1.9.0' },
      release: { version: '1.9.0' },
      runtime: {
        environment: 'production',
        policySource: 'project:prod-support',
        eventExportMode: 'metadata_only',
      },
      auditRecords: records(),
    }) as Record<string, unknown>
    ;(bundle.release as Record<string, unknown>).version = '1.7.1'
    const runtimeEvents = (
      (bundle.evidence as Record<string, unknown>).runtimeEvents as Record<string, unknown>
    )
    runtimeEvents.contentFree = false
    runtimeEvents.content = 'raw prompt text'

    const result = verifyProductionTrustBundle(bundle)

    expect(result.valid).toBe(false)
    expect(result.errors).toContain('bundleHash does not match bundle content')
    expect(result.errors).toContain('bundle contains content-bearing keys')
    expect(result.errors).toContain('evidence.runtimeEvents.contentFree must be true')
  })

  it('builds a deterministic residency period report from the complete chain', () => {
    const options = {
      bundleId: 'residency-2026-07-12',
      periodStart: '2026-07-12T00:00:00Z',
      periodEnd: '2026-07-13T00:00:00Z',
      generatedAt: '2026-07-13T01:00:00Z',
      release: { version: '3.3.0' },
      runtime: {
        environment: 'production',
        policySource: 'project:prod',
        eventExportMode: 'metadata_only',
      },
      auditRecords: residencyRecords(),
    }
    const bundle = buildResidencyEvidenceReport(options)

    expect(bundle.evidence.residencyPeriod).toEqual({
      periodStart: '2026-07-12T00:00:00Z',
      periodEnd: '2026-07-13T00:00:00Z',
      callsWithResidency: 2,
      decisionCount: 3,
      outcomeCounts: { allow: 1, deny: 1, would_block: 1 },
      regions: [
        {
          id: 'eu-west-1',
          jurisdiction: 'eu',
          decisionCount: 2,
          outcomeCounts: { allow: 1, deny: 1, would_block: 0 },
        },
        {
          id: 'us-east-1',
          jurisdiction: 'us',
          decisionCount: 2,
          outcomeCounts: { allow: 0, deny: 1, would_block: 1 },
        },
      ],
    })
    expect(bundle.evidence.auditChain.recordCount).toBe(4)
    expect(bundle.evidence.residencyPeriod).toEqual(
      (residencyVector['evidence'] as Record<string, unknown>)['residencyPeriod'],
    )
    expect(verifyProductionTrustBundle(bundle).valid).toBe(true)
    expect(buildResidencyEvidenceReport(options)).toEqual(bundle)
  })

  it('rejects invalid periods and incomplete source chains', () => {
    const auditRecords = residencyRecords()
    const baseOptions = {
      bundleId: 'residency-2026-07-12',
      periodStart: '2026-07-12T00:00:00Z',
      periodEnd: '2026-07-13T00:00:00Z',
      generatedAt: '2026-07-13T01:00:00Z',
      release: { version: '3.3.0' },
      runtime: {
        environment: 'production',
        policySource: 'project:prod',
        eventExportMode: 'metadata_only',
      },
      auditRecords,
    }
    expect(() =>
      buildResidencyEvidenceReport({ ...baseOptions, periodEnd: '2026-07-12T00:00:00Z' }),
    ).toThrow('periodStart must be before periodEnd')
    expect(() =>
      buildResidencyEvidenceReport({ ...baseOptions, periodStart: '2026-07-12T00:00:00+00:00' }),
    ).toThrow('ISO 8601 UTC timestamp ending in Z')

    const broken = [...auditRecords]
    broken[2]!.previousHash = 'bad-chain'
    expect(() => buildResidencyEvidenceReport({ ...baseOptions, auditRecords: broken })).toThrow(
      'complete, verified audit chain',
    )
  })

  it('rejects tampered and malformed residency summaries', () => {
    const bundle = buildResidencyEvidenceReport({
      bundleId: 'residency-2026-07-12',
      periodStart: '2026-07-12T00:00:00Z',
      periodEnd: '2026-07-13T00:00:00Z',
      generatedAt: '2026-07-13T01:00:00Z',
      release: { version: '3.3.0' },
      runtime: {
        environment: 'production',
        policySource: 'project:prod',
        eventExportMode: 'metadata_only',
      },
      auditRecords: residencyRecords(),
    }) as Record<string, unknown>
    const tampered = structuredClone(bundle)
    const tamperedEvidence = tampered['evidence'] as Record<string, unknown>
    ;(tamperedEvidence['residencyPeriod'] as Record<string, unknown>)['decisionCount'] = 99
    expect(verifyProductionTrustBundle(tampered).valid).toBe(false)

    const malformed = structuredClone(bundle)
    const malformedEvidence = malformed['evidence'] as Record<string, unknown>
    const period = malformedEvidence['residencyPeriod'] as Record<string, unknown>
    ;(period['outcomeCounts'] as Record<string, number>)['allow'] = 9
    malformed['bundleHash'] = trustBundleHash(malformed)
    const result = verifyProductionTrustBundle(malformed)
    expect(result.valid).toBe(false)
    expect(result.errors).toContain('evidence.residencyPeriod.outcomeCounts must sum to decisionCount')
  })
})
