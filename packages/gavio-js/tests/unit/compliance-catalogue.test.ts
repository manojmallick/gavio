import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import {
  complianceCatalogueDigest,
  verifyComplianceCatalogue,
} from '../../src/interceptors/pii/index.js'

const vectorUrl = new URL('../../../../test-vectors/compliance/control-catalogue.json', import.meta.url)
const catalogue = JSON.parse(readFileSync(fileURLToPath(vectorUrl), 'utf8')) as Record<string, any>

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
