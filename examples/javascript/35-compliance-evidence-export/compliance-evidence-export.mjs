import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import {
  buildComplianceEvidenceExport,
  verifyComplianceEvidenceExport,
} from 'gavio/interceptors/pii'

const catalogueUrl = new URL('../../../test-vectors/compliance/control-catalogue.json', import.meta.url)
const trustUrl = new URL('../../../test-vectors/trust/residency-period-report.json', import.meta.url)
const vectorUrl = new URL('../../../test-vectors/compliance/evidence-export.json', import.meta.url)
const catalogue = JSON.parse(readFileSync(fileURLToPath(catalogueUrl), 'utf8'))
const sourceTrustBundle = JSON.parse(readFileSync(fileURLToPath(trustUrl), 'utf8'))
const vector = JSON.parse(readFileSync(fileURLToPath(vectorUrl), 'utf8'))
const period = sourceTrustBundle.evidence.residencyPeriod
const exportDocument = buildComplianceEvidenceExport({
  framework: 'GDPR',
  periodStart: period.periodStart,
  periodEnd: period.periodEnd,
  generatedAt: '2026-07-13T00:00:00Z',
  catalogue,
  sourceTrustBundle,
})

if (!verifyComplianceEvidenceExport(exportDocument)) {
  throw new Error('compliance evidence export verification failed')
}
if (exportDocument.integrity.value !== vector.integrity.value) {
  throw new Error('generated export differs from the shared cross-SDK vector')
}

console.log(`verified ${exportDocument.framework} ${exportDocument.periodStart}/${exportDocument.periodEnd}`)
console.log(`controls: ${exportDocument.controls.length}`)
console.log(`integrity: sha256:${exportDocument.integrity.value}`)
