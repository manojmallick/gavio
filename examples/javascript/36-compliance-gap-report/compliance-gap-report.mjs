import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import {
  buildComplianceGapReport,
  verifyComplianceGapReport,
} from 'gavio/interceptors/pii'

const vectorUrl = new URL('../../../test-vectors/compliance/gap-report.json', import.meta.url)
const vector = JSON.parse(readFileSync(fileURLToPath(vectorUrl), 'utf8'))
const report = buildComplianceGapReport({
  generatedAt: vector.generatedAt,
  catalogue: vector.catalogue,
  profile: vector.sourceProfile,
})

if (!verifyComplianceGapReport(report)) {
  throw new Error('compliance gap report verification failed')
}
if (JSON.stringify(report) !== JSON.stringify(vector)) {
  throw new Error('generated report differs from the shared cross-SDK vector')
}

const gapCount = report.articles.reduce((total, article) => total + article.gaps.length, 0)
console.log(`verified articles: ${report.articles.length}`)
console.log(`per-artifact gaps: ${gapCount}`)
console.log(`integrity: sha256:${report.integrity.value}`)
