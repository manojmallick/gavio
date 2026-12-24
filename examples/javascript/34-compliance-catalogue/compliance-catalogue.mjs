import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { complianceCatalogueDigest, verifyComplianceCatalogue } from 'gavio/interceptors/pii'

const vectorUrl = new URL('../../../test-vectors/compliance/control-catalogue.json', import.meta.url)
const catalogue = JSON.parse(readFileSync(fileURLToPath(vectorUrl), 'utf8'))
if (!verifyComplianceCatalogue(catalogue)) throw new Error('EU compliance catalogue verification failed')

console.log(`verified ${catalogue.catalogueId} ${catalogue.version}`)
console.log(`mappings: ${catalogue.controls.length}`)
console.log(`integrity: sha256:${complianceCatalogueDigest(catalogue)}`)
