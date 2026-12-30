/** Incremental PII judge for streamed provider output (F-REL-10). */

import { PiiBlockedError } from '../../errors.js'
import type { InterceptorContext } from '../../context.js'
import type { GavioResponse } from '../../response.js'
import type { StreamDecision, StreamJudgeContext, StreamingInterceptor } from '../base.js'
import { ScanContext } from './context.js'
import { resolveOverlaps } from './guard.js'
import { matchLength, type PiiMatch } from './match.js'
import type { PiiScanner } from './scanner.js'
import { scannerTier } from './scanner.js'
import { ibanScanner } from './scanners/iban.js'

export interface PiiStreamJudgeOptions {
  /** Scanners to use. The default scans checksum-valid IBANs. */
  scanners?: PiiScanner[]
  /** Maximum candidate span in characters, including permitted separators. */
  maxCandidateLength?: number
  language?: string
  locale?: string
}

interface JudgeState {
  pending: string
  inputLength: number
  seenMatches: Set<string>
  detectedTypes: string[]
  firstChunkIndex: number | null
  scanContext: ScanContext
}

interface StoredDecision {
  action: 'block' | 'would_block'
  entityTypes: string[]
  detectedTypes: string[]
  chunkIndex: number
}

/**
 * Scan provider output incrementally and stop before a detected PII value.
 *
 * The judge retains a rolling suffix so a value split across provider chunks
 * cannot escape detection. With the default IBAN scanner, 64 characters cover
 * the longest accepted candidate including optional spaces.
 */
class PiiStreamJudge implements StreamingInterceptor {
  readonly name = 'pii_stream_judge'
  readonly dryRunSafe = true

  private readonly scanners: PiiScanner[]
  private readonly maxCandidateLength: number
  private readonly language: string
  private readonly locale: string

  constructor(options: PiiStreamJudgeOptions = {}) {
    this.scanners = options.scanners ?? [ibanScanner()]
    if (options.scanners !== undefined && options.maxCandidateLength === undefined) {
      throw new RangeError('maxCandidateLength is required when custom scanners are supplied')
    }
    this.maxCandidateLength = options.maxCandidateLength ?? 64
    if (!Number.isInteger(this.maxCandidateLength) || this.maxCandidateLength < 1) {
      throw new RangeError('maxCandidateLength must be a positive integer')
    }
    this.language = options.language ?? 'en'
    this.locale = options.locale ?? 'NL'
  }

  async onStreamChunk(
    chunk: string,
    stream: StreamJudgeContext,
    ctx: InterceptorContext,
  ): Promise<StreamDecision> {
    const stateKey = this.name
    const state = (stream.state[stateKey] as JudgeState | undefined) ?? {
      pending: '',
      inputLength: 0,
      seenMatches: new Set<string>(),
      detectedTypes: [],
      firstChunkIndex: null,
      scanContext: new ScanContext(this.language, this.locale),
    }
    stream.state[stateKey] = state
    const candidate = state.pending + chunk
    const baseOffset = state.inputLength - state.pending.length
    state.inputLength += chunk.length
    const matches = await this.scan(candidate, state.scanContext)
    const newMatches = matches.filter((match) => {
      const key = `${match.entityType}:${baseOffset + match.start}:${matchLength(match)}`
      if (state.seenMatches.has(key)) return false
      state.seenMatches.add(key)
      return true
    })

    if (newMatches.length > 0) {
      state.detectedTypes.push(...newMatches.map((match) => match.entityType))
      state.firstChunkIndex ??= stream.chunkIndex
      ctx.state[`${this.name}:decision`] = {
        action: ctx.dryRun ? 'would_block' : 'block',
        entityTypes: [...new Set(state.detectedTypes)],
        detectedTypes: [...state.detectedTypes],
        chunkIndex: state.firstChunkIndex,
      } satisfies StoredDecision
      ctx.recordPii(newMatches.map((match) => match.entityType))
      ctx.guardrailOutcome = ctx.dryRun ? 'warn' : 'FAIL'
      if (!ctx.dryRun) {
        state.pending = ''
        const firstMatch = newMatches[0]!
        const entityTypes = [...new Set(newMatches.map((match) => match.entityType))]
        return {
          text: candidate.slice(0, firstMatch.start),
          stop: true,
          error: new PiiBlockedError(entityTypes),
        }
      }
    }

    if (stream.final) {
      state.pending = ''
      return { text: candidate }
    }

    const safeEnd = Math.max(0, candidate.length - this.maxCandidateLength)
    state.pending = candidate.slice(safeEnd)
    return { text: candidate.slice(0, safeEnd) }
  }

  async after(response: GavioResponse, ctx: InterceptorContext): Promise<GavioResponse> {
    if (ctx.state['gavio:streaming'] !== true) return response
    const stored = readStoredDecision(ctx.state[`${this.name}:decision`])
    const matches = await this.scan(response.content, new ScanContext(this.language, this.locale))
    const finalTypes = matches.map((match) => match.entityType)
    const detectedTypes = mergeDetectedTypes(stored?.detectedTypes ?? [], finalTypes)

    if (detectedTypes.length === 0) return response
    const additionalTypes = detectedTypes.slice(stored?.detectedTypes.length ?? 0)
    if (additionalTypes.length > 0) ctx.recordPii(additionalTypes)
    ctx.guardrailOutcome = ctx.dryRun ? 'warn' : 'FAIL'
    const finalDecision = {
      action: ctx.dryRun ? 'would_block' : 'block',
      entityTypes: [...new Set(finalTypes)],
      stage: 'final',
    }
    ctx.inspect(
      this.name,
      stored === undefined ? finalDecision : { stream: stored, final: finalDecision },
    )
    if (matches.length === 0 || ctx.dryRun) return response
    throw new PiiBlockedError([...new Set(finalTypes)])
  }

  private async scan(text: string, context: ScanContext): Promise<PiiMatch[]> {
    const raw: PiiMatch[] = []
    for (const scanner of [...this.scanners].sort((a, b) => scannerTier(a) - scannerTier(b))) {
      for (const match of await scanner.scan(text, context)) raw.push(match)
    }
    return resolveOverlaps(raw)
  }
}

function readStoredDecision(value: unknown): StoredDecision | undefined {
  if (typeof value !== 'object' || value === null) return undefined
  const candidate = value as Partial<StoredDecision>
  if (
    (candidate.action !== 'block' && candidate.action !== 'would_block') ||
    !Array.isArray(candidate.entityTypes) ||
    !Array.isArray(candidate.detectedTypes) ||
    typeof candidate.chunkIndex !== 'number'
  ) {
    return undefined
  }
  return candidate as StoredDecision
}

function mergeDetectedTypes(providerTypes: string[], finalTypes: string[]): string[] {
  const merged = [...providerTypes]
  const counts = new Map<string, number>()
  for (const type of merged) counts.set(type, (counts.get(type) ?? 0) + 1)
  const finalCounts = new Map<string, number>()
  for (const type of finalTypes) finalCounts.set(type, (finalCounts.get(type) ?? 0) + 1)
  for (const [type, finalCount] of finalCounts) {
    while ((counts.get(type) ?? 0) < finalCount) {
      merged.push(type)
      counts.set(type, (counts.get(type) ?? 0) + 1)
    }
  }
  return merged
}

/** Build a stream-safe PII judge. Its default policy blocks checksum-valid IBANs. */
export function piiStreamJudge(options: PiiStreamJudgeOptions = {}): StreamingInterceptor {
  return new PiiStreamJudge(options)
}
