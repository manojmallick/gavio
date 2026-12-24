import { createHash } from 'node:crypto'
import { canonicalJson } from '../../canonical-json.js'
import { verifyPlatformRuntimeProfile } from '../../platform-runtime.js'
import type { PlatformRuntimeProfile } from '../../platform-runtime.js'
import { verifyComplianceCatalogue } from './compliance-catalogue.js'
import type {
  ComplianceCatalogue,
  ComplianceControlMapping,
} from './compliance-catalogue.js'

export const COMPLIANCE_GAP_REPORT_SCHEMA_VERSION = '1.0.0' as const
export const COMPLIANCE_GAP_REPORT_NOTICE =
  'Statuses reflect profile-reported evidence only; this report is not legal advice or a compliance determination.' as const

export type ComplianceGapArtifactStatus = 'pass' | 'warn' | 'fail' | 'not_applicable' | 'not_reported'

export interface ComplianceGapEvidenceArtifact {
  id: string
  kind: 'gavio' | 'external'
  description: string
  status: ComplianceGapArtifactStatus
  source?: string
}

export interface ComplianceArticleGap {
  artifactId: string
  kind: 'gavio' | 'external'
  status: 'warn' | 'fail' | 'not_reported'
  message: string
}

export interface ComplianceArticleGapReport {
  id: string
  framework: ComplianceControlMapping['framework']
  legalReference: ComplianceControlMapping['legalReference']
  applicability: string
  controlDescription: string
  evidenceArtifacts: ComplianceGapEvidenceArtifact[]
  limitations: string[]
  externalEvidenceRequired: string[]
  gaps: ComplianceArticleGap[]
}

export interface ComplianceGapReport {
  $schema: 'https://gavio.io/schema/ComplianceGapReport.v1.json'
  schemaVersion: typeof COMPLIANCE_GAP_REPORT_SCHEMA_VERSION
  assuranceNotice: typeof COMPLIANCE_GAP_REPORT_NOTICE
  generatedAt: string
  catalogue: ComplianceCatalogue
  sourceProfile: PlatformRuntimeProfile
  articles: ComplianceArticleGapReport[]
  integrity: { algorithm: 'sha256'; value: string | null }
}

const schemaUri = 'https://gavio.io/schema/ComplianceGapReport.v1.json'
const rootKeys = [
  '$schema', 'schemaVersion', 'assuranceNotice', 'generatedAt', 'catalogue', 'sourceProfile',
  'articles', 'integrity',
]
const profileStatuses = new Set(['pass', 'warn', 'fail', 'not_applicable'])
const profileControlTypes = new Set([
  'policy_pack', 'budget_policy', 'tool_runtime', 'eval_suite',
  'trust_bundle', 'release_gate', 'integration', 'other',
])

/** Build a self-contained per-article gap report from a verified catalogue and profile. */
export function buildComplianceGapReport(options: {
  generatedAt: string
  catalogue: ComplianceCatalogue
  profile: PlatformRuntimeProfile
}): ComplianceGapReport {
  if (!verifyComplianceCatalogue(options.catalogue)) {
    throw new TypeError('compliance catalogue failed verification')
  }
  try {
    if (!verifyPlatformRuntimeProfile(options.profile).valid) {
      throw new TypeError('Platform Runtime Profile failed verification')
    }
  } catch (error) {
    if (error instanceof TypeError && error.message === 'Platform Runtime Profile failed verification') {
      throw error
    }
    throw new TypeError('Platform Runtime Profile is malformed')
  }
  if (!validUtcTimestamp(options.generatedAt)) {
    throw new TypeError('generatedAt must be an ISO 8601 UTC timestamp ending in Z')
  }
  const profileControls = profileControlIndex(options.profile)
  const report: ComplianceGapReport = {
    $schema: schemaUri,
    schemaVersion: COMPLIANCE_GAP_REPORT_SCHEMA_VERSION,
    assuranceNotice: COMPLIANCE_GAP_REPORT_NOTICE,
    generatedAt: options.generatedAt,
    catalogue: jsonCopy(options.catalogue),
    sourceProfile: jsonCopy(options.profile),
    articles: options.catalogue.controls.map((control) => articleReport(control, profileControls)),
    integrity: { algorithm: 'sha256', value: null },
  }
  report.integrity.value = complianceGapReportDigest(report)
  return report
}

/** Verify source documents, per-article artifact statuses, and the report digest. */
export function verifyComplianceGapReport(value: unknown): value is ComplianceGapReport {
  if (!validReportShape(value)) return false
  try {
    const report = value as ComplianceGapReport
    if (!verifyComplianceCatalogue(report.catalogue)) return false
    if (!verifyPlatformRuntimeProfile(report.sourceProfile).valid) return false
    const expected = buildComplianceGapReport({
      generatedAt: report.generatedAt,
      catalogue: report.catalogue,
      profile: report.sourceProfile,
    })
    return jsonEqual(report.articles, expected.articles) &&
      complianceGapReportDigest(report) === report.integrity.value
  } catch {
    return false
  }
}

/** Return the report SHA-256 digest with integrity.value set to JSON null. */
export function complianceGapReportDigest(value: unknown): string {
  if (!validReportShape(value, true)) throw new TypeError('invalid compliance gap report structure')
  const payload = jsonCopy(value) as ComplianceGapReport
  payload.integrity.value = null
  return createHash('sha256').update(canonicalJson(payload), 'utf8').digest('hex')
}

function articleReport(
  control: ComplianceControlMapping,
  profileControls: Map<string, Record<string, unknown>>,
): ComplianceArticleGapReport {
  const gaps: ComplianceArticleGap[] = []
  const evidenceArtifacts = control.evidenceArtifacts.map((artifact) => {
    const profileControl = profileControls.get(artifact.id)
    const status = (profileControl?.status as ComplianceGapArtifactStatus | undefined) ?? 'not_reported'
    const detail: ComplianceGapEvidenceArtifact = {
      id: artifact.id,
      kind: artifact.kind,
      description: artifact.description,
      status,
    }
    if (typeof profileControl?.source === 'string') detail.source = profileControl.source
    if (status === 'warn' || status === 'fail' || status === 'not_reported') {
      const messages = {
        warn: `profile reports warning status for evidence artifact ${artifact.id}`,
        fail: `profile reports failed status for evidence artifact ${artifact.id}`,
        not_reported: `profile does not report evidence artifact ${artifact.id}`,
      }
      gaps.push({ artifactId: artifact.id, kind: artifact.kind, status, message: messages[status] })
    }
    return detail
  })
  return {
    id: control.id,
    framework: control.framework,
    legalReference: jsonCopy(control.legalReference),
    applicability: control.applicability,
    controlDescription: control.controlDescription,
    evidenceArtifacts,
    limitations: [...control.limitations],
    externalEvidenceRequired: [...control.externalEvidenceRequired],
    gaps,
  }
}

function profileControlIndex(profile: PlatformRuntimeProfile): Map<string, Record<string, unknown>> {
  if (!Array.isArray(profile.controls)) throw new TypeError('Platform Runtime Profile controls must be an array')
  const index = new Map<string, Record<string, unknown>>()
  for (const control of profile.controls) {
    if (!isRecord(control) || typeof control.id !== 'string' || control.id.trim().length === 0) {
      throw new TypeError('Platform Runtime Profile controls must have non-empty string IDs')
    }
    if (typeof control.type !== 'string' || !profileControlTypes.has(control.type)) {
      throw new TypeError(`unsupported Platform Runtime Profile control type for ${control.id}`)
    }
    if (typeof control.status !== 'string' || !profileStatuses.has(control.status)) {
      throw new TypeError(`unsupported Platform Runtime Profile control status for ${control.id}`)
    }
    if (index.has(control.id)) throw new TypeError(`duplicate Platform Runtime Profile control ID: ${control.id}`)
    if (control.source !== undefined && typeof control.source !== 'string') {
      throw new TypeError(`Platform Runtime Profile control source must be a string: ${control.id}`)
    }
    index.set(control.id, control)
  }
  return index
}

function validReportShape(value: unknown, allowEmptyDigest = false): value is ComplianceGapReport {
  if (!isRecord(value) || !hasExactKeys(value, rootKeys)) return false
  if (
    value.$schema !== schemaUri || value.schemaVersion !== COMPLIANCE_GAP_REPORT_SCHEMA_VERSION ||
    value.assuranceNotice !== COMPLIANCE_GAP_REPORT_NOTICE || !validUtcTimestamp(value.generatedAt) ||
    !isRecord(value.catalogue) || !isRecord(value.sourceProfile) || !Array.isArray(value.articles) ||
    !isRecord(value.integrity) || !hasExactKeys(value.integrity, ['algorithm', 'value']) ||
    value.integrity.algorithm !== 'sha256'
  ) return false
  return value.integrity.value === null
    ? allowEmptyDigest
    : typeof value.integrity.value === 'string' && /^[0-9a-f]{64}$/.test(value.integrity.value)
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
  return canonicalJson(left) === canonicalJson(right)
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function hasExactKeys(value: Record<string, unknown>, expected: string[]): boolean {
  const actual = Object.keys(value).sort()
  const wanted = [...expected].sort()
  return actual.length === wanted.length && actual.every((key, index) => key === wanted[index])
}
