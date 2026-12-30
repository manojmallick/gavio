import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { Gateway } from '../../src/gateway.js'
import {
  modalityGuard,
  type ModalityRegion,
  type ModalityScanner,
  type PdfMasker,
  type PdfModalityScanner,
} from '../../src/interceptors/pii/index.js'
import { auditInterceptor } from '../../src/interceptors/audit/index.js'
import { ConfigurationError, ModalitySecurityError, PiiBlockedError } from '../../src/errors.js'
import { mockProvider } from '../../src/providers/mock.js'
import type { GavioRequest } from '../../src/request.js'
import type { GavioResponse } from '../../src/response.js'
import type { ProviderAdapter } from '../../src/providers/base.js'
import type { AuditSink } from '../../src/interceptors/audit/sink.js'

const IMG = new Uint8Array([1, 2, 3])
const noopSink: AuditSink = { async write() {} }

function stub(text: string, entityTypes: string[] = []): ModalityScanner {
  return { name: 'stub', scan: () => ({ text, entityTypes }) }
}

function gw(scanner: ModalityScanner, onDetect?: 'tag' | 'block') {
  return new Gateway({ model: 'mock' })
    .withAdapter(mockProvider({ response: 'ok' }))
    .use(auditInterceptor({ sink: noopSink }))
    .use(modalityGuard({ scanners: [scanner], onDetect }))
}

async function detect(scanner: ModalityScanner): Promise<string[]> {
  const res = await gw(scanner).complete({ messages: [{ role: 'user', content: 'q' }], images: [IMG] })
  return [...(res.audit?.piiEntityTypes ?? [])].sort()
}

describe('modalityGuard (F-SEC-09)', () => {
  it('records OCR-extracted text PII in the audit record', async () => {
    expect(await detect(stub('contact jan.devries@example.com'))).toEqual(['EMAIL'])
  })

  it('records direct detections such as FACE', async () => {
    expect(await detect(stub('', ['FACE']))).toEqual(['FACE'])
  })

  it('unions OCR text PII with direct detections', async () => {
    expect(await detect(stub('mail a@b.com', ['FACE']))).toEqual(['EMAIL', 'FACE'])
  })

  it('records nothing for a clean image', async () => {
    expect(await detect(stub('a sunset over the mountains'))).toEqual([])
  })

  it('is a no-op when the request carries no images', async () => {
    const res = await gw(stub('', ['FACE'])).complete({ messages: [{ role: 'user', content: 'q' }] })
    expect(res.audit?.piiEntityTypes ?? []).toEqual([])
  })

  it('blocks with PiiBlockedError when onDetect=block and PII is found', async () => {
    const g = gw(stub('', ['FACE']), 'block')
    await expect(
      g.complete({ messages: [{ role: 'user', content: 'q' }], images: [IMG] }),
    ).rejects.toBeInstanceOf(PiiBlockedError)
  })
})

describe('shared test-vectors — pii/image-detection.json', () => {
  const url = new URL('../../../../test-vectors/pii/image-detection.json', import.meta.url)
  const vectors = JSON.parse(readFileSync(fileURLToPath(url), 'utf8')) as {
    cases: Array<{ id: string; ocrText: string; entityTypes: string[]; expectedTypes: string[] }>
  }
  for (const c of vectors.cases) {
    it(`${c.id}`, async () => {
      expect(await detect(stub(c.ocrText, c.entityTypes))).toEqual(c.expectedTypes)
    })
  }
})

describe('PDF modality masking (F-SEC-11)', () => {
  type PdfCase = {
    id: string
    inputBytesHex: string
    ocrText: string
    entityTypes: string[]
    regions: ModalityRegion[]
    expectedTypes: string[]
    expectedRegions: Array<Omit<ModalityRegion, 'textStart' | 'textEnd'>>
    maskedBytesHex: string | null
  }
  const url = new URL('../../../../test-vectors/pii/pdf-region-masking.json', import.meta.url)
  const cases = (JSON.parse(readFileSync(fileURLToPath(url), 'utf8')) as { cases: PdfCase[] }).cases

  function fromHex(hex: string): Uint8Array {
    return Uint8Array.from(hex.match(/../g) ?? [], (byte) => Number.parseInt(byte, 16))
  }

  class CapturingAdapter implements ProviderAdapter {
    readonly providerName = 'mock'
    readonly supportsPdfs = true
    readonly delegate = mockProvider({ response: 'ok' })
    received: Uint8Array[] = []

    async complete(request: GavioRequest): Promise<GavioResponse> {
      this.received = request.pdfs.map((pdf) => pdf.content)
      return this.delegate.complete(request)
    }

    healthCheck(): Promise<boolean> {
      return this.delegate.healthCheck()
    }
  }

  for (const c of cases) {
    it(`masks only detected PII regions for ${c.id}`, async () => {
      const scanner: PdfModalityScanner = {
        name: 'vector-pdf',
        scanPdf: () => ({ text: c.ocrText, entityTypes: c.entityTypes, regions: c.regions }),
      }
      let seenRegions: ModalityRegion[] = []
      const masker: PdfMasker = {
        mask: (_pdf, regions) => {
          seenRegions = regions
          return c.maskedBytesHex === null ? fromHex(c.inputBytesHex) : fromHex(c.maskedBytesHex)
        },
      }
      const adapter = new CapturingAdapter()
      const g = new Gateway({ model: 'mock' })
        .withAdapter(adapter)
        .use(modalityGuard({ scanners: [], pdfScanners: [scanner], pdfMasker: masker, onDetect: 'mask' }))
      await g.complete({ messages: [{ role: 'user', content: 'summarize the document' }], pdfs: [{ content: fromHex(c.inputBytesHex) }] })
      expect(adapter.received).toHaveLength(1)
      expect([...adapter.received[0]!]).toEqual([...fromHex(c.maskedBytesHex ?? c.inputBytesHex)])
      expect(seenRegions.map((region) => ({
        pageIndex: region.pageIndex, x: region.x, y: region.y, width: region.width,
        height: region.height, entityType: region.entityType,
      }))).toEqual(c.expectedRegions)
      if (c.expectedTypes.length === 0) expect(seenRegions).toEqual([])
    })
  }

  it('fails closed when no PDF scanner is configured or a masker is omitted', async () => {
    expect(() => modalityGuard({ onDetect: 'mask' })).toThrow(ModalitySecurityError)
    const adapter = new CapturingAdapter()
    const g = new Gateway({ model: 'mock' }).withAdapter(adapter).use(modalityGuard({ scanners: [] }))
    await expect(g.complete({ messages: [{ role: 'user', content: 'q' }], pdfs: [{ content: fromHex(cases[0]!.inputBytesHex) }] }))
      .rejects.toBeInstanceOf(ModalitySecurityError)
    expect(adapter.received).toEqual([])
  })

  it('fails closed for invalid regions, missing PII regions, unchanged masking, and unsupported adapters', async () => {
    const source = fromHex(cases[0]!.inputBytesHex)
    const baseScanner = (regions: ModalityRegion[]): PdfModalityScanner => ({
      name: 'bad-vector',
      scanPdf: () => ({ text: 'contact alice@example.test', entityTypes: [], regions }),
    })
    const masker: PdfMasker = { mask: () => fromHex(cases[0]!.maskedBytesHex!) }
    const validRegion: ModalityRegion = {
      pageIndex: 0, x: 0.1, y: 0.2, width: 0.3, height: 0.04, textStart: 8, textEnd: 26,
    }
    const invalidRegion = { ...validRegion, x: 1.2 }

    for (const [scanner, activeMasker] of [
      [baseScanner([invalidRegion]), masker],
      [baseScanner([]), masker],
      [baseScanner([{ ...validRegion, textStart: 8, textEnd: 26 }]), { mask: () => source }],
    ] as Array<[PdfModalityScanner, PdfMasker]>) {
      const adapter = new CapturingAdapter()
      const g = new Gateway({ model: 'mock' }).withAdapter(adapter).use(modalityGuard({
        scanners: [], pdfScanners: [scanner], pdfMasker: activeMasker, onDetect: 'mask',
      }))
      await expect(g.complete({ messages: [{ role: 'user', content: 'q' }], pdfs: [{ content: source }] }))
        .rejects.toBeInstanceOf(ModalitySecurityError)
      expect(adapter.received).toEqual([])
    }

    const unsupported = mockProvider({ response: 'ok' })
    const unsupportedGateway = new Gateway({ model: 'mock' }).withAdapter(unsupported)
    await expect(unsupportedGateway.complete({
      messages: [{ role: 'user', content: 'q' }], pdfs: [{ content: source }],
    })).rejects.toBeInstanceOf(ConfigurationError)
  })

  it('fails closed when image PII is detected in PDF-only mask mode', async () => {
    const adapter = new CapturingAdapter()
    const g = new Gateway({ model: 'mock' }).withAdapter(adapter).use(modalityGuard({
      scanners: [stub('', ['EMAIL'])],
      pdfMasker: { mask: () => new Uint8Array([9]) },
      onDetect: 'mask',
    }))
    await expect(g.complete({ messages: [{ role: 'user', content: 'q' }], images: [IMG] }))
      .rejects.toBeInstanceOf(ModalitySecurityError)
    expect(adapter.received).toEqual([])
  })

  const incompleteUrl = new URL(
    '../../../../test-vectors/pii/pdf-incomplete-region-coverage.json',
    import.meta.url,
  )
  const incompleteCases = JSON.parse(readFileSync(fileURLToPath(incompleteUrl), 'utf8')) as {
    cases: Array<{
      id: string
      inputBytesHex: string
      ocrText: string
      entityTypes: string[]
      regions: ModalityRegion[]
    }>
  }
  for (const c of incompleteCases.cases) {
    it(`fails before masking or dispatch when ${c.id}`, async () => {
      const source = fromHex(c.inputBytesHex)
      const adapter = new CapturingAdapter()
      let maskCalls = 0
      const g = new Gateway({ model: 'mock' }).withAdapter(adapter).use(modalityGuard({
        scanners: [],
        pdfScanners: [{
          name: 'incomplete-vector',
          scanPdf: () => ({ text: c.ocrText, entityTypes: c.entityTypes, regions: c.regions }),
        }],
        pdfMasker: {
          mask: () => {
            maskCalls += 1
            return new Uint8Array([9])
          },
        },
        onDetect: 'mask',
      }))
      await expect(g.complete({
        messages: [{ role: 'user', content: 'q' }],
        pdfs: [{ content: source }],
      })).rejects.toBeInstanceOf(ModalitySecurityError)
      expect(maskCalls).toBe(0)
      expect(adapter.received).toEqual([])
    })
  }
})
