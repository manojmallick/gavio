/** Exact, explainable cost assessment with a backward-compatible estimate API. */

import type { TokenUsage } from './types.js'
import { createHash } from 'node:crypto'

export type PricingStatus = 'priced' | 'free' | 'unknown' | 'ambiguous' | 'invalid'

export interface RateCard {
  cardId: string
  model: string
  inputPerUnit: string
  outputPerUnit: string
  unitTokens?: number
  currency?: string
  provider?: string | null
  cacheReadPerUnit?: string | null
  cacheWritePerUnit?: string | null
  effectiveFrom?: string | null
  effectiveTo?: string | null
  source?: string
  verification?: string
  explicitlyFree?: boolean
  aliases?: readonly string[]
  operations?: readonly string[]
}

export interface UsageBreakdown {
  inputTokens: number
  outputTokens: number
  cacheReadTokens?: number
  cacheWriteTokens?: number
  inputBasis?: 'exclusive' | 'inclusive'
}

export interface RateComponent {
  component: 'uncached-input' | 'cache-read' | 'cache-write' | 'output'
  tokens: number
  ratePerUnit: string | null
  unitTokens: number
}

export interface PricingAssessment {
  schemaVersion: '1.0'
  status: PricingStatus
  model: string
  currency: string
  amount: string | null
  amountUsd: string | null
  matchedModel: string | null
  rateCardId: string | null
  rateCardDigest: string | null
  source: string | null
  verification: string | null
  operation: string
  provider: string | null
  requestedModel: string
  valuationTime: string | null
  effectiveFrom: string | null
  effectiveTo: string | null
  resolutionSource: 'caller-override' | 'rate-card' | 'bundled-catalog' | null
  rateComponents: RateComponent[]
  usage?: {
    inputTokens: number
    uncachedInputTokens: number
    cacheReadTokens: number
    cacheWriteTokens: number
    outputTokens: number
  }
  reason?: string
}

interface ResolvedCard {
  card: Required<Omit<RateCard, 'provider' | 'cacheReadPerUnit' | 'cacheWritePerUnit' | 'effectiveFrom' | 'effectiveTo' | 'aliases'>> & {
    provider: string | null
    cacheReadPerUnit: string | null
    cacheWritePerUnit: string | null
    effectiveFrom: string | null
    effectiveTo: string | null
    aliases: readonly string[]
    operations: readonly string[]
  }
  matchedModel: string
  priority: number
  resolutionSource: 'caller-override' | 'rate-card' | 'bundled-catalog'
}

const DEFAULT_CARD_SOURCE: RateCard[] = [
  { cardId: 'legacy:gpt-4o', model: 'gpt-4o', inputPerUnit: '0.0025', outputPerUnit: '0.010' },
  { cardId: 'legacy:gpt-4o-mini', model: 'gpt-4o-mini', inputPerUnit: '0.00015', outputPerUnit: '0.0006' },
  { cardId: 'legacy:openai/gpt-4o', model: 'openai/gpt-4o', inputPerUnit: '0.0025', outputPerUnit: '0.010' },
  { cardId: 'legacy:openai/gpt-4o-mini', model: 'openai/gpt-4o-mini', inputPerUnit: '0.00015', outputPerUnit: '0.0006' },
  { cardId: 'legacy:o1', model: 'o1', inputPerUnit: '0.015', outputPerUnit: '0.060' },
  { cardId: 'legacy:o1-mini', model: 'o1-mini', inputPerUnit: '0.0011', outputPerUnit: '0.0044' },
  { cardId: 'legacy:claude-sonnet-4-6', model: 'claude-sonnet-4-6', inputPerUnit: '0.003', outputPerUnit: '0.015' },
  { cardId: 'legacy:claude-sonnet-4-20250514', model: 'claude-sonnet-4-20250514', inputPerUnit: '0.003', outputPerUnit: '0.015' },
  { cardId: 'legacy:claude-haiku-4-5', model: 'claude-haiku-4-5', inputPerUnit: '0.0008', outputPerUnit: '0.004' },
  { cardId: 'legacy:claude-opus-4-1', model: 'claude-opus-4-1', inputPerUnit: '0.015', outputPerUnit: '0.075' },
  { cardId: 'legacy:gemini-2.0-flash', model: 'gemini-2.0-flash', inputPerUnit: '0.0001', outputPerUnit: '0.0004' },
  { cardId: 'legacy:gemini-1.5-flash', model: 'gemini-1.5-flash', inputPerUnit: '0.000075', outputPerUnit: '0.0003' },
  { cardId: 'legacy:gemini-1.5-pro', model: 'gemini-1.5-pro', inputPerUnit: '0.00125', outputPerUnit: '0.005' },
  {
    cardId: 'explicit-free:mock', model: 'mock', inputPerUnit: '0', outputPerUnit: '0',
    explicitlyFree: true, source: 'explicit-mock-card', verification: 'explicit-free', aliases: ['mock-1'],
  },
]

const DEFAULT_CARDS: RateCard[] = DEFAULT_CARD_SOURCE.map((card) => ({
  ...card,
  unitTokens: 1000,
  currency: 'USD',
  provider: null,
  cacheReadPerUnit: null,
  cacheWritePerUnit: null,
  effectiveFrom: null,
  effectiveTo: null,
  operations: [],
  source: card.source ?? 'legacy-static-table',
  verification: card.verification ?? 'unverified',
  explicitlyFree: card.explicitlyFree ?? false,
  aliases: card.aliases ?? [],
}))

/**
 * Resolve configured prices without treating an unknown model as free.
 * `rates` and `estimate` remain for the existing numeric API and return zero
 * for unknown models with a warning. New policy and reporting paths should use
 * `assess`.
 */
export class PricingProvider {
  private readonly overrides = new Map<string, [string, string]>()
  private readonly rateCards: readonly RateCard[]
  private readonly warned = new Set<string>()

  constructor(prices?: Record<string, [number | string, number | string]>, rateCards: readonly RateCard[] = []) {
    this.rateCards = [...rateCards]
    for (const [model, rates] of Object.entries(prices ?? {})) {
      this.setPrice(model, rates[0], rates[1])
    }
  }

  setPrice(model: string, inputPer1k: number | string, outputPer1k: number | string): void {
    if (typeof model !== 'string' || model.trim() === '') throw new Error('model must be a non-empty string')
    this.overrides.set(model.trim(), [normalizeRate(inputPer1k), normalizeRate(outputPer1k)])
  }

  assess(
    model: string,
    usage: TokenUsage | UsageBreakdown,
    options: { provider?: string; operation?: string; at?: string; requestedModel?: string } = {},
  ): PricingAssessment {
    const operation = options.operation ?? 'chat'
    const requestedModel = options.requestedModel ?? model
    if (typeof model !== 'string' || model.trim() === '') return invalid(model, 'invalid-model', operation, options.provider, requestedModel)
    if (options.operation !== undefined && options.operation.trim() === '') return invalid(model, 'invalid-operation', operation, options.provider, requestedModel)
    const breakdown = normalizeUsage(usage)
    if (!breakdown) return invalid(model, 'invalid-usage', operation, options.provider, requestedModel)

    const resolved = this.resolve(model.trim(), options.provider, options.operation, options.at)
    if (resolved.status !== 'resolved' || !resolved.value) {
      return {
        schemaVersion: '1.0',
        status: resolved.status === 'ambiguous' ? 'ambiguous' : 'unknown',
        model: model.trim(),
        currency: 'USD',
        amount: null,
        amountUsd: null,
        matchedModel: resolved.matchedModel ?? null,
        rateCardId: null,
        rateCardDigest: null,
        source: null,
        verification: null,
        operation,
        provider: options.provider ?? null,
        requestedModel,
        valuationTime: options.at ?? null,
        effectiveFrom: null,
        effectiveTo: null,
        resolutionSource: null,
        rateComponents: [],
        usage: usageJson(breakdown),
        reason: resolved.status === 'ambiguous' ? 'ambiguous-rate-card' : 'no-matching-rate-card',
      }
    }

    const { card, matchedModel } = resolved.value
    const uncachedInput = breakdown.inputBasis === 'inclusive'
      ? breakdown.inputTokens - breakdown.cacheReadTokens - breakdown.cacheWriteTokens
      : breakdown.inputTokens
    if (uncachedInput < 0) return invalid(model, 'cache-counts-exceed-input', operation, options.provider, requestedModel)
    if ((card.effectiveFrom || card.effectiveTo) && options.at === undefined) {
      return assessmentUnknown(model, card, matchedModel, breakdown, 'valuation-time-required', uncachedInput, operation, options, requestedModel, resolved.value.resolutionSource)
    }
    if (card.unitTokens <= 0) return invalid(model, 'invalid-rate-unit', operation, options.provider, requestedModel)
    if (breakdown.cacheReadTokens > 0 && card.cacheReadPerUnit === null) {
      return assessmentUnknown(model, card, matchedModel, breakdown, 'cache-read-rate-missing', uncachedInput, operation, options, requestedModel, resolved.value.resolutionSource)
    }
    if (breakdown.cacheWriteTokens > 0 && card.cacheWritePerUnit === null) {
      return assessmentUnknown(model, card, matchedModel, breakdown, 'cache-write-rate-missing', uncachedInput, operation, options, requestedModel, resolved.value.resolutionSource)
    }

    const amountUsd = amountFromComponents([
      [uncachedInput, card.inputPerUnit],
      [breakdown.cacheReadTokens, card.cacheReadPerUnit ?? '0'],
      [breakdown.cacheWriteTokens, card.cacheWritePerUnit ?? '0'],
      [breakdown.outputTokens, card.outputPerUnit],
    ], card.unitTokens)
    if (amountUsd === null) return invalid(model, 'invalid-rate', operation, options.provider, requestedModel)
    if (card.explicitlyFree && amountUsd !== '0.000000000000') return invalid(model, 'free-card-has-nonzero-rate', operation, options.provider, requestedModel)
    return {
      schemaVersion: '1.0',
      status: card.explicitlyFree ? 'free' : 'priced',
      model: model.trim(),
      currency: card.currency,
      amount: amountUsd,
      amountUsd: card.currency === 'USD' ? amountUsd : null,
      matchedModel,
      rateCardId: card.cardId,
      rateCardDigest: rateCardDigest(card),
      source: card.source,
      verification: card.verification,
      operation,
      provider: options.provider ?? card.provider,
      requestedModel,
      valuationTime: options.at ?? null,
      effectiveFrom: card.effectiveFrom,
      effectiveTo: card.effectiveTo,
      resolutionSource: resolved.value.resolutionSource,
      rateComponents: rateComponents(card, breakdown, uncachedInput),
      usage: usageJson(breakdown, uncachedInput),
    }
  }

  rates(model: string): [number, number] {
    const result = this.resolve(model, undefined, undefined, undefined, true)
    if (result.status !== 'resolved' || !result.value) {
      if (!this.warned.has(model)) {
        console.warn(`[gavio:pricing] no matching rate for model '${model}'; legacy rates return zero`)
        this.warned.add(model)
      }
      return [0, 0]
    }
    const card = result.value.card
    const factor = 1000 / card.unitTokens
    return [Number(card.inputPerUnit) * factor, Number(card.outputPerUnit) * factor]
  }

  estimate(model: string, usage: TokenUsage): number {
    const [input, output] = this.rates(model)
    const result = (usage.promptTokens / 1000) * input + (usage.completionTokens / 1000) * output
    if (!Number.isFinite(result)) {
      if (!this.warned.has(model)) {
        console.warn(`[gavio:pricing] model '${model}' has invalid usage; legacy estimate returns zero`)
        this.warned.add(model)
      }
      return 0
    }
    return Math.round(result * 1e8) / 1e8
  }

  private resolve(
    model: string,
    provider?: string,
    operation?: string,
    at?: string,
    allowDatedVariants = false,
  ): { status: 'resolved' | 'unknown' | 'ambiguous'; matchedModel?: string; value?: ResolvedCard } {
    const candidates: ResolvedCard[] = []
    for (const [key, rates] of this.overrides) {
      if (model === key || (key === 'mock' && model === 'mock-1') || datedMatch(model, key)) {
        candidates.push({ card: normalizeCard({
          cardId: `override:${key}`, model: key, inputPerUnit: rates[0], outputPerUnit: rates[1],
          source: 'caller-override', verification: 'caller-supplied',
          explicitlyFree: rates[0] === '0' && rates[1] === '0',
        }), matchedModel: key, priority: 3, resolutionSource: 'caller-override' })
      }
    }
    for (const raw of this.rateCards) {
      const card = normalizeCard(raw)
      if (provider && card.provider && card.provider !== provider) continue
      if (operation && card.operations.length > 0 && !card.operations.includes(operation)) continue
      if (!isWithinEffectivePeriod(card, at)) continue
      if (model === card.model || card.aliases.includes(model)) {
        candidates.push({ card, matchedModel: card.model, priority: 2, resolutionSource: 'rate-card' })
      } else if (allowDatedVariants && datedMatch(model, card.model)) {
        candidates.push({ card, matchedModel: card.model, priority: 2, resolutionSource: 'rate-card' })
      }
    }
    for (const raw of DEFAULT_CARDS) {
      const card = normalizeCard(raw)
      if (model === card.model || card.aliases.includes(model)) {
        candidates.push({ card, matchedModel: card.model, priority: 1, resolutionSource: 'bundled-catalog' })
      } else if (allowDatedVariants && datedMatch(model, card.model)) {
        candidates.push({ card, matchedModel: card.model, priority: 1, resolutionSource: 'bundled-catalog' })
      }
    }
    if (candidates.length === 0) return { status: 'unknown' }
    candidates.sort((a, b) => b.priority - a.priority || b.card.model.length - a.card.model.length)
    const first = candidates[0]!
    const tied = candidates.filter((candidate) => candidate.priority === first.priority && candidate.card.model.length === first.card.model.length)
    if (new Set(tied.map((candidate) => `${candidate.card.cardId}|${candidate.card.currency}`)).size > 1) {
      return { status: 'ambiguous', matchedModel: first.card.model }
    }
    if ((first.card.effectiveFrom || first.card.effectiveTo) && at !== undefined && !isWithinEffectivePeriod(first.card, at)) {
      return { status: 'unknown', matchedModel: first.card.model }
    }
    return { status: 'resolved', matchedModel: first.card.model, value: first }
  }
}

/** Rough token estimate (~4 chars/token) for providers without a tokenizer. */
export function estimateTokens(text: string): number {
  if (!text) return 0
  return Math.max(1, Math.floor(text.length / 4))
}

function normalizeCard(card: RateCard): ResolvedCard['card'] {
  return {
    cardId: card.cardId,
    model: card.model,
    inputPerUnit: normalizeRate(card.inputPerUnit),
    outputPerUnit: normalizeRate(card.outputPerUnit),
    unitTokens: card.unitTokens ?? 1000,
    currency: card.currency ?? 'USD',
    provider: card.provider ?? null,
    cacheReadPerUnit: card.cacheReadPerUnit == null ? null : normalizeRate(card.cacheReadPerUnit),
    cacheWritePerUnit: card.cacheWritePerUnit == null ? null : normalizeRate(card.cacheWritePerUnit),
    effectiveFrom: card.effectiveFrom ?? null,
    effectiveTo: card.effectiveTo ?? null,
    source: card.source ?? 'caller-supplied',
    verification: card.verification ?? 'unverified',
    explicitlyFree: card.explicitlyFree ?? false,
    aliases: card.aliases ?? [],
    operations: card.operations ?? [],
  }
}

function normalizeUsage(usage: TokenUsage | UsageBreakdown): Required<UsageBreakdown> | null {
  const raw = usage as unknown as Record<string, unknown>
  const inputTokens = (raw['inputTokens'] ?? raw['promptTokens']) as number
  const outputTokens = (raw['outputTokens'] ?? raw['completionTokens']) as number
  const cacheReadTokens = (raw['cacheReadTokens'] ?? 0) as number
  const cacheWriteTokens = (raw['cacheWriteTokens'] ?? 0) as number
  const inputBasis = (raw['inputBasis'] ?? 'exclusive') as UsageBreakdown['inputBasis']
  const values = [inputTokens, outputTokens, cacheReadTokens, cacheWriteTokens]
  if (!values.every((value) => Number.isSafeInteger(value) && value >= 0)) return null
  if (inputBasis !== 'exclusive' && inputBasis !== 'inclusive') return null
  return { inputTokens, outputTokens, cacheReadTokens, cacheWriteTokens, inputBasis }
}

function normalizeRate(value: number | string): string {
  if (typeof value !== 'number' && typeof value !== 'string') throw new Error('rate must be finite and non-negative')
  if (typeof value === 'number' && (!Number.isFinite(value) || value < 0)) {
    throw new Error('rate must be finite and non-negative')
  }
  const text = String(value).trim()
  const match = /^\+?(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:[eE]([+-]?\d+))?$/.exec(text)
  if (!match) throw new Error('rate must be finite and non-negative')
  const whole = match[1] ?? ''
  const fraction = match[2] ?? match[3] ?? ''
  const exponent = Number(match[4] ?? '0')
  if (!Number.isSafeInteger(exponent) || Math.abs(exponent) > 10_000) {
    throw new Error('rate must be finite and non-negative')
  }
  let digits = whole + fraction
  if (/^0+$/.test(digits)) return '0'
  let decimalIndex = whole.length + exponent
  const leadingZeros = digits.match(/^0+/)?.[0].length ?? 0
  digits = digits.slice(leadingZeros)
  decimalIndex -= leadingZeros
  let integer: string
  let fractional: string
  if (decimalIndex <= 0) {
    integer = '0'
    fractional = '0'.repeat(-decimalIndex) + digits
  } else if (decimalIndex >= digits.length) {
    integer = digits + '0'.repeat(decimalIndex - digits.length)
    fractional = ''
  } else {
    integer = digits.slice(0, decimalIndex)
    fractional = digits.slice(decimalIndex)
  }
  integer = integer.replace(/^0+(?=\d)/, '') || '0'
  fractional = fractional.replace(/0+$/, '')
  return fractional ? `${integer}.${fractional}` : integer
}

function parseDecimal(value: string): { digits: bigint; scale: bigint } | null {
  const normalized = normalizeRate(value)
  const [whole, fraction = ''] = normalized.split('.')
  return { digits: BigInt(`${whole}${fraction}`), scale: 10n ** BigInt(fraction.length) }
}

function amountFromComponents(components: Array<[number, string]>, unitTokens: number): string | null {
  if (!Number.isSafeInteger(unitTokens) || unitTokens <= 0) return null
  const unit = BigInt(unitTokens)
  let numerator = 0n
  let denominator = 1n
  const parsed = components.map(([count, rate]) => {
    if (!Number.isSafeInteger(count) || count < 0) return null
    return [BigInt(count), parseDecimal(rate)] as const
  })
  if (parsed.some((entry) => entry === null || entry[1] === null)) return null
  const entries = parsed as Array<readonly [bigint, { digits: bigint; scale: bigint }]>
  const commonScale = entries.reduce((scale, entry) => lcm(scale, entry[1].scale), 1n)
  for (const [count, rate] of entries) {
    numerator += count * rate.digits * (commonScale / rate.scale)
  }
  denominator = unit * commonScale
  return roundTo12(numerator, denominator)
}

function roundTo12(numerator: bigint, denominator: bigint): string {
  const scale = 1_000_000_000_000n
  const scaled = numerator * scale
  let whole = scaled / denominator
  const remainder = scaled % denominator
  const twice = remainder * 2n
  if (twice > denominator || (twice === denominator && whole % 2n === 1n)) whole += 1n
  const digits = whole.toString().padStart(13, '0')
  return `${digits.slice(0, -12)}.${digits.slice(-12)}`
}

function gcd(a: bigint, b: bigint): bigint {
  let x = a
  let y = b
  while (y !== 0n) [x, y] = [y, x % y]
  return x
}

function lcm(a: bigint, b: bigint): bigint {
  return (a / gcd(a, b)) * b
}

function datedMatch(model: string, base: string): boolean {
  if (!model.startsWith(`${base}-`)) return false
  const suffix = model.slice(base.length + 1)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(suffix)) return false
  const time = Date.parse(`${suffix}T00:00:00Z`)
  return Number.isFinite(time) && new Date(time).toISOString().slice(0, 10) === suffix
}

function isWithinEffectivePeriod(card: ResolvedCard['card'], at?: string): boolean {
  if (!(card.effectiveFrom || card.effectiveTo)) return true
  if (!at) return true
  const value = Date.parse(`${at.slice(0, 10)}T00:00:00Z`)
  if (!Number.isFinite(value)) return false
  const from = card.effectiveFrom ? Date.parse(`${card.effectiveFrom}T00:00:00Z`) : -Infinity
  const to = card.effectiveTo ? Date.parse(`${card.effectiveTo}T00:00:00Z`) : Infinity
  return value >= from && value < to
}

function usageJson(usage: Required<UsageBreakdown>, uncachedInput = usage.inputTokens) {
  return {
    inputTokens: usage.inputTokens,
    uncachedInputTokens: uncachedInput,
    cacheReadTokens: usage.cacheReadTokens,
    cacheWriteTokens: usage.cacheWriteTokens,
    outputTokens: usage.outputTokens,
  }
}

function assessmentUnknown(
  model: string,
  card: ResolvedCard['card'],
  matchedModel: string,
  usage: Required<UsageBreakdown>,
  reason: string,
  uncachedInput?: number,
  operation = 'chat',
  options: { provider?: string; at?: string } = {},
  requestedModel = model,
  resolutionSource: ResolvedCard['resolutionSource'] = 'rate-card',
): PricingAssessment {
  return {
    schemaVersion: '1.0', status: 'unknown', model: model.trim(), currency: card.currency,
    amount: null, amountUsd: null, matchedModel, rateCardId: card.cardId,
    rateCardDigest: rateCardDigest(card), source: card.source,
    verification: card.verification, operation, provider: options.provider ?? card.provider,
    requestedModel, valuationTime: options.at ?? null, effectiveFrom: card.effectiveFrom,
    effectiveTo: card.effectiveTo, resolutionSource,
    rateComponents: rateComponents(card, usage, uncachedInput ?? usage.inputTokens),
    usage: usageJson(usage, uncachedInput), reason,
  }
}

function invalid(
  model: string,
  reason: string,
  operation = 'chat',
  provider?: string,
  requestedModel = model,
): PricingAssessment {
  return {
    schemaVersion: '1.0', status: 'invalid', model, currency: 'USD', amountUsd: null,
    amount: null, matchedModel: null, rateCardId: null, rateCardDigest: null,
    source: null, verification: null, operation, provider: provider ?? null, requestedModel,
    valuationTime: null, effectiveFrom: null, effectiveTo: null, resolutionSource: null,
    rateComponents: [], reason,
  }
}

function rateComponents(
  card: ResolvedCard['card'],
  usage: Required<UsageBreakdown>,
  uncachedInput: number,
): RateComponent[] {
  return [
    { component: 'uncached-input', tokens: uncachedInput, ratePerUnit: card.inputPerUnit, unitTokens: card.unitTokens },
    { component: 'cache-read', tokens: usage.cacheReadTokens, ratePerUnit: card.cacheReadPerUnit, unitTokens: card.unitTokens },
    { component: 'cache-write', tokens: usage.cacheWriteTokens, ratePerUnit: card.cacheWritePerUnit, unitTokens: card.unitTokens },
    { component: 'output', tokens: usage.outputTokens, ratePerUnit: card.outputPerUnit, unitTokens: card.unitTokens },
  ]
}

function rateCardDigest(card: ResolvedCard['card']): string {
  const encode = (value: string | null): string => value === null ? '-1:' : `${Buffer.byteLength(value, 'utf8')}:${value}`
  const array = (values: readonly string[]): string => [encode(String(values.length)), ...[...values].sort().map(encode)].join('')
  const values: Array<string | null> = [
    'gavio.rate-card.v1', card.cardId, card.model, card.inputPerUnit, card.outputPerUnit,
    String(card.unitTokens), card.currency, card.provider, card.cacheReadPerUnit,
    card.cacheWritePerUnit, card.effectiveFrom, card.effectiveTo, card.source,
    card.verification, String(card.explicitlyFree),
  ]
  const canonical = values.map(encode).join('') + array(card.aliases) + array(card.operations)
  return `sha256:${createHash('sha256').update(canonical, 'utf8').digest('hex')}`
}
