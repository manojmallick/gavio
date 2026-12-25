import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { PricingProvider, type RateCard, type UsageBreakdown } from '../../src/pricing.js'
import { TokenUsage } from '../../src/types.js'
import { fromProviderResponse } from '../../src/providers/anthropic.js'

const vectors = JSON.parse(readFileSync(
  new URL('../../../../test-vectors/cost-governance/pricing-assessments.json', import.meta.url),
  'utf8',
)) as { cases: Array<{
  id: string
  model: string
  rateCards?: RateCard[]
  usage: UsageBreakdown
  expected: {
    status: string
    amount?: string | null
    amountUsd: string | null
    matchedModel: string | null
    rateCardDigest?: string
    resolutionSource?: string
    requestedModel?: string
    provider?: string | null
    rateComponents?: unknown
  }
}> }

describe('shared pricing assessment vectors', () => {
  for (const vector of vectors.cases) {
    it(vector.id, () => {
      const provider = new PricingProvider(undefined, vector.rateCards ?? [])
      const result = provider.assess(vector.model, vector.usage)
      expect(result.status).toBe(vector.expected.status)
      expect(result.amount).toBe(vector.expected.amount ?? vector.expected.amountUsd)
      expect(result.amountUsd).toBe(vector.expected.amountUsd)
      expect(result.matchedModel).toBe(vector.expected.matchedModel)
      if (vector.expected.rateCardDigest !== undefined) expect(result.rateCardDigest).toBe(vector.expected.rateCardDigest)
      if (vector.expected.resolutionSource !== undefined) expect(result.resolutionSource).toBe(vector.expected.resolutionSource)
      if (vector.expected.requestedModel !== undefined) expect(result.requestedModel).toBe(vector.expected.requestedModel)
      if (vector.expected.provider !== undefined) expect(result.provider).toBe(vector.expected.provider)
      if (vector.expected.rateComponents !== undefined) expect(result.rateComponents).toEqual(vector.expected.rateComponents)
    })
  }
})

describe('legacy pricing migration', () => {
  it('keeps the old dated-family estimate while structured assessment requires an explicit alias', () => {
    const pricing = new PricingProvider()
    expect(pricing.rates('gpt-4o-2024-08-06')).toEqual([0.0025, 0.01])
    expect(pricing.assess('gpt-4o-2024-08-06', new TokenUsage(1000, 0)).status).toBe('unknown')
    expect(pricing.assess('gpt-4o-experimental', new TokenUsage(1000, 0)).amountUsd).toBeNull()
  })

  it('preserves Anthropic cache read and write counts as separate usage classes', () => {
    const completion = fromProviderResponse({
      content: [{ type: 'text', text: 'ok' }],
      model: 'dev-cache-model',
      usage: {
        input_tokens: 10,
        output_tokens: 5,
        cache_creation_input_tokens: 1000,
        cache_read_input_tokens: 2000,
      },
    })
    expect(completion.usageBreakdown).toEqual({
      inputTokens: 10,
      outputTokens: 5,
      cacheReadTokens: 2000,
      cacheWriteTokens: 1000,
      inputBasis: 'exclusive',
    })
  })

  it('uses operation-scoped rates and exact decimal strings', () => {
    const pricing = new PricingProvider(undefined, [{
      cardId: 'embedding-dev', model: 'dev-model', inputPerUnit: '0.1', outputPerUnit: '0',
      unitTokens: 10, operations: ['embedding'], source: 'synthetic', verification: 'synthetic',
    }])
    expect(pricing.assess('dev-model', new TokenUsage(1, 0), { operation: 'chat' }).status).toBe('unknown')
    expect(pricing.assess('dev-model', new TokenUsage(1, 0), { operation: 'embedding' }).amountUsd)
      .toBe('0.010000000000')
  })

  it('applies a mock override to the mock provider reported model alias', () => {
    const pricing = new PricingProvider({ mock: [1000, 1000] })
    const result = pricing.assess('mock-1', new TokenUsage(1, 1))
    expect(result.amountUsd).toBe('2.000000000000')
    expect(result.matchedModel).toBe('mock')
    expect(result.resolutionSource).toBe('caller-override')
  })

  it('retains the requested deployment and the actual model valuation evidence', () => {
    const pricing = new PricingProvider(undefined, [{
      cardId: 'scoped-card', model: 'actual-model-v2', inputPerUnit: '0.0025', outputPerUnit: '0.010',
      unitTokens: 1000, currency: 'USD', provider: 'azure_openai',
      effectiveFrom: '2026-07-01', effectiveTo: '2027-01-01',
      operations: ['chat'], source: 'synthetic', verification: 'synthetic',
    }])
    const result = pricing.assess('actual-model-v2', new TokenUsage(1000, 100), {
      provider: 'azure_openai', operation: 'chat', at: '2026-08-01T00:00:00Z', requestedModel: 'deployment-prod',
    })
    expect(result.amount).toBe('0.003500000000')
    expect(result.requestedModel).toBe('deployment-prod')
    expect(result.provider).toBe('azure_openai')
    expect(result.resolutionSource).toBe('rate-card')
    expect(result.valuationTime).toBe('2026-08-01T00:00:00Z')
    expect(result.effectiveFrom).toBe('2026-07-01')
    expect(result.effectiveTo).toBe('2027-01-01')
    expect(result.rateCardDigest).toMatch(/^sha256:[a-f0-9]{64}$/)
    expect(result.rateComponents).toEqual([
      { component: 'uncached-input', tokens: 1000, ratePerUnit: '0.0025', unitTokens: 1000 },
      { component: 'cache-read', tokens: 0, ratePerUnit: null, unitTokens: 1000 },
      { component: 'cache-write', tokens: 0, ratePerUnit: null, unitTokens: 1000 },
      { component: 'output', tokens: 100, ratePerUnit: '0.01', unitTokens: 1000 },
    ])
  })

  it('normalizes scientific-notation rate inputs without using binary floating-point arithmetic', () => {
    const pricing = new PricingProvider(undefined, [{
      cardId: 'tiny', model: 'tiny-model', inputPerUnit: '1e-7', outputPerUnit: '0',
    }])
    expect(pricing.assess('tiny-model', new TokenUsage(1000, 0)).amount).toBe('0.000000100000')
  })
})
