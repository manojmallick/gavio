import { createHash } from 'node:crypto'

export const COMPLIANCE_CATALOGUE_SCHEMA_VERSION = '1.0.0' as const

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
