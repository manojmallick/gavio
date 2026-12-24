import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import {
  buildDoraProviderRegisterExport,
  verifyDoraProviderRegister,
  verifyDoraProviderRegisterExport,
} from 'gavio/interceptors/pii'

const rootUrl = new URL('../../../', import.meta.url)
const readJson = (relativePath) => JSON.parse(readFileSync(fileURLToPath(new URL(relativePath, rootUrl)), 'utf8'))
const register = readJson('test-vectors/compliance/provider-register.json')
const events = readFileSync(fileURLToPath(new URL('test-vectors/compliance/provider-call-events.jsonl', rootUrl)), 'utf8')
  .trim().split('\n').map((line) => JSON.parse(line))
const expected = readJson('test-vectors/compliance/provider-register-export.json')

if (!verifyDoraProviderRegister(register)) throw new Error('DORA provider register verification failed')
const exportValue = buildDoraProviderRegisterExport({
  generatedAt: expected.generatedAt,
  providerRegister: register,
  events,
})
if (!verifyDoraProviderRegisterExport(exportValue) || JSON.stringify(exportValue) !== JSON.stringify(expected)) {
  throw new Error('DORA provider register export differs from the shared cross-SDK vector')
}
console.log(`observed providers: ${exportValue.providers.length}`)
console.log(`provider calls: ${exportValue.routeEvidence.length}`)
console.log(`integrity: sha256:${exportValue.integrity.value}`)
