/** Image and PDF PII scanning, tagging, blocking, and fail-closed masking. */

import type { InterceptorContext } from '../../context.js'
import { ModalitySecurityError, PiiBlockedError } from '../../errors.js'
import type { PdfInput } from '../../request.js'
import type { GavioRequest } from '../../request.js'
import type { Interceptor } from '../base.js'
import { ScanContext } from './context.js'
import type { PiiScanner } from './scanner.js'
import { defaultScanners } from './scanners/index.js'

/** A normalized PII box. Page indexes are zero-based; coordinates are in [0, 1]. */
export interface ModalityRegion {
  pageIndex: number
  x: number
  y: number
  width: number
  height: number
  /** Required to associate direct detections with their mask regions. */
  entityType?: string
  /** Optional half-open offsets into `ModalityScanResult.text` for OCR word boxes. */
  textStart?: number
  textEnd?: number
}

export interface ModalityScanResult {
  /** OCR-extracted text (empty when none). Fed to the text PII scanners. */
  text: string
  /** Direct detections, one entity type entry per occurrence in mask mode. */
  entityTypes: string[]
  /** Normalized page-relative regions; text spans let the guard map OCR matches. */
  regions?: ModalityRegion[]
}

/** Detects PII in image bytes (F-SEC-09). */
export interface ModalityScanner {
  readonly name: string
  scan(image: Uint8Array): ModalityScanResult | Promise<ModalityScanResult>
}

/** Detects PII in a PDF and returns per-page coordinates for any detected text. */
export interface PdfModalityScanner {
  readonly name: string
  scanPdf(pdf: PdfInput): ModalityScanResult | Promise<ModalityScanResult>
}

/** Applies opaque redactions to a PDF using normalized regions from a scanner. */
export interface PdfMasker {
  mask(pdf: PdfInput, regions: ModalityRegion[]): Uint8Array | Promise<Uint8Array>
}

export type ModalityAction = 'tag' | 'block' | 'mask'

export interface ModalityGuardOptions {
  /** Image scanners run over each image (e.g. `ocrModalityScanner()`). */
  scanners?: ModalityScanner[]
  /** PDF scanners are required whenever `request.pdfs` is non-empty. */
  pdfScanners?: PdfModalityScanner[]
  /** Required for `onDetect: 'mask'`; PDF libraries remain application supplied. */
  pdfMasker?: PdfMasker
  /** Text PII scanners applied to OCR text (default: the tier-1 set). */
  textScanners?: PiiScanner[]
  /** `tag` records detections (default); `block` refuses; `mask` redacts PDF regions. */
  onDetect?: ModalityAction
}

/** Scan image and PDF inputs before provider dispatch (F-SEC-09/F-SEC-11). */
export function modalityGuard(options: ModalityGuardOptions): Interceptor {
  const scanners = options.scanners ?? []
  const pdfScanners = options.pdfScanners ?? []
  const onDetect = options.onDetect ?? 'tag'
  const textScanners = options.textScanners ?? defaultScanners()
  const pdfMasker = options.pdfMasker
  if (onDetect === 'mask' && pdfMasker === undefined) {
    throw new ModalitySecurityError("onDetect='mask' requires a PDF masker")
  }

  return {
    name: 'modality_guard',
    async before(request: GavioRequest, ctx: InterceptorContext): Promise<GavioRequest> {
      if (request.images.length === 0 && request.pdfs.length === 0) return request

      const found = new Set<string>()
      const imageFound = new Set<string>()
      const pdfFound = new Map<number, Set<string>>()
      const pdfRegions = new Map<number, ModalityRegion[]>()

      for (const image of request.images) {
        for (const scanner of scanners) {
          const result = await scanner.scan(image)
          const analysis = await analyze(result, textScanners)
          for (const type of analysis.types) {
            found.add(type)
            imageFound.add(type)
          }
        }
      }

      if (request.pdfs.length > 0 && pdfScanners.length === 0) {
        throw new ModalitySecurityError('PDF input cannot be scanned: no PDF scanner is configured')
      }

      for (const [pdfIndex, pdf] of request.pdfs.entries()) {
        const docTypes = pdfFound.get(pdfIndex) ?? new Set<string>()
        const docRegions = pdfRegions.get(pdfIndex) ?? []
        for (const scanner of pdfScanners) {
          const result = await scanner.scanPdf(pdf)
          if (onDetect === 'mask') validateRegions(result)
          const analysis = await analyze(result, textScanners)
          if (onDetect === 'mask' && analysis.uncovered.size > 0) {
            throw new ModalitySecurityError(
              `PII detections lack complete mask regions for: ${[...analysis.uncovered].sort().join(', ')}`,
            )
          }
          for (const type of analysis.types) {
            found.add(type)
            docTypes.add(type)
          }
          docRegions.push(...analysis.regions)
        }
        pdfFound.set(pdfIndex, docTypes)
        pdfRegions.set(pdfIndex, deduplicateRegions(docRegions))
      }

      if (found.size > 0) ctx.recordPii([...found])
      if (onDetect === 'block' && found.size > 0) {
        throw new PiiBlockedError([...found].sort())
      }
      if (onDetect !== 'mask' || found.size === 0) return request

      if (imageFound.size > 0) {
        throw new ModalitySecurityError('image PII was detected but this guard has no image masker')
      }

      const masked = [...request.pdfs]
      for (const [pdfIndex, types] of pdfFound) {
        if (types.size === 0) continue
        const regions = (pdfRegions.get(pdfIndex) ?? []).filter(
          (region) => region.entityType !== undefined && types.has(region.entityType),
        )
        const coveredTypes = new Set(regions.map((region) => region.entityType!))
        const missing = [...types].filter((type) => !coveredTypes.has(type))
        if (missing.length > 0) {
          throw new ModalitySecurityError(
            `PII detections lack valid mask regions for: ${missing.sort().join(', ')}`,
          )
        }
        try {
          const bytes = await pdfMasker!.mask(request.pdfs[pdfIndex]!, regions)
          if (!(bytes instanceof Uint8Array) || bytes.length === 0 || equalBytes(bytes, request.pdfs[pdfIndex]!.content)) {
            throw new ModalitySecurityError('PDF masker returned empty or unchanged bytes')
          }
          masked[pdfIndex] = { content: bytes.slice() }
        } catch (error) {
          if (error instanceof ModalitySecurityError) throw error
          throw new ModalitySecurityError('PDF masking failed before provider dispatch')
        }
      }
      return request.copyWithPdfs(masked)
    },
  }
}

async function analyze(
  result: ModalityScanResult,
  textScanners: PiiScanner[],
): Promise<{ types: Set<string>; regions: ModalityRegion[]; uncovered: Set<string> }> {
  const directTypes = result.entityTypes.map((entityType) => entityType.trim())
  const found = new Set(directTypes)
  const uncovered = new Set<string>()
  const regions: ModalityRegion[] = []
  for (const region of result.regions ?? []) {
    if (region.entityType?.trim()) {
      const entityType = region.entityType.trim()
      found.add(entityType)
      regions.push({ ...region, entityType })
    }
  }
  const directCounts = new Map<string, number>()
  const regionCounts = new Map<string, number>()
  for (const entityType of directTypes) {
    directCounts.set(entityType, (directCounts.get(entityType) ?? 0) + 1)
  }
  for (const region of regions) {
    if (region.entityType !== undefined) {
      regionCounts.set(region.entityType, (regionCounts.get(region.entityType) ?? 0) + 1)
    }
  }
  for (const [entityType, count] of directCounts) {
    if ((regionCounts.get(entityType) ?? 0) < count) uncovered.add(entityType)
  }
  if (!result.text) return { types: found, regions, uncovered }
  for (const scanner of textScanners) {
    const matches = await scanner.scan(result.text, new ScanContext())
    if (matches.length === 0) continue
    found.add(scanner.entityType)
    for (const match of matches) {
      const matchingRegions: ModalityRegion[] = []
      for (const region of result.regions ?? []) {
        if (
          region.textStart !== undefined && region.textEnd !== undefined &&
          region.textStart < match.end && region.textEnd > match.start
        ) {
          matchingRegions.push(region)
          regions.push({ ...region, entityType: scanner.entityType })
        }
      }
      if (!hasCompleteTextCoverage(result.text, match.start, match.end, matchingRegions)) {
        uncovered.add(scanner.entityType)
      }
    }
  }
  return { types: found, regions, uncovered }
}

function hasCompleteTextCoverage(
  text: string,
  start: number,
  end: number,
  regions: ModalityRegion[],
): boolean {
  for (let offset = start; offset < end; offset++) {
    if (/\s/u.test(text[offset] ?? '')) continue
    if (!regions.some(
      (region) => region.textStart !== undefined && region.textEnd !== undefined &&
        region.textStart <= offset && region.textEnd > offset,
    )) {
      return false
    }
  }
  return true
}

function validateRegions(result: ModalityScanResult): void {
  if (result.entityTypes.some((entityType) => !entityType.trim())) {
    throw new ModalitySecurityError('PDF scanner returned an invalid direct entity type')
  }
  for (const region of result.regions ?? []) {
    const values = [region.x, region.y, region.width, region.height]
    if (
      !Number.isInteger(region.pageIndex) || region.pageIndex < 0 ||
      values.some((value) => !Number.isFinite(value)) ||
      region.x < 0 || region.y < 0 || region.width <= 0 || region.height <= 0 ||
      region.x + region.width > 1 || region.y + region.height > 1 ||
      ((region.textStart === undefined) !== (region.textEnd === undefined)) ||
      (region.textStart !== undefined &&
        (!Number.isInteger(region.textStart) || !Number.isInteger(region.textEnd) ||
          region.textStart < 0 || region.textEnd! <= region.textStart || region.textEnd! > result.text.length))
    ) {
      throw new ModalitySecurityError('PDF scanner returned an invalid normalized region')
    }
    if (region.entityType !== undefined && !region.entityType.trim()) {
      throw new ModalitySecurityError('PDF scanner returned an invalid region entity type')
    }
  }
}

function deduplicateRegions(regions: ModalityRegion[]): ModalityRegion[] {
  const seen = new Set<string>()
  return regions.filter((region) => {
    const key = [region.pageIndex, region.x, region.y, region.width, region.height, region.entityType].join('|')
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
}

function equalBytes(left: Uint8Array, right: Uint8Array): boolean {
  return left.length === right.length && left.every((value, index) => value === right[index])
}

/** Reference OCR scanner backed by the optional `tesseract.js` dependency. */
export function ocrModalityScanner(options: { lang?: string } = {}): ModalityScanner {
  const lang = options.lang ?? 'eng'
  return {
    name: 'ocr',
    async scan(image: Uint8Array): Promise<ModalityScanResult> {
      const spec = 'tesseract.js'
      let mod: { recognize(img: unknown, lang: string): Promise<{ data?: { text?: string } }> }
      try {
        mod = await import(spec)
      } catch {
        throw new Error(
          "ocrModalityScanner requires the optional 'tesseract.js' dependency — " +
            'install it to enable image OCR',
        )
      }
      const result = await mod.recognize(image, lang)
      return { text: result.data?.text ?? '', entityTypes: [] }
    },
  }
}
