import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import {
  buildComplianceEvidenceExport,
  complianceEvidenceExportDigest,
  complianceCatalogueDigest,
  verifyComplianceEvidenceExport,
  verifyComplianceCatalogue,
} from '../../src/interceptors/pii/index.js'

const vectorUrl = new URL('../../../../test-vectors/compliance/control-catalogue.json', import.meta.url)
const catalogue = JSON.parse(readFileSync(fileURLToPath(vectorUrl), 'utf8')) as Record<string, any>
const exportVectorUrl = new URL('../../../../test-vectors/compliance/evidence-export.json', import.meta.url)
const exportVector = JSON.parse(readFileSync(fileURLToPath(exportVectorUrl), 'utf8')) as Record<string, any>
const trustVectorUrl = new URL('../../../../test-vectors/trust/residency-period-report.json', import.meta.url)
const trustBundle = JSON.parse(readFileSync(fileURLToPath(trustVectorUrl), 'utf8')) as Record<string, any>

describe('EU compliance catalogue', () => {
  it('verifies the shared cross-SDK vector', () => {
    expect(verifyComplianceCatalogue(catalogue)).toBe(true)
    expect(complianceCatalogueDigest(catalogue)).toBe(catalogue.integrity.value)
  })

  it('rejects tampering and structurally invalid catalogues', () => {
    const changed = structuredClone(catalogue)
    changed.controls[0].controlDescription += ' Tampered.'
    expect(verifyComplianceCatalogue(changed)).toBe(false)

    const incomplete = structuredClone(catalogue)
    incomplete.controls.pop()
    expect(verifyComplianceCatalogue(incomplete)).toBe(false)

    const unknownField = { ...catalogue, unexpected: true }
    expect(verifyComplianceCatalogue(unknownField)).toBe(false)
  })
})

describe('EU compliance evidence export', () => {
  it('verifies the shared cross-SDK vector and digest', () => {
    expect(verifyComplianceEvidenceExport(exportVector)).toBe(true)
    expect(complianceEvidenceExportDigest(exportVector)).toBe(exportVector.integrity.value)
    expect(exportVector.controls).toHaveLength(4)
  })

  it('builds the same export digest from verified catalogue and Trust Bundle sources', () => {
    const period = trustBundle.evidence.residencyPeriod
    const actual = buildComplianceEvidenceExport({
      framework: 'GDPR',
      periodStart: period.periodStart,
      periodEnd: period.periodEnd,
      generatedAt: '2026-07-13T00:00:00Z',
      catalogue: catalogue as any,
      sourceTrustBundle: trustBundle as any,
    })
    expect(verifyComplianceEvidenceExport(actual)).toBe(true)
    expect(actual.integrity.value).toBe(exportVector.integrity.value)
    expect(actual.controls).toEqual(exportVector.controls)
  })

  it('rejects tampered controls, digest, and period mismatch', () => {
    const changed = structuredClone(exportVector)
    changed.controls[0].controlDescription += ' Tampered.'
    expect(verifyComplianceEvidenceExport(changed)).toBe(false)

    const wrongDigest = structuredClone(exportVector)
    wrongDigest.integrity.value = '0'.repeat(64)
    expect(verifyComplianceEvidenceExport(wrongDigest)).toBe(false)

    const period = trustBundle.evidence.residencyPeriod
    expect(() => buildComplianceEvidenceExport({
      framework: 'GDPR',
      periodStart: period.periodStart,
      periodEnd: '2026-07-14T00:00:00Z',
      generatedAt: '2026-07-13T00:00:00Z',
      catalogue: catalogue as any,
      sourceTrustBundle: trustBundle as any,
    })).toThrow(/exactly match/)
  })
})
