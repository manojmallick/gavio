/** DORA B_05.01 provider rows derived from observed Gavio provider calls. */

import { createHash } from 'node:crypto'
import { canonicalJson } from '../../canonical-json.js'

export const DORA_PROVIDER_REGISTER_SCHEMA_VERSION = '1.0.0' as const
export const DORA_PROVIDER_REGISTER_EXPORT_SCHEMA_VERSION = '1.0.0' as const
export const DORA_PROVIDER_REGISTER_NOTICE =
  'Provider details are operator-supplied and route evidence covers only the supplied Gavio runtime events. This B_05.01 input is not a complete DORA register of information, legal advice, or a compliance determination.' as const

const registerSchemaUri = 'https://gavio.io/schema/DoraProviderRegister.v1.json'
const exportSchemaUri = 'https://gavio.io/schema/DoraProviderRegisterExport.v1.json'
const idTypes = new Set(['LEI', 'EUID', 'CRN', 'VAT', 'PNR', 'NIN'])
const legalIdTypes = new Set(['LEI', 'EUID'])
const personTypes = new Set(['legal_person', 'individual_business'])
const inspectorEventTypes = new Set([
  'trace.start', 'interceptor.before.start', 'interceptor.before.end', 'provider.call.start',
  'provider.call.end', 'interceptor.after.start', 'interceptor.after.end', 'trace.end',
  'trace.error', 'cache.decision', 'reliability.event', 'governance.event', 'stream.first_token', 'stream.chunk',
])
const doraPersonTypes = {
  legal_person: 'Legal person, excluding individuals acting in business capacity',
  individual_business: 'Individual acting in a business capacity',
} as const
const providerRequiredKeys = [
  'providerKey', 'identificationCode', 'identificationCodeType', 'legalName', 'latinName',
  'personType', 'headquartersCountry', 'annualExpense', 'currency',
]
const providerOptionalKeys = [
  'additionalIdentificationCode', 'additionalIdentificationCodeType',
  'ultimateParentIdentificationCode', 'ultimateParentIdentificationCodeType',
]
const registerRootKeys = ['$schema', 'schemaVersion', 'providers', 'integrity']
const exportRootKeys = [
  '$schema', 'schemaVersion', 'assuranceNotice', 'generatedAt', 'templateCode',
  'providerRegisterDigest', 'providers', 'doraRows', 'routeEvidence', 'integrity',
]
const routeKeys = ['eventId', 'traceId', 'providerKey', 'model', 'attempt']
const doraColumnOrder = [
  'B_05.01.0010', 'B_05.01.0020', 'B_05.01.0030', 'B_05.01.0040',
  'B_05.01.0050', 'B_05.01.0060', 'B_05.01.0070', 'B_05.01.0080',
  'B_05.01.0090', 'B_05.01.0100', 'B_05.01.0110', 'B_05.01.0120',
]

export interface DoraProviderRecord {
  providerKey: string
  identificationCode: string
  identificationCodeType: 'LEI' | 'EUID' | 'CRN' | 'VAT' | 'PNR' | 'NIN'
  additionalIdentificationCode?: string
  additionalIdentificationCodeType?: 'LEI' | 'EUID' | 'CRN' | 'VAT' | 'PNR' | 'NIN'
  legalName: string
  latinName: string
  personType: 'legal_person' | 'individual_business'
  headquartersCountry: string
  annualExpense: number
  currency: string
  ultimateParentIdentificationCode?: string
  ultimateParentIdentificationCodeType?: 'LEI' | 'EUID' | 'CRN' | 'VAT' | 'PNR' | 'NIN'
}

export interface DoraProviderRegister {
  $schema: typeof registerSchemaUri
  schemaVersion: typeof DORA_PROVIDER_REGISTER_SCHEMA_VERSION
  providers: DoraProviderRecord[]
  integrity: { algorithm: 'sha256'; value: string }
}

export interface DoraProviderCallRouteEvidence {
  eventId: string
  traceId: string
  providerKey: string
  model: string
  attempt: number
}

export type DoraB05ProviderRow = Record<string, string | number>

export interface DoraProviderRegisterExport {
  $schema: typeof exportSchemaUri
  schemaVersion: typeof DORA_PROVIDER_REGISTER_EXPORT_SCHEMA_VERSION
  assuranceNotice: typeof DORA_PROVIDER_REGISTER_NOTICE
  generatedAt: string
  templateCode: 'B_05.01'
  providerRegisterDigest: string
  providers: DoraProviderRecord[]
  doraRows: DoraB05ProviderRow[]
  routeEvidence: DoraProviderCallRouteEvidence[]
  integrity: { algorithm: 'sha256'; value: string | null }
}

/** Build a versioned, tamper-evident source register from operator-supplied records. */
export function buildDoraProviderRegister(providers: DoraProviderRecord[]): DoraProviderRegister {
  if (!Array.isArray(providers)) throw new TypeError('providers must be an array of provider objects')
  const copied = jsonCopy(providers)
  validateProviders(copied)
  const register: DoraProviderRegister = {
    $schema: registerSchemaUri,
    schemaVersion: DORA_PROVIDER_REGISTER_SCHEMA_VERSION,
    providers: copied,
    integrity: { algorithm: 'sha256', value: '' },
  }
  register.integrity.value = doraProviderRegisterDigest(register)
  return register
}

/** Verify provider records and their canonical SHA-256 digest. */
export function verifyDoraProviderRegister(value: unknown): value is DoraProviderRegister {
  if (!validRegisterShape(value, false)) return false
  try {
    const register = value as DoraProviderRegister
    validateProviders(register.providers)
    return doraProviderRegisterDigest(register) === register.integrity.value
  } catch {
    return false
  }
}

/** Return the register digest with integrity.value set to JSON null. */
export function doraProviderRegisterDigest(value: unknown): string {
  if (!validRegisterShape(value, true)) throw new TypeError('invalid DORA provider register structure')
  const payload = jsonCopy(value) as DoraProviderRegister
  ;(payload.integrity as { algorithm: 'sha256'; value: string | null }).value = null
  return sha256(payload)
}

/** Build B_05.01 provider rows and per-call evidence from Inspector events. */
export function buildDoraProviderRegisterExport(options: {
  generatedAt: string
  providerRegister: DoraProviderRegister
  events: unknown[]
}): DoraProviderRegisterExport {
  if (!verifyDoraProviderRegister(options.providerRegister)) {
    throw new TypeError('DORA provider register failed verification')
  }
  if (!validUtcTimestamp(options.generatedAt)) {
    throw new TypeError('generatedAt must be an ISO 8601 UTC timestamp ending in Z')
  }
  const providerIndex = new Map(options.providerRegister.providers.map((provider) => [provider.providerKey, provider]))
  const routeEvidence = routeEvidenceFromEvents(options.events, providerIndex)
  const observed = new Set(routeEvidence.map((route) => route.providerKey))
  const providers = jsonCopy(options.providerRegister.providers.filter((provider) => observed.has(provider.providerKey)))
  const result: DoraProviderRegisterExport = {
    $schema: exportSchemaUri,
    schemaVersion: DORA_PROVIDER_REGISTER_EXPORT_SCHEMA_VERSION,
    assuranceNotice: DORA_PROVIDER_REGISTER_NOTICE,
    generatedAt: options.generatedAt,
    templateCode: 'B_05.01',
    providerRegisterDigest: options.providerRegister.integrity.value,
    providers,
    doraRows: providers.map(doraRow),
    routeEvidence,
    integrity: { algorithm: 'sha256', value: null },
  }
  result.integrity.value = doraProviderRegisterExportDigest(result)
  return result
}

/** Verify provider mappings, observed-key coverage, route evidence, and digest. */
export function verifyDoraProviderRegisterExport(value: unknown): value is DoraProviderRegisterExport {
  if (!validExportShape(value, false)) return false
  try {
    const exportValue = value as DoraProviderRegisterExport
    validateProviders(exportValue.providers)
    const providerIndex = new Map(exportValue.providers.map((provider) => [provider.providerKey, provider]))
    if (!jsonEqual(exportValue.doraRows, exportValue.providers.map(doraRow))) return false
    const observed = validateRouteEvidence(exportValue.routeEvidence, providerIndex)
    if (observed.size !== providerIndex.size || [...providerIndex.keys()].some((key) => !observed.has(key))) return false
    return doraProviderRegisterExportDigest(exportValue) === exportValue.integrity.value
  } catch {
    return false
  }
}

/** Return the export digest with integrity.value set to JSON null. */
export function doraProviderRegisterExportDigest(value: unknown): string {
  if (!validExportShape(value, true)) throw new TypeError('invalid DORA provider register export structure')
  const payload = jsonCopy(value) as DoraProviderRegisterExport
  payload.integrity.value = null
  return sha256(payload)
}

function routeEvidenceFromEvents(
  events: unknown[],
  providerIndex: Map<string, DoraProviderRecord>,
): DoraProviderCallRouteEvidence[] {
  if (!Array.isArray(events)) throw new TypeError('events must be an array of Inspector event objects')
  const eventIds = new Set<string>()
  const traceAttempts = new Set<string>()
  const routes: DoraProviderCallRouteEvidence[] = []
  events.forEach((value, index) => {
    if (!isRecord(value)) throw new TypeError(`runtime event ${index + 1} must be an object`)
    const eventId = value.eventId
    const traceId = value.traceId
    const eventType = value.type
    const data = value.data
    if (
      value.schemaVersion !== '1.0' || !nonemptyString(eventId) || !nonemptyString(traceId) ||
      !nonemptyString(eventType) || !nonnegativeInteger(value.tNs) || !nonnegativeInteger(value.seq) ||
      !isRecord(data)
    ) throw new TypeError(`runtime event ${index + 1} has a malformed Inspector event envelope`)
    if (!inspectorEventTypes.has(eventType)) {
      throw new TypeError(`runtime event ${eventId} has an unsupported Inspector event type: ${eventType}`)
    }
    if (eventIds.has(eventId)) throw new TypeError(`duplicate runtime event ID: ${eventId}`)
    eventIds.add(eventId)
    if (eventType !== 'provider.call.start') return
    const providerKey = data.provider
    const model = data.model
    const attempt = data.attempt
    if (!nonemptyString(providerKey) || !nonemptyString(model) || !positiveInteger(attempt)) {
      throw new TypeError(`provider.call.start event ${eventId} is malformed`)
    }
    if (!providerIndex.has(providerKey)) {
      throw new TypeError(`provider.call.start event ${eventId} uses unknown provider key: ${providerKey}`)
    }
    const attemptKey = JSON.stringify([traceId, attempt])
    if (traceAttempts.has(attemptKey)) {
      throw new TypeError(`duplicate provider call attempt ${attempt} in trace ${traceId}`)
    }
    traceAttempts.add(attemptKey)
    routes.push({ eventId, traceId, providerKey, model, attempt })
  })
  return routes.sort((left, right) => compareText(left.traceId, right.traceId) || left.attempt - right.attempt || compareText(left.eventId, right.eventId))
}

function validateProviders(value: unknown): asserts value is DoraProviderRecord[] {
  if (!Array.isArray(value)) throw new TypeError('providers must be an array')
  const providerKeys = new Set<string>()
  const identities = new Set<string>()
  for (const raw of value) {
    if (!isRecord(raw)) throw new TypeError('provider register entries must be objects')
    const keys = Object.keys(raw)
    if (
      providerRequiredKeys.some((key) => !Object.hasOwn(raw, key)) ||
      keys.some((key) => !providerRequiredKeys.includes(key) && !providerOptionalKeys.includes(key))
    ) throw new TypeError('provider register entry has missing or unsupported fields')
    const provider = raw as unknown as DoraProviderRecord
    if (typeof provider.providerKey !== 'string' || !/^[a-z][a-z0-9._-]{0,63}$/.test(provider.providerKey)) {
      throw new TypeError('providerKey must be a lowercase provider key')
    }
    if (providerKeys.has(provider.providerKey)) throw new TypeError(`duplicate provider key: ${provider.providerKey}`)
    providerKeys.add(provider.providerKey)
    for (const [field, text] of [
      ['identificationCode', provider.identificationCode], ['legalName', provider.legalName], ['latinName', provider.latinName],
    ] as const) {
      if (!nonemptyString(text)) throw new TypeError(`${field} must be a non-empty string for ${provider.providerKey}`)
    }
    if (typeof provider.identificationCodeType !== 'string' || !idTypes.has(provider.identificationCodeType)) {
      throw new TypeError(`unsupported identificationCodeType for ${provider.providerKey}`)
    }
    if (typeof provider.personType !== 'string' || !personTypes.has(provider.personType)) {
      throw new TypeError(`unsupported personType for ${provider.providerKey}`)
    }
    if (provider.personType === 'legal_person' && !legalIdTypes.has(provider.identificationCodeType)) {
      throw new TypeError(`legal person ${provider.providerKey} must use LEI or EUID`)
    }
    if (typeof provider.headquartersCountry !== 'string' || !/^[A-Z]{2}$/.test(provider.headquartersCountry)) {
      throw new TypeError(`headquartersCountry must be an uppercase ISO alpha-2 code for ${provider.providerKey}`)
    }
    if (typeof provider.currency !== 'string' || !/^[A-Z]{3}$/.test(provider.currency)) {
      throw new TypeError(`currency must be an uppercase ISO alpha-3 code for ${provider.providerKey}`)
    }
    if (typeof provider.annualExpense !== 'number' || !Number.isFinite(provider.annualExpense) || provider.annualExpense < 0) {
      throw new TypeError(`annualExpense must be a finite non-negative number for ${provider.providerKey}`)
    }
    validateOptionalPair(provider, 'additionalIdentificationCode', 'additionalIdentificationCodeType')
    validateOptionalPair(provider, 'ultimateParentIdentificationCode', 'ultimateParentIdentificationCodeType')
    addIdentity(identities, provider.identificationCodeType, provider.identificationCode)
    if (provider.additionalIdentificationCode !== undefined) {
      addIdentity(identities, provider.additionalIdentificationCodeType!, provider.additionalIdentificationCode)
    }
  }
}

function validateOptionalPair(
  provider: DoraProviderRecord,
  codeKey: 'additionalIdentificationCode' | 'ultimateParentIdentificationCode',
  typeKey: 'additionalIdentificationCodeType' | 'ultimateParentIdentificationCodeType',
): void {
  const code = provider[codeKey]
  const codeType = provider[typeKey]
  if ((code === undefined) !== (codeType === undefined)) {
    throw new TypeError(`${codeKey} and ${typeKey} must be supplied together for ${provider.providerKey}`)
  }
  if (code !== undefined && !nonemptyString(code)) throw new TypeError(`${codeKey} must be a non-empty string for ${provider.providerKey}`)
  if (codeType !== undefined && !idTypes.has(codeType)) throw new TypeError(`unsupported ${typeKey} for ${provider.providerKey}`)
  if (
    codeKey === 'additionalIdentificationCode' && provider.personType === 'legal_person' &&
    codeType !== undefined && !legalIdTypes.has(codeType)
  ) throw new TypeError(`legal person ${provider.providerKey} must use LEI or EUID for the additional code`)
}

function addIdentity(identities: Set<string>, type: string, value: string): void {
  const identity = JSON.stringify([type, value])
  if (identities.has(identity)) throw new TypeError(`duplicate provider identity: ${type}/${value}`)
  identities.add(identity)
}

function validateRouteEvidence(
  routes: unknown,
  providerIndex: Map<string, DoraProviderRecord>,
): Set<string> {
  if (!Array.isArray(routes)) throw new TypeError('routeEvidence must be an array')
  const eventIds = new Set<string>()
  const attempts = new Set<string>()
  const observed = new Set<string>()
  for (const route of routes) {
    if (!isRecord(route) || !sameKeys(route, routeKeys)) throw new TypeError('routeEvidence entries have missing or unsupported fields')
    if (
      !nonemptyString(route.eventId) || !nonemptyString(route.traceId) || !nonemptyString(route.providerKey) ||
      !nonemptyString(route.model) || !positiveInteger(route.attempt)
    ) throw new TypeError('routeEvidence entry is malformed')
    if (eventIds.has(route.eventId)) throw new TypeError(`duplicate runtime event ID: ${route.eventId}`)
    if (!providerIndex.has(route.providerKey)) throw new TypeError(`routeEvidence uses unknown provider key: ${route.providerKey}`)
    const attemptKey = JSON.stringify([route.traceId, route.attempt])
    if (attempts.has(attemptKey)) throw new TypeError(`duplicate provider call attempt ${route.attempt} in trace ${route.traceId}`)
    eventIds.add(route.eventId)
    attempts.add(attemptKey)
    observed.add(route.providerKey)
  }
  const expectedOrder = [...routes].sort((left, right) => {
    const a = left as DoraProviderCallRouteEvidence
    const b = right as DoraProviderCallRouteEvidence
    return compareText(a.traceId, b.traceId) || a.attempt - b.attempt || compareText(a.eventId, b.eventId)
  })
  if (!jsonEqual(routes, expectedOrder)) throw new TypeError('routeEvidence must be sorted by traceId, attempt, and eventId')
  return observed
}

function doraRow(provider: DoraProviderRecord): DoraB05ProviderRow {
  const row: DoraB05ProviderRow = {
    'B_05.01.0010': provider.identificationCode,
    'B_05.01.0020': provider.identificationCodeType,
    'B_05.01.0050': provider.legalName,
    'B_05.01.0060': provider.latinName,
    'B_05.01.0070': doraPersonTypes[provider.personType],
    'B_05.01.0080': provider.headquartersCountry,
    'B_05.01.0090': provider.currency,
    'B_05.01.0100': provider.annualExpense,
  }
  if (provider.additionalIdentificationCode !== undefined) {
    row['B_05.01.0030'] = provider.additionalIdentificationCode
    row['B_05.01.0040'] = provider.additionalIdentificationCodeType!
  }
  if (provider.ultimateParentIdentificationCode !== undefined) {
    row['B_05.01.0110'] = provider.ultimateParentIdentificationCode
    row['B_05.01.0120'] = provider.ultimateParentIdentificationCodeType!
  }
  return Object.fromEntries(doraColumnOrder.filter((key) => key in row).map((key) => [key, row[key]!]))
}

function validRegisterShape(value: unknown, allowEmptyDigest: boolean): value is DoraProviderRegister {
  if (!isRecord(value) || !sameKeys(value, registerRootKeys)) return false
  return value.$schema === registerSchemaUri && value.schemaVersion === DORA_PROVIDER_REGISTER_SCHEMA_VERSION &&
    Array.isArray(value.providers) && validIntegrity(value.integrity, allowEmptyDigest)
}

function validExportShape(value: unknown, allowEmptyDigest: boolean): value is DoraProviderRegisterExport {
  if (!isRecord(value) || !sameKeys(value, exportRootKeys)) return false
  return value.$schema === exportSchemaUri && value.schemaVersion === DORA_PROVIDER_REGISTER_EXPORT_SCHEMA_VERSION &&
    value.assuranceNotice === DORA_PROVIDER_REGISTER_NOTICE && validUtcTimestamp(value.generatedAt) &&
    value.templateCode === 'B_05.01' && typeof value.providerRegisterDigest === 'string' &&
    /^[0-9a-f]{64}$/.test(value.providerRegisterDigest) && Array.isArray(value.providers) &&
    Array.isArray(value.doraRows) && Array.isArray(value.routeEvidence) && validIntegrity(value.integrity, allowEmptyDigest)
}

function validIntegrity(value: unknown, allowEmptyDigest: boolean): value is { algorithm: 'sha256'; value: string | null } {
  if (!isRecord(value) || !sameKeys(value, ['algorithm', 'value']) || value.algorithm !== 'sha256') return false
  return value.value === null ? allowEmptyDigest : typeof value.value === 'string' && /^[0-9a-f]{64}$/.test(value.value)
}

function validUtcTimestamp(value: unknown): value is string {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z$/.test(value)) return false
  const parsed = Date.parse(value)
  return Number.isFinite(parsed) && new Date(parsed).toISOString().slice(0, 19) === value.slice(0, 19)
}

function nonemptyString(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0
}

function nonnegativeInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0
}

function positiveInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 1
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function sameKeys(value: Record<string, unknown>, expected: string[]): boolean {
  const actual = Object.keys(value)
  return actual.length === expected.length && expected.every((key) => Object.hasOwn(value, key))
}

function compareText(left: string, right: string): number {
  const a = Array.from(left, (char) => char.codePointAt(0)!)
  const b = Array.from(right, (char) => char.codePointAt(0)!)
  for (let index = 0; index < Math.min(a.length, b.length); index += 1) {
    if (a[index] !== b[index]) return a[index]! - b[index]!
  }
  return a.length - b.length
}

function jsonCopy<T>(value: T): T {
  const encoded = JSON.stringify(value)
  if (encoded === undefined) throw new TypeError('value must be JSON serializable')
  return JSON.parse(encoded) as T
}

function jsonEqual(left: unknown, right: unknown): boolean {
  return canonicalJson(left) === canonicalJson(right)
}

function sha256(value: unknown): string {
  return createHash('sha256').update(canonicalJson(value), 'utf8').digest('hex')
}
