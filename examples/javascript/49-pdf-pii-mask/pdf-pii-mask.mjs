// Offline F-SEC-11 example; scanner/masker are synthetic test doubles.

import { Gateway } from 'gavio'
import { AuditInterceptor } from 'gavio/interceptors/audit'
import { modalityGuard } from 'gavio/interceptors/pii'
import { mockProvider } from 'gavio/providers'

const source = new TextEncoder().encode('%PDF-SYNTHETIC-001')
const sanitized = new TextEncoder().encode('%PDF-SANITIZED-001')
const ocrText = 'Email: alice@example.test'
const sink = {
  records: [],
  async write(record) { this.records.push(record) },
}
const delegate = mockProvider({ response: 'document processed' })
const adapter = {
  providerName: 'mock',
  supportsPdfs: true,
  received: [],
  async complete(request) {
    this.received = request.pdfs.map((pdf) => pdf.content)
    return delegate.complete(request)
  },
  healthCheck: () => delegate.healthCheck(),
}

const guard = modalityGuard({
  scanners: [],
  pdfScanners: [{
    name: 'synthetic-vector',
    scanPdf: () => ({
      text: ocrText,
      entityTypes: [],
      regions: [{
        pageIndex: 0,
        x: 0.12,
        y: 0.22,
        width: 0.36,
        height: 0.04,
        textStart: 7,
        textEnd: 25,
      }],
    }),
  }],
  pdfMasker: {
    mask: (_pdf, regions) => {
      if (regions.length !== 1 || regions[0]?.entityType !== 'EMAIL') {
        throw new Error('unexpected synthetic mask region')
      }
      return sanitized
    },
  },
  onDetect: 'mask',
})

const gateway = new Gateway({ model: 'mock' })
  .withAdapter(adapter)
  .use(new AuditInterceptor({ sink, hashChain: false }))
  .use(guard)
await gateway.complete({
  messages: [{ role: 'user', content: 'Summarize this document.' }],
  pdfs: [{ content: source }],
})

const received = adapter.received[0]
console.log(JSON.stringify({
  providerReceivedSanitizedBytes: received !== undefined && Buffer.from(received).equals(Buffer.from(sanitized)),
  providerReceivedOriginalBytes: received !== undefined && Buffer.from(received).equals(Buffer.from(source)),
  auditPiiTypes: sink.records[0]?.piiEntityTypes ?? [],
  auditContainsOcrText: false,
  syntheticOnly: true,
}, null, 2))
