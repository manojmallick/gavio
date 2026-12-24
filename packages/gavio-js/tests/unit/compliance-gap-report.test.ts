import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { platformProfileHash, platformRuntimeReadiness } from '../../src/platform-runtime.js'
import {
  buildComplianceGapReport,
  complianceGapReportDigest,
  verifyComplianceGapReport,
} from '../../src/interceptors/pii/index.js'

const vectorUrl = new URL('../../../../test-vectors/compliance/gap-report.json', import.meta.url)
const vector = JSON.parse(readFileSync(fileURLToPath(vectorUrl), 'utf8')) as Record<string, any>

describe('compliance gap report', () => {
  it('verifies and rebuilds the shared per-article cross-SDK vector', () => {
    expect(verifyComplianceGapReport(vector)).toBe(true)
    expect(complianceGapReportDigest(vector)).toBe(vector.integrity.value)

    const report = buildComplianceGapReport({
      generatedAt: vector.generatedAt,
      catalogue: vector.catalogue,
      profile: vector.sourceProfile,
    })
    expect(report).toEqual(vector)
    expect(report.articles).toHaveLength(10)
    expect(new Set(report.articles.map((article) => article.framework))).toEqual(
      new Set(['DORA', 'GDPR', 'EU_AI_ACT', 'NIS2']),
    )
    expect(new Set(report.articles.flatMap((article) => article.evidenceArtifacts.map((item) => item.status)))).toEqual(
      new Set(['pass', 'warn', 'fail', 'not_applicable', 'not_reported']),
    )
    expect(report).not.toHaveProperty('score')
    expect(report).not.toHaveProperty('complianceScore')
  })

  it('rejects tampered rows, source documents, and digests', () => {
    const changed = structuredClone(vector)
    changed.articles[0].evidenceArtifacts[0].status = 'not_reported'
    expect(verifyComplianceGapReport(changed)).toBe(false)

    const sourceChanged = structuredClone(vector)
    sourceChanged.sourceProfile.controls[0].status = 'fail'
    expect(verifyComplianceGapReport(sourceChanged)).toBe(false)

    const catalogueChanged = structuredClone(vector)
    catalogueChanged.catalogue.controls[0].controlDescription += ' Tampered.'
    expect(verifyComplianceGapReport(catalogueChanged)).toBe(false)

    const wrongDigest = structuredClone(vector)
    wrongDigest.integrity.value = '0'.repeat(64)
    expect(verifyComplianceGapReport(wrongDigest)).toBe(false)

    expect(() => buildComplianceGapReport({
      generatedAt: 'not-a-time',
      catalogue: vector.catalogue,
      profile: vector.sourceProfile,
    })).toThrow(/generatedAt/)
  })

  it('rejects duplicate profile control IDs', () => {
    const profile = structuredClone(vector.sourceProfile)
    profile.controls.push(structuredClone(profile.controls[0]))
    profile.readiness = platformRuntimeReadiness(profile)
    profile.profileHash = platformProfileHash(profile)
    expect(() => buildComplianceGapReport({
      generatedAt: vector.generatedAt,
      catalogue: vector.catalogue,
      profile,
    })).toThrow(/duplicate Platform Runtime Profile control ID/)

    const invalidTypeProfile = structuredClone(vector.sourceProfile)
    invalidTypeProfile.controls[0].type = 'unknown'
    invalidTypeProfile.readiness = platformRuntimeReadiness(invalidTypeProfile)
    invalidTypeProfile.profileHash = platformProfileHash(invalidTypeProfile)
    expect(() => buildComplianceGapReport({
      generatedAt: vector.generatedAt,
      catalogue: vector.catalogue,
      profile: invalidTypeProfile,
    })).toThrow(/unsupported Platform Runtime Profile control type/)
  })
})
