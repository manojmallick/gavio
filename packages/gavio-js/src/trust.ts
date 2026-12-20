import { createHash } from 'node:crypto'
import { VERSION } from './version.js'
import type { AuditRecord } from './interceptors/audit/index.js'
import { verifyChain } from './interceptors/audit/index.js'

export const TRUST_SCHEMA_VERSION = '1.0'

const CONTENT_KEY_NAMES = new Set([
  'messages',
  'content',
  'diff',
  'rawmessages',
  'rawprompt',
  'rawresponse',
  'prompttext',
  'responsetext',
  'inputtext',
  'outputtext',
  'rawinput',
  'rawoutput',
])

export type TrustJsonValue =
  | string
  | number
  | boolean
  | null
  | TrustJsonValue[]
  | { [key: string]: TrustJsonValue }

export interface ProductionTrustBundle extends Record<string, unknown> {
  schemaVersion: string
  bundleId: string
  generatedAt: string
  sdk: Record<string, TrustJsonValue>
  release: Record<string, TrustJsonValue>
  runtime: Record<string, TrustJsonValue>
  privacy: Record<string, TrustJsonValue>
  evidence: {
    auditChain: {
      recordCount: number
      verified: boolean
      headHash: string
      tailHash: string
    }
    runtimeEvents: {
      eventCount: number
      contentFree: boolean
      eventTypes: string[]
    }
    controls: Array<Record<string, TrustJsonValue>>
    residencyPeriod?: ResidencyPeriodSummary
  }
  documents: Array<Record<string, TrustJsonValue>>
  bundleHash: string
}

export interface ProductionTrustBundleOptions {
  bundleId: string
  generatedAt: string
  release: Record<string, TrustJsonValue>
  runtime: Record<string, TrustJsonValue>
  sdk?: Record<string, TrustJsonValue>
  auditRecords?: AuditRecord[]
  auditChainVerified?: boolean
  runtimeEvents?: Array<Record<string, TrustJsonValue>>
  controls?: Array<Record<string, TrustJsonValue>>
  documents?: Array<Record<string, TrustJsonValue>>
  privacy?: Record<string, TrustJsonValue>
  residencyPeriod?: ResidencyPeriodSummary
}

export interface ResidencyPeriodSummary {
  periodStart: string
  periodEnd: string
  callsWithResidency: number
  decisionCount: number
  outcomeCounts: Record<'allow' | 'deny' | 'would_block', number>
  regions: Array<{
    id: string
    jurisdiction: string
    decisionCount: number
    outcomeCounts: Record<'allow' | 'deny' | 'would_block', number>
  }>
}

export interface ResidencyEvidenceReportOptions
  extends Omit<ProductionTrustBundleOptions, 'auditChainVerified' | 'residencyPeriod'> {
  auditRecords: AuditRecord[]
  periodStart: string
  periodEnd: string
}

export interface TrustBundleVerification {
  valid: boolean
  errors: string[]
  computedHash: string
}

export function buildProductionTrustBundle(
  options: ProductionTrustBundleOptions,
): ProductionTrustBundle {
  const records = options.auditRecords ?? []
  const events = options.runtimeEvents ?? []
  const auditChainVerified = options.auditChainVerified ?? verifyChain(records)
  const eventTypes = Array.from(
    new Set(
      events
        .map((event) => event.type)
        .filter((type): type is string => typeof type === 'string'),
    ),
  ).sort()

  const bundle: Omit<ProductionTrustBundle, 'bundleHash'> & { bundleHash?: string } = {
    schemaVersion: TRUST_SCHEMA_VERSION,
    bundleId: options.bundleId,
    generatedAt: options.generatedAt,
    sdk: options.sdk ?? { name: 'gavio-js', version: VERSION },
    release: options.release,
    runtime: options.runtime,
    privacy:
      options.privacy ??
      {
        contentMode: 'metadata_only',
        containsRawContent: false,
        redactedFields: ['messages', 'content', 'diff'],
      },
    evidence: {
      auditChain: auditChainSummary(records, auditChainVerified),
      runtimeEvents: {
        eventCount: events.length,
        contentFree: !containsContentKeys(events),
        eventTypes,
      },
      controls: options.controls ?? [],
      ...(options.residencyPeriod ? { residencyPeriod: options.residencyPeriod } : {}),
    },
    documents: options.documents ?? [],
  }
  bundle.bundleHash = trustBundleHash(bundle)
  return bundle as ProductionTrustBundle
}

export function buildResidencyEvidenceReport(
  options: ResidencyEvidenceReportOptions,
): ProductionTrustBundle {
  if (!verifyChain(options.auditRecords)) {
    throw new TypeError('residency evidence requires a complete, verified audit chain')
  }
  const residencyPeriod = residencyPeriodSummary(
    options.auditRecords,
    options.periodStart,
    options.periodEnd,
  )
  return buildProductionTrustBundle({ ...options, auditChainVerified: true, residencyPeriod })
}

export function verifyProductionTrustBundle(
  bundle: Record<string, unknown>,
): TrustBundleVerification {
  const computedHash = trustBundleHash(bundle)
  const errors: string[] = []

  if (bundle.schemaVersion !== TRUST_SCHEMA_VERSION) {
    errors.push('schemaVersion must be 1.0')
  }
  if (bundle.bundleHash !== computedHash) {
    errors.push('bundleHash does not match bundle content')
  }
  if (containsContentKeys(bundle)) {
    errors.push('bundle contains content-bearing keys')
  }

  const privacy = asRecord(bundle.privacy)
  if (privacy.contentMode !== 'metadata_only') {
    errors.push('privacy.contentMode must be metadata_only')
  }
  if (privacy.containsRawContent !== false) {
    errors.push('privacy.containsRawContent must be false')
  }

  const evidence = asRecord(bundle.evidence)
  const auditChain = asRecord(evidence.auditChain)
  if (auditChain.verified !== true) {
    errors.push('evidence.auditChain.verified must be true')
  }
  const runtimeEvents = asRecord(evidence.runtimeEvents)
  if (runtimeEvents.contentFree !== true) {
    errors.push('evidence.runtimeEvents.contentFree must be true')
  }
  if (Object.hasOwn(evidence, 'residencyPeriod')) {
    errors.push(...residencyPeriodErrors(evidence.residencyPeriod))
  }

  return { valid: errors.length === 0, errors, computedHash }
}

const residencyOutcomes = ['allow', 'deny', 'would_block'] as const
type ResidencyOutcome = (typeof residencyOutcomes)[number]

function residencyPeriodSummary(
  records: AuditRecord[],
  periodStart: string,
  periodEnd: string,
): ResidencyPeriodSummary {
  const start = parsePeriodTimestamp(periodStart, 'periodStart')
  const end = parsePeriodTimestamp(periodEnd, 'periodEnd')
  if (start >= end) throw new TypeError('periodStart must be before periodEnd')

  const outcomeCounts = emptyOutcomeCounts()
  const regions = new Map<string, ResidencyPeriodSummary['regions'][number]>()
  let callsWithResidency = 0
  let decisionCount = 0
  for (const record of records) {
    const timestamp = parseAuditTimestamp(record.timestampUtc)
    if (timestamp < start || timestamp >= end) continue
    if (record.dataResidency.length > 0) callsWithResidency += 1
    for (const rawEvent of record.dataResidency) {
      if (!isRecord(rawEvent)) throw new TypeError('residency audit events must be objects')
      const outcome = rawEvent['outcome']
      if (!isResidencyOutcome(outcome)) {
        throw new TypeError('residency audit events require a known outcome')
      }
      const endpoints = rawEvent['endpointRegions']
      if (!Array.isArray(endpoints)) {
        throw new TypeError('residency audit events require endpointRegions arrays')
      }
      outcomeCounts[outcome] += 1
      decisionCount += 1
      const seen = new Set<string>()
      for (const endpoint of endpoints) {
        if (!isRecord(endpoint)) throw new TypeError('endpoint regions must be objects')
        const id = endpoint['id']
        const jurisdiction = endpoint['jurisdiction']
        if (typeof id !== 'string' || !id.trim() || typeof jurisdiction !== 'string' || !jurisdiction.trim()) {
          throw new TypeError('endpoint regions require id and jurisdiction strings')
        }
        const normalizedId = id.trim().toLowerCase()
        const normalizedJurisdiction = jurisdiction.trim().toLowerCase()
        const key = `${normalizedId}\u0000${normalizedJurisdiction}`
        if (seen.has(key)) continue
        seen.add(key)
        const region = regions.get(key) ?? {
          id: normalizedId,
          jurisdiction: normalizedJurisdiction,
          decisionCount: 0,
          outcomeCounts: emptyOutcomeCounts(),
        }
        region.decisionCount += 1
        region.outcomeCounts[outcome] += 1
        regions.set(key, region)
      }
    }
  }

  return {
    periodStart,
    periodEnd,
    callsWithResidency,
    decisionCount,
    outcomeCounts,
    regions: [...regions.values()].sort((a, b) => {
      const idOrder = a.id < b.id ? -1 : a.id > b.id ? 1 : 0
      return idOrder || (a.jurisdiction < b.jurisdiction ? -1 : a.jurisdiction > b.jurisdiction ? 1 : 0)
    }),
  }
}

function residencyPeriodErrors(value: unknown): string[] {
  const prefix = 'evidence.residencyPeriod'
  if (!isRecord(value)) return [`${prefix} must be an object`]
  const errors: string[] = []
  const expectedFields = [
    'periodStart',
    'periodEnd',
    'callsWithResidency',
    'decisionCount',
    'outcomeCounts',
    'regions',
  ]
  if (!sameStringSet(Object.keys(value), expectedFields)) {
    errors.push(`${prefix} must contain exactly the canonical residency period fields`)
  }
  try {
    const start = parsePeriodTimestamp(value['periodStart'], `${prefix}.periodStart`)
    const end = parsePeriodTimestamp(value['periodEnd'], `${prefix}.periodEnd`)
    if (start >= end) errors.push(`${prefix}.periodStart must be before periodEnd`)
  } catch (error) {
    errors.push(error instanceof Error ? error.message : `${prefix} timestamps are invalid`)
  }

  const calls = value['callsWithResidency']
  const decisions = value['decisionCount']
  if (!isNonNegativeInteger(calls)) errors.push(`${prefix}.callsWithResidency must be a non-negative integer`)
  if (!isNonNegativeInteger(decisions)) errors.push(`${prefix}.decisionCount must be a non-negative integer`)

  const outcomes = value['outcomeCounts']
  if (!isRecord(outcomes) || !sameStringSet(Object.keys(outcomes), residencyOutcomes)) {
    errors.push(`${prefix}.outcomeCounts must contain allow, deny, and would_block`)
  } else if (residencyOutcomes.some((outcome) => !isNonNegativeInteger(outcomes[outcome]))) {
    errors.push(`${prefix}.outcomeCounts values must be non-negative integers`)
  } else if (isNonNegativeInteger(decisions) && sumOutcomeCounts(outcomes) !== decisions) {
    errors.push(`${prefix}.outcomeCounts must sum to decisionCount`)
  }
  if (isNonNegativeInteger(calls) && isNonNegativeInteger(decisions) && calls > decisions) {
    errors.push(`${prefix}.callsWithResidency cannot exceed decisionCount`)
  }

  const rawRegions = value['regions']
  if (!Array.isArray(rawRegions)) return [...errors, `${prefix}.regions must be an array`]
  const seen = new Set<string>()
  let previousRegion: { id: string; jurisdiction: string } | undefined
  rawRegions.forEach((region, index) => {
    const regionPrefix = `${prefix}.regions[${index}]`
    if (!isRecord(region)) {
      errors.push(`${regionPrefix} must be an object`)
      return
    }
    if (!sameStringSet(Object.keys(region), ['id', 'jurisdiction', 'decisionCount', 'outcomeCounts'])) {
      errors.push(`${regionPrefix} must contain exactly the canonical region fields`)
    }
    const id = region['id']
    const jurisdiction = region['jurisdiction']
    if (typeof id !== 'string' || !id.trim()) errors.push(`${regionPrefix}.id must be a non-empty string`)
    if (typeof jurisdiction !== 'string' || !jurisdiction.trim()) {
      errors.push(`${regionPrefix}.jurisdiction must be a non-empty string`)
    }
    if (typeof id === 'string' && typeof jurisdiction === 'string') {
      const key = `${id.trim().toLowerCase()}\u0000${jurisdiction.trim().toLowerCase()}`
      if (seen.has(key)) errors.push(`${regionPrefix} duplicates an endpoint region`)
      seen.add(key)
      const currentRegion = {
        id: id.trim().toLowerCase(),
        jurisdiction: jurisdiction.trim().toLowerCase(),
      }
      if (
        previousRegion &&
        (currentRegion.id < previousRegion.id ||
          (currentRegion.id === previousRegion.id &&
            currentRegion.jurisdiction < previousRegion.jurisdiction))
      ) {
        errors.push(`${prefix}.regions must be sorted by id and jurisdiction`)
      }
      previousRegion = currentRegion
    }
    const regionDecisions = region['decisionCount']
    if (!isNonNegativeInteger(regionDecisions)) {
      errors.push(`${regionPrefix}.decisionCount must be a non-negative integer`)
    } else if (isNonNegativeInteger(decisions) && regionDecisions > decisions) {
      errors.push(`${regionPrefix}.decisionCount cannot exceed decisionCount`)
    }
    const regionOutcomes = region['outcomeCounts']
    if (!isRecord(regionOutcomes) || !sameStringSet(Object.keys(regionOutcomes), residencyOutcomes)) {
      errors.push(`${regionPrefix}.outcomeCounts must contain allow, deny, and would_block`)
    } else if (residencyOutcomes.some((outcome) => !isNonNegativeInteger(regionOutcomes[outcome]))) {
      errors.push(`${regionPrefix}.outcomeCounts values must be non-negative integers`)
    } else if (isNonNegativeInteger(regionDecisions) && sumOutcomeCounts(regionOutcomes) !== regionDecisions) {
      errors.push(`${regionPrefix}.outcomeCounts must sum to decisionCount`)
    } else if (isRecord(outcomes) && sameStringSet(Object.keys(outcomes), residencyOutcomes)) {
      for (const outcome of residencyOutcomes) {
        if (
          isNonNegativeInteger(regionOutcomes[outcome]) &&
          isNonNegativeInteger(outcomes[outcome]) &&
          regionOutcomes[outcome] > outcomes[outcome]
        ) {
          errors.push(`${regionPrefix}.outcomeCounts.${outcome} cannot exceed overall count`)
        }
      }
    }
  })
  return errors
}

function parsePeriodTimestamp(value: unknown, field: string): number {
  if (
    typeof value !== 'string' ||
    !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z$/.test(value)
  ) {
    throw new TypeError(`${field} must be an ISO 8601 UTC timestamp ending in Z`)
  }
  const parsed = Date.parse(value)
  if (!Number.isFinite(parsed)) throw new TypeError(`${field} must be an ISO 8601 UTC timestamp ending in Z`)
  const datePart = value.slice(0, 10)
  if (new Date(parsed).toISOString().slice(0, 10) !== datePart) {
    throw new TypeError(`${field} must be an ISO 8601 UTC timestamp ending in Z`)
  }
  return parsed
}

function parseAuditTimestamp(value: string): number {
  const parsed = Date.parse(value)
  if (!Number.isFinite(parsed) || !/[zZ]|[+-]\d{2}:?\d{2}$/.test(value)) {
    throw new TypeError('audit record timestamp must include a timezone')
  }
  return parsed
}

function emptyOutcomeCounts(): Record<ResidencyOutcome, number> {
  return { allow: 0, deny: 0, would_block: 0 }
}

function isResidencyOutcome(value: unknown): value is ResidencyOutcome {
  return typeof value === 'string' && residencyOutcomes.includes(value as ResidencyOutcome)
}

function isNonNegativeInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
}

function sumOutcomeCounts(value: Record<string, unknown>): number {
  return residencyOutcomes.reduce((total, outcome) => total + (value[outcome] as number), 0)
}

function sameStringSet(actual: string[], expected: readonly string[]): boolean {
  return actual.length === expected.length && expected.every((key) => actual.includes(key))
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

export function trustBundleHash(bundle: Record<string, unknown>): string {
  const canonical = stableStringify(withoutBundleHash(bundle))
  return `sha256:${createHash('sha256').update(canonical, 'utf8').digest('hex')}`
}

function auditChainSummary(
  records: AuditRecord[],
  verified: boolean,
): ProductionTrustBundle['evidence']['auditChain'] {
  const hashes = records.map((record) => record.contentHash())
  return {
    recordCount: records.length,
    verified,
    headHash: hashes[0] ? prefixedHash(hashes[0]) : '',
    tailHash: hashes.length ? prefixedHash(hashes[hashes.length - 1] as string) : '',
  }
}

function prefixedHash(value: string): string {
  return value.startsWith('sha256:') || value.length === 0 ? value : `sha256:${value}`
}

function withoutBundleHash(bundle: Record<string, unknown>): Record<string, unknown> {
  const { bundleHash: _bundleHash, ...rest } = bundle
  return rest
}

function stableStringify(value: unknown): string {
  if (value === null || typeof value !== 'object') return JSON.stringify(value) ?? 'null'
  if (Array.isArray(value)) return `[${value.map(stableStringify).join(',')}]`
  const obj = value as Record<string, unknown>
  const parts = Object.keys(obj)
    .sort()
    .map((key) => `${JSON.stringify(key)}:${stableStringify(obj[key])}`)
  return `{${parts.join(',')}}`
}

function containsContentKeys(value: unknown): boolean {
  if (Array.isArray(value)) return value.some((item) => containsContentKeys(item))
  if (value === null || typeof value !== 'object') return false

  for (const [key, nested] of Object.entries(value as Record<string, unknown>)) {
    const normalized = key.replace(/[_-]/g, '').toLowerCase()
    if (CONTENT_KEY_NAMES.has(normalized)) return true
    if (containsContentKeys(nested)) return true
  }
  return false
}

function asRecord(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}
}
