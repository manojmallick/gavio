import { createHash } from 'node:crypto'
import { canonicalJson } from '../../canonical-json.js'
import { verifyProductionTrustBundle } from '../../trust.js'
import type { ProductionTrustBundle } from '../../trust.js'

export const COMPLIANCE_CATALOGUE_SCHEMA_VERSION = '1.0.0' as const
export const COMPLIANCE_EVIDENCE_EXPORT_SCHEMA_VERSION = '1.0.0' as const
export const COMPLIANCE_EVIDENCE_EXPORT_NOTICE =
  'Evidence index only; not legal advice or a compliance determination.' as const

export type ComplianceFramework = 'DORA' | 'GDPR' | 'EU_AI_ACT' | 'NIS2'

export interface ComplianceLegalReference {
  instrument: string
  article: string
  sourceUrl: string
}

export interface ComplianceEvidenceArtifact {
  id: string
  kind: 'gavio' | 'external'
  description: string
}

export interface ComplianceControlMapping {
  id: string
  framework: 'DORA' | 'GDPR' | 'EU_AI_ACT' | 'NIS2'
  legalReference: ComplianceLegalReference
  applicability: string
  controlDescription: string
  evidenceArtifacts: ComplianceEvidenceArtifact[]
  limitations: string[]
  externalEvidenceRequired: string[]
}

export interface ComplianceCatalogue {
  $schema: string
  schemaVersion: typeof COMPLIANCE_CATALOGUE_SCHEMA_VERSION
  catalogueId: 'gavio.eu-compliance-controls'
  version: string
  title: string
  description: string
  applicabilityNotice: string
  controls: ComplianceControlMapping[]
  integrity: { algorithm: 'sha256'; value: string | null }
}

export interface ComplianceEvidenceExport {
  $schema: 'https://gavio.io/schema/ComplianceEvidenceExport.v1.json'
  schemaVersion: typeof COMPLIANCE_EVIDENCE_EXPORT_SCHEMA_VERSION
  assuranceNotice: typeof COMPLIANCE_EVIDENCE_EXPORT_NOTICE
  framework: ComplianceFramework
  periodStart: string
  periodEnd: string
  generatedAt: string
  catalogue: ComplianceCatalogue
  sourceTrustBundle: ProductionTrustBundle
  controls: ComplianceControlMapping[]
  integrity: { algorithm: 'sha256'; value: string | null }
}

const frameworks = {
  DORA: {
    instrument: 'Regulation (EU) 2022/2554',
    sourceUrl: 'https://eur-lex.europa.eu/eli/reg/2022/2554/oj/eng',
    articles: ['28', '29', '30'],
  },
  GDPR: {
    instrument: 'Regulation (EU) 2016/679',
    sourceUrl: 'https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng',
    articles: ['5', '25', '30', '32'],
  },
  EU_AI_ACT: {
    instrument: 'Regulation (EU) 2024/1689',
    sourceUrl: 'https://eur-lex.europa.eu/eli/reg/2024/1689/oj/eng',
    articles: ['12', '13'],
  },
  NIS2: {
    instrument: 'Directive (EU) 2022/2555',
    sourceUrl: 'https://eur-lex.europa.eu/eli/dir/2022/2555/oj/eng',
    articles: ['21'],
  },
} as const

const expectedIds = new Set(
  Object.entries(frameworks).flatMap(([framework, detail]) =>
    detail.articles.map((article) => `${framework}-${article}`),
  ),
)
const rootKeys = [
  '$schema', 'schemaVersion', 'catalogueId', 'version', 'title', 'description',
  'applicabilityNotice', 'controls', 'integrity',
]
const controlKeys = [
  'id', 'framework', 'legalReference', 'applicability', 'controlDescription',
  'evidenceArtifacts', 'limitations', 'externalEvidenceRequired',
]
const exportRootKeys = [
  '$schema', 'schemaVersion', 'assuranceNotice', 'framework', 'periodStart', 'periodEnd',
  'generatedAt', 'catalogue', 'sourceTrustBundle', 'controls', 'integrity',
]
const frameworkNames = new Set<ComplianceFramework>(['DORA', 'GDPR', 'EU_AI_ACT', 'NIS2'])

/** Return the lowercase SHA-256 digest with integrity.value set to JSON null. */
export function complianceCatalogueDigest(catalogue: unknown): string {
  if (!validCatalogue(catalogue, true)) throw new TypeError('invalid compliance catalogue structure')
  const payload = JSON.parse(JSON.stringify(catalogue)) as ComplianceCatalogue
  payload.integrity.value = null
  return createHash('sha256').update(stableStringify(payload), 'utf8').digest('hex')
}

/** Return whether a catalogue has the supported structure and matching digest. */
export function verifyComplianceCatalogue(catalogue: unknown): boolean {
  if (!validCatalogue(catalogue, false)) return false
  const value = (catalogue as ComplianceCatalogue).integrity.value
  try {
    return complianceCatalogueDigest(catalogue) === value
  } catch {
    return false
  }
}

/** Build a digest-protected evidence index from verified catalogue and Trust Bundle inputs. */
export function buildComplianceEvidenceExport(options: {
  framework: ComplianceFramework
  periodStart: string
  periodEnd: string
  generatedAt: string
  catalogue: ComplianceCatalogue
  sourceTrustBundle: ProductionTrustBundle
}): ComplianceEvidenceExport {
  if (
    typeof options.framework !== 'string' ||
    !frameworkNames.has(options.framework as ComplianceFramework)
  ) throw new TypeError('unsupported compliance framework')
  if (!verifyComplianceCatalogue(options.catalogue)) {
    throw new TypeError('compliance catalogue failed verification')
  }
  const trustVerification = verifyProductionTrustBundle(options.sourceTrustBundle)
  if (!trustVerification.valid) {
    throw new TypeError(`source Trust Bundle failed verification: ${trustVerification.errors.join('; ')}`)
  }
  if (!validUtcTimestamp(options.generatedAt)) {
    throw new TypeError('generatedAt must be an ISO 8601 UTC timestamp ending in Z')
  }
  const residencyPeriod = getResidencyPeriod(options.sourceTrustBundle)
  if (
    residencyPeriod.periodStart !== options.periodStart ||
    residencyPeriod.periodEnd !== options.periodEnd ||
    !validUtcTimestamp(options.periodStart) || !validUtcTimestamp(options.periodEnd) ||
    Date.parse(options.periodStart) >= Date.parse(options.periodEnd)
  ) {
    throw new TypeError('requested period must exactly match source Trust Bundle residencyPeriod')
  }
  const catalogue = jsonCopy(options.catalogue) as ComplianceCatalogue
  const sourceTrustBundle = jsonCopy(options.sourceTrustBundle) as ProductionTrustBundle
  const controls = jsonCopy(
    catalogue.controls.filter((control) => control.framework === options.framework),
  ) as ComplianceControlMapping[]
  if (controls.length === 0) throw new TypeError(`catalogue has no controls for framework: ${options.framework}`)

  const result: ComplianceEvidenceExport = {
    $schema: 'https://gavio.io/schema/ComplianceEvidenceExport.v1.json',
    schemaVersion: COMPLIANCE_EVIDENCE_EXPORT_SCHEMA_VERSION,
    assuranceNotice: COMPLIANCE_EVIDENCE_EXPORT_NOTICE,
    framework: options.framework,
    periodStart: options.periodStart,
    periodEnd: options.periodEnd,
    generatedAt: options.generatedAt,
    catalogue,
    sourceTrustBundle,
    controls,
    integrity: { algorithm: 'sha256', value: null },
  }
  result.integrity.value = complianceEvidenceExportDigest(result)
  return result
}

/** Verify the export envelope, exact catalogue subset, source Trust Bundle and digest. */
export function verifyComplianceEvidenceExport(value: unknown): value is ComplianceEvidenceExport {
  if (!validEvidenceExportShape(value)) return false
  try {
    const exportValue = value as ComplianceEvidenceExport
    if (!verifyComplianceCatalogue(exportValue.catalogue)) return false
    if (!verifyProductionTrustBundle(exportValue.sourceTrustBundle).valid) return false
    const period = getResidencyPeriod(exportValue.sourceTrustBundle)
    if (
      period.periodStart !== exportValue.periodStart ||
      period.periodEnd !== exportValue.periodEnd ||
      Date.parse(exportValue.periodStart) >= Date.parse(exportValue.periodEnd)
    ) return false
    const expected = exportValue.catalogue.controls.filter(
      (control) => control.framework === exportValue.framework,
    )
    if (expected.length === 0 || !jsonEqual(exportValue.controls, expected)) return false
    return complianceEvidenceExportDigest(exportValue) === exportValue.integrity.value
  } catch {
    return false
  }
}

/** Return the export digest with integrity.value replaced by JSON null. */
export function complianceEvidenceExportDigest(exportValue: unknown): string {
  if (!validEvidenceExportShape(exportValue, true)) {
    throw new TypeError('invalid compliance evidence export structure')
  }
  const payload = jsonCopy(exportValue) as ComplianceEvidenceExport
  payload.integrity.value = null
  return createHash('sha256').update(canonicalJson(payload), 'utf8').digest('hex')
}

function validEvidenceExportShape(
  value: unknown,
  allowEmptyDigest = false,
): value is ComplianceEvidenceExport {
  if (!isRecord(value) || !hasExactKeys(value, exportRootKeys)) return false
  if (
    value.$schema !== 'https://gavio.io/schema/ComplianceEvidenceExport.v1.json' ||
    value.schemaVersion !== COMPLIANCE_EVIDENCE_EXPORT_SCHEMA_VERSION ||
    value.assuranceNotice !== COMPLIANCE_EVIDENCE_EXPORT_NOTICE ||
    typeof value.framework !== 'string' || !frameworkNames.has(value.framework as ComplianceFramework) ||
    !validUtcTimestamp(value.periodStart) || !validUtcTimestamp(value.periodEnd) ||
    Date.parse(value.periodStart) >= Date.parse(value.periodEnd) ||
    !validUtcTimestamp(value.generatedAt) || !isRecord(value.catalogue) ||
    !isRecord(value.sourceTrustBundle) || !Array.isArray(value.controls) || value.controls.length === 0
  ) return false
  if (!isRecord(value.integrity) || !hasExactKeys(value.integrity, ['algorithm', 'value'])) return false
  return value.integrity.algorithm === 'sha256' && (
    value.integrity.value === null
      ? allowEmptyDigest
      : typeof value.integrity.value === 'string' && /^[0-9a-f]{64}$/.test(value.integrity.value)
  )
}

function getResidencyPeriod(bundle: ProductionTrustBundle): { periodStart: string; periodEnd: string } {
  const evidence = bundle.evidence as unknown as Record<string, unknown>
  const period = evidence.residencyPeriod
  if (!isRecord(period) || typeof period.periodStart !== 'string' || typeof period.periodEnd !== 'string') {
    throw new TypeError('source Trust Bundle is missing residencyPeriod evidence')
  }
  return { periodStart: period.periodStart, periodEnd: period.periodEnd }
}

function validUtcTimestamp(value: unknown): value is string {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z$/.test(value)) {
    return false
  }
  const parsed = Date.parse(value)
  return Number.isFinite(parsed) && new Date(parsed).toISOString().slice(0, 19) === value.slice(0, 19)
}

function jsonCopy<T>(value: T): T {
  const encoded = JSON.stringify(value)
  if (encoded === undefined) throw new TypeError('value must be JSON serializable')
  return JSON.parse(encoded) as T
}

function jsonEqual(left: unknown, right: unknown): boolean {
  return stableStringify(left) === stableStringify(right)
}

function validCatalogue(value: unknown, allowEmptyDigest: boolean): value is ComplianceCatalogue {
  if (!isRecord(value) || !hasExactKeys(value, rootKeys)) return false
  if (
    value.$schema !== 'https://gavio.io/schema/ComplianceControlCatalogue.v1.json' ||
    value.schemaVersion !== COMPLIANCE_CATALOGUE_SCHEMA_VERSION ||
    value.catalogueId !== 'gavio.eu-compliance-controls' ||
    !nonEmpty(value.version) || !/^\d+\.\d+\.\d+$/.test(value.version) ||
    !nonEmpty(value.title) || !nonEmpty(value.description) || !nonEmpty(value.applicabilityNotice)
  ) return false

  if (!Array.isArray(value.controls) || value.controls.length !== expectedIds.size) return false
  const seen = new Set<string>()
  for (const control of value.controls) {
    if (!isRecord(control) || !hasExactKeys(control, controlKeys)) return false
    if (!nonEmpty(control.id) || seen.has(control.id)) return false
    seen.add(control.id)
    if (typeof control.framework !== 'string' || !Object.hasOwn(frameworks, control.framework)) return false
    const detail = frameworks[control.framework as keyof typeof frameworks]
    const reference = control.legalReference
    if (!isRecord(reference) || !hasExactKeys(reference, ['instrument', 'article', 'sourceUrl'])) return false
    if (
      typeof reference.article !== 'string' || !detail.articles.includes(reference.article as never) ||
      control.id !== `${control.framework}-${reference.article}` ||
      reference.instrument !== detail.instrument || reference.sourceUrl !== detail.sourceUrl
    ) return false
    if (!nonEmpty(control.applicability) || !nonEmpty(control.controlDescription)) return false
    if (!Array.isArray(control.evidenceArtifacts) || control.evidenceArtifacts.length === 0) return false
    for (const artifact of control.evidenceArtifacts) {
      if (!isRecord(artifact) || !hasExactKeys(artifact, ['id', 'kind', 'description'])) return false
      if (
        !nonEmpty(artifact.id) || !['gavio', 'external'].includes(String(artifact.kind)) ||
        !nonEmpty(artifact.description)
      ) return false
    }
    if (!stringArray(control.limitations, 1) || !stringArray(control.externalEvidenceRequired, 0)) return false
  }
  if (seen.size !== expectedIds.size || [...expectedIds].some((id) => !seen.has(id))) return false

  const integrity = value.integrity
  if (!isRecord(integrity) || !hasExactKeys(integrity, ['algorithm', 'value'])) return false
  if (integrity.algorithm !== 'sha256') return false
  return integrity.value === null
    ? allowEmptyDigest
    : typeof integrity.value === 'string' && /^[0-9a-f]{64}$/.test(integrity.value)
}

function nonEmpty(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0
}

function stringArray(value: unknown, minLength: number): value is string[] {
  return Array.isArray(value) && value.length >= minLength && value.every(nonEmpty)
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function hasExactKeys(value: Record<string, unknown>, expected: string[]): boolean {
  const actual = Object.keys(value).sort()
  const wanted = [...expected].sort()
  return actual.length === wanted.length && actual.every((key, index) => key === wanted[index])
}

function stableStringify(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stableStringify).join(',')}]`
  if (value && typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>)
      .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
    return `{${entries.map(([key, item]) => `${JSON.stringify(key)}:${stableStringify(item)}`).join(',')}}`
  }
  return JSON.stringify(value)
}
