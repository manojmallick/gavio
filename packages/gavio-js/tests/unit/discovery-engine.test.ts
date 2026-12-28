import { readFileSync } from 'node:fs'
import { describe, it, expect } from 'vitest'
import { Gateway } from '../../src/gateway.js'
import { GavioRequest } from '../../src/request.js'
import { auditInterceptor, verifyChain } from '../../src/interceptors/audit/index.js'
import type { AuditRecord } from '../../src/interceptors/audit/index.js'
import { piiGuard, defaultScanners, PiiMode } from '../../src/interceptors/pii/index.js'
import {
  buildAdapter,
  discoveryEngineAdapter,
  discoveryEngineFromProviderResponse,
  discoveryEngineToProviderPayload,
  extractDiscoveryEngineGrounding,
  Provider,
} from '../../src/providers/index.js'
import type {
  DiscoveryEnginePayloadOptions,
  DiscoveryEngineGroundingMetadata,
} from '../../src/providers/index.js'

const vectors = JSON.parse(
  readFileSync(
    new URL('../../../../test-vectors/provider-adapters/discovery-engine.json', import.meta.url),
    'utf8',
  ),
) as {
  requestCases: Array<{
    id: string
    messages: Array<{ role: string; content: string }>
    options: DiscoveryEnginePayloadOptions
    expectedPayload: Record<string, unknown>
  }>
  responseCases: Array<{
    id: string
    promptText: string
    payload: Record<string, unknown>
    expectedContent: string
    expectedGrounding: DiscoveryEngineGroundingMetadata
  }>
}

describe('discoveryEngineAdapter (Vertex AI Search / Discovery Engine)', () => {
  it('is available through the normal Gateway provider selection', () => {
    const adapter = buildAdapter(Provider.DISCOVERY_ENGINE)
    const gateway = new Gateway({ provider: Provider.DISCOVERY_ENGINE })

    expect(adapter.providerName).toBe('discovery_engine')
    expect(gateway.providerName).toBe('discovery_engine')
    expect(gateway.model).toBe('discovery_engine')
  })

  for (const testCase of vectors.requestCases) {
    it('matches shared request vector: ' + testCase.id, () => {
      const request = new GavioRequest({
        messages: testCase.messages,
        model: 'discovery_engine',
        provider: Provider.DISCOVERY_ENGINE,
      })

      expect(discoveryEngineToProviderPayload(request, testCase.options)).toEqual(
        testCase.expectedPayload,
      )
    })
  }

  for (const testCase of vectors.responseCases) {
    it('matches shared response vector: ' + testCase.id, () => {
      const completion = discoveryEngineFromProviderResponse(testCase.payload, testCase.promptText)
      expect(completion.content).toBe(testCase.expectedContent)
      expect(completion.usageBasis).toBe('estimated-from-text')
      expect(extractDiscoveryEngineGrounding(testCase.payload)).toEqual(testCase.expectedGrounding)
    })
  }

  it('builds :answer payload with system preamble and query text', () => {
    const req = new GavioRequest({
      messages: [
        { role: 'system', content: 'Only cite verified EU regulations.' },
        { role: 'user', content: 'What does NIS2 Article 23 require?' },
      ],
      model: 'eu-compliance-search-engine',
      provider: 'discovery_engine',
    })
    const payload = discoveryEngineToProviderPayload(req, { mode: 'answer' })
    expect(payload).toEqual({
      query: { text: 'What does NIS2 Article 23 require?' },
      answerGenerationSpec: {
        includeCitations: true,
        ignoreAdversarialQuery: true,
        promptSpec: { preamble: 'Only cite verified EU regulations.' },
      },
    })
  })

  it('builds :search payload when mode is search', () => {
    const req = new GavioRequest({
      messages: [{ role: 'user', content: 'WBSO 2026 rate' }],
      model: 'eu-compliance-search-engine',
      provider: 'discovery_engine',
    })
    const payload = discoveryEngineToProviderPayload(req, { mode: 'search', pageSize: 3 })
    expect(payload).toEqual({
      query: 'WBSO 2026 rate',
      pageSize: 3,
      contentSearchSpec: {
        snippetSpec: { returnSnippet: true },
        summarySpec: {
          summaryResultCount: 3,
          includeCitations: true,
          ignoreAdversarialQuery: true,
        },
      },
    })
  })

  it('parses :answer response and extracts citation/reference grounding', () => {
    const raw = {
      answer: {
        state: 'SUCCEEDED',
        answerText: 'NIS2 Art. 23 requires 24h warning, 72h notification, 1-month final report [1].',
        citations: [{ startIndex: '0', endIndex: '78', sources: [{ referenceId: '0' }] }],
        references: [
          {
            chunkInfo: {
              documentMetadata: {
                document: 'projects/123/locations/global/dataStores/eu/documents/nis2-art-23',
                title: 'NIS2 Article 23',
                uri: 'https://eur-lex.europa.eu/nis2',
              },
            },
          },
        ],
      },
    }
    const completion = discoveryEngineFromProviderResponse(raw, 'What does NIS2 Art. 23 require?')
    expect(completion.content).toContain('24h warning')
    expect(completion.usage.totalTokens).toBeGreaterThan(0)

    const grounding = extractDiscoveryEngineGrounding(raw)
    expect(grounding.mode).toBe('answer')
    expect(grounding.state).toBe('SUCCEEDED')
    expect(grounding.citationCount).toBe(1)
    expect(grounding.referenceCount).toBe(1)
    expect(grounding.references[0]?.title).toBe('NIS2 Article 23')
  })

  it('constructs endpoint url, auth headers, and checks health', async () => {
    const adapter = discoveryEngineAdapter({
      projectId: 'my-project-1487700938015',
      engineId: 'eu-compliance-search-engine',
      accessToken: 'tok-123',
    })
    expect(adapter.url('answer')).toBe(
      'https://discoveryengine.googleapis.com/v1/projects/my-project-1487700938015/locations/global/collections/default_collection/engines/eu-compliance-search-engine/servingConfigs/default_search:answer',
    )
    expect(adapter.headers('tok-123')).toEqual({
      Authorization: 'Bearer tok-123',
      'X-Goog-User-Project': 'my-project-1487700938015',
    })
    expect(await adapter.healthCheck()).toBe(true)
    expect(await discoveryEngineAdapter({ projectId: 'p' }).healthCheck()).toBe(false)
  })

  it('redacts Dutch PII before Discovery Engine call and records grounded audit chain', async () => {
    const originalFetch = globalThis.fetch
    let capturedBody = ''
    let capturedHeaders: Record<string, string> = {}

    globalThis.fetch = (async (_url, init) => {
      capturedBody = String(init?.body ?? '')
      capturedHeaders = (init?.headers ?? {}) as Record<string, string>
      return new Response(
        JSON.stringify({
          answer: {
            state: 'SUCCEEDED',
            answerText: 'WBSO requires 10-day S&O hours administration [1].',
            citations: [{ startIndex: '0', endIndex: '48', sources: [{ referenceId: '0' }] }],
            references: [
              {
                chunkInfo: {
                  documentMetadata: {
                    document: 'wbso-eligibility-audit',
                    title: 'RVO WBSO Technical Bottlenecks & 10-Day Audit Trail',
                  },
                },
              },
            ],
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      )
    }) as typeof fetch

    const auditRecords: AuditRecord[] = []
    try {
      const adapter = discoveryEngineAdapter({
        projectId: 'my-project-1487700938015',
        engineId: 'eu-compliance-search-engine',
        tokenProvider: () => 'live-oauth-token',
      })
      const gw = new Gateway({ adapter, model: 'eu-compliance-search-engine' })
        .use(piiGuard({ scanners: defaultScanners(), mode: PiiMode.REDACT }))
        .use(
          auditInterceptor({
            sink: {
              write: async (record) => {
                auditRecords.push(record)
              },
            },
            hashChain: true,
          }),
        )

      const response = await gw.complete({
        messages: [
          {
            role: 'user',
            content:
              'Check WBSO 10-day logging rules for researcher BSN 111222333 and email sara@payflow.nl.',
          },
        ],
      })

      expect(capturedHeaders['Authorization']).toBe('Bearer live-oauth-token')
      expect(capturedHeaders['X-Goog-User-Project']).toBe('my-project-1487700938015')
      expect(capturedBody).not.toContain('111222333')
      expect(capturedBody).not.toContain('sara@payflow.nl')
      expect(capturedBody).toContain('[BSN_1]')
      expect(capturedBody).toContain('[EMAIL_1]')

      expect(response.content).toContain('WBSO requires 10-day')
      expect(response.provider).toBe('discovery_engine')
      expect(response.metadata['usageBasis']).toBe('estimated-from-text')
      expect((response.metadata['gavioCostAssessment'] as { status: string }).status).toBe('unknown')
      expect((response.metadata['grounding'] as { citationCount: number }).citationCount).toBe(1)
      expect(auditRecords).toHaveLength(1)
      expect(verifyChain(auditRecords)).toBe(true)
    } finally {
      globalThis.fetch = originalFetch
    }
  })
})
