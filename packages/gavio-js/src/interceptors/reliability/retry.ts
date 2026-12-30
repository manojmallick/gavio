/** retryInterceptor (F-REL-01) — exponential backoff with jitter. */

import { randomBytes } from 'node:crypto'
import type { InterceptorContext } from '../../context.js'
import { ProviderCancelledError } from '../../errors.js'
import {
  ProviderUnavailableError,
  RateLimitError,
  ServerError,
  TimeoutError,
} from '../../errors.js'
import type { GavioRequest } from '../../request.js'
import type { GavioResponse } from '../../response.js'
import type { Executor, ExecutorPolicy } from '../base.js'

/** Default predicate: retry transient provider errors. */
function defaultRetryable(error: unknown): boolean {
  return (
    error instanceof RateLimitError ||
    error instanceof TimeoutError ||
    error instanceof ServerError ||
    error instanceof ProviderUnavailableError
  )
}

export interface RetryInterceptorOptions {
  maxAttempts?: number
  baseDelayMs?: number
  maxDelayMs?: number
  /** Maximum provider-directed delay accepted for automatic retry and cooldown. */
  maxProviderDelayMs?: number
  jitter?: boolean
  retryOn?: (error: unknown) => boolean
  /** Isolate provider quota pools when one gateway instance uses multiple credentials. */
  scopeKey?: (request: GavioRequest) => string
  /** Override sleeping and the monotonic clock (useful for deterministic tests). */
  sleep?: (ms: number, signal?: AbortSignal | null) => Promise<void>
  now?: () => number
}

const defaultSleep = (ms: number, signal?: AbortSignal | null): Promise<void> =>
  new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new ProviderCancelledError(false))
      return
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort)
      resolve()
    }, Math.max(0, ms))
    const onAbort = (): void => {
      clearTimeout(timer)
      reject(new ProviderCancelledError(false))
    }
    signal?.addEventListener('abort', onAbort, { once: true })
  })

class RetryInterceptor implements ExecutorPolicy {
  readonly name = 'retry'
  readonly isExecutorPolicy = true as const
  readonly dryRunSafe = true

  private readonly maxAttempts: number
  private readonly baseDelayMs: number
  private readonly maxDelayMs: number
  private readonly maxProviderDelayMs: number
  private readonly jitter: boolean
  private readonly retryOn: (error: unknown) => boolean
  private readonly scopeKey: (request: GavioRequest) => string
  private readonly sleep: (ms: number, signal?: AbortSignal | null) => Promise<void>
  private readonly now: () => number
  private readonly cooldowns = new Map<string, {
    cooldownUntil: number
    nextPermitAt: number
    spacingMs: number
    expiresAt: number
  }>()

  constructor(options: RetryInterceptorOptions = {}) {
    const maxAttempts = options.maxAttempts ?? 3
    if (maxAttempts < 1) throw new Error('maxAttempts must be >= 1')
    this.maxAttempts = maxAttempts
    this.baseDelayMs = options.baseDelayMs ?? 500
    this.maxDelayMs = options.maxDelayMs ?? 10_000
    this.maxProviderDelayMs = options.maxProviderDelayMs ?? 60_000
    if (!Number.isSafeInteger(this.maxProviderDelayMs) || this.maxProviderDelayMs < 0 || this.maxProviderDelayMs > 86_400_000) {
      throw new Error('maxProviderDelayMs must be an integer between 0 and 86400000')
    }
    this.jitter = options.jitter ?? true
    this.retryOn = options.retryOn ?? defaultRetryable
    this.sleep = options.sleep ?? defaultSleep
    this.scopeKey = options.scopeKey ?? ((request) => `${request.provider}:${request.model}`)
    this.now = options.now ?? (() => performance.now())
  }

  async around(
    request: GavioRequest,
    ctx: InterceptorContext,
    callNext: Executor,
  ): Promise<GavioResponse> {
    ctx.markFired(this.name)
    const scope = this.scopeKey(request)
    let lastError: unknown
    for (let attempt = 1; attempt <= this.maxAttempts; attempt++) {
      const cooldownMs = this.reserveCooldownMs(scope)
      if (cooldownMs > 0) await this.wait(cooldownMs, request.signal)
      try {
        return await callNext(request)
      } catch (error) {
        const providerDelayMs = error instanceof RateLimitError ? error.retryAfterMs : null
        if (providerDelayMs !== null) this.extendCooldown(scope, providerDelayMs)
        if (!this.retryOn(error)) throw error
        lastError = error
        if (attempt >= this.maxAttempts) {
          ctx.recordRetryCause({ ...retryErrorDetails(error, attempt), retrying: false })
          break
        }
        if (providerDelayMs !== null && providerDelayMs > this.maxProviderDelayMs) {
          ctx.recordRetryCause({ ...retryErrorDetails(error, attempt), retrying: false })
          throw error
        }
        ctx.retryCount += 1
        const delayMs = providerDelayMs === null ? this.delayMs(attempt) : providerDelayMs
        ctx.recordRetryCause({ ...retryErrorDetails(error, attempt), retrying: true, delayMs })
        if (providerDelayMs === null) await this.wait(delayMs, request.signal)
      }
    }
    throw lastError
  }

  private delayMs(attempt: number): number {
    // Exponential: base * 2^(attempt-1), capped, with optional full jitter.
    const raw = this.baseDelayMs * 2 ** (attempt - 1)
    let capped = Math.min(raw, this.maxDelayMs)
    if (this.jitter) {
      // full jitter in [0, capped] using crypto bytes (no global RNG state)
      const frac = randomBytes(2).readUInt16BE(0) / 0xffff
      capped *= frac
    }
    return capped
  }

  private reserveCooldownMs(scope: string): number {
    const state = this.cooldowns.get(scope)
    if (state === undefined) return 0
    const now = this.now()
    if (now >= state.expiresAt) {
      this.cooldowns.delete(scope)
      return 0
    }
    const permitAt = Math.max(now, state.cooldownUntil, state.nextPermitAt)
    state.nextPermitAt = permitAt + state.spacingMs
    return Math.max(0, Math.ceil(permitAt - now))
  }

  private extendCooldown(scope: string, providerDelayMs: number): void {
    const boundedDelay = Math.min(providerDelayMs, this.maxProviderDelayMs)
    const now = this.now()
    const existing = this.cooldowns.get(scope)
    const cooldownUntil = Math.max(existing?.cooldownUntil ?? 0, now + boundedDelay)
    const spacingMs = Math.max(existing?.spacingMs ?? 0, boundedDelay)
    const ttlMs = Math.max(60_000, Math.min(300_000, boundedDelay * 10))
    this.cooldowns.set(scope, {
      cooldownUntil,
      nextPermitAt: existing?.nextPermitAt ?? now,
      spacingMs,
      expiresAt: Math.max(existing?.expiresAt ?? 0, cooldownUntil + ttlMs),
    })
  }

  private async wait(ms: number, signal?: AbortSignal | null): Promise<void> {
    if (ms <= 0) return
    if (signal?.aborted) throw new ProviderCancelledError(false)
    let onAbort: (() => void) | undefined
    try {
      const sleep = this.sleep(ms, signal)
      if (signal === undefined || signal === null) {
        await sleep
      } else {
        await Promise.race([
          sleep,
          new Promise<never>((_, reject) => {
            onAbort = () => reject(new ProviderCancelledError(false))
            signal.addEventListener('abort', onAbort, { once: true })
          }),
        ])
      }
    } finally {
      if (signal && onAbort) signal.removeEventListener('abort', onAbort)
    }
    if (signal?.aborted) throw new ProviderCancelledError(false)
  }
}

function retryErrorDetails(error: unknown, attempt: number): {
  attempt: number
  errorType: string
  statusCode?: number
  providerRequestId?: string
  providerRetryAfterMs?: number
} {
  const details = error && typeof error === 'object' ? error as Record<string, unknown> : {}
  const errorType = error instanceof Error ? error.name : error === null ? 'null' : typeof error
  return {
    attempt,
    errorType,
    ...(Number.isInteger(details['statusCode']) && Number(details['statusCode']) >= 100 &&
    Number(details['statusCode']) <= 599
      ? { statusCode: Number(details['statusCode']) }
      : {}),
    ...(typeof details['providerRequestId'] === 'string'
      ? { providerRequestId: details['providerRequestId'].trim().slice(0, 512) }
      : {}),
    ...(error instanceof RateLimitError && error.retryAfterMs !== null
      ? { providerRetryAfterMs: error.retryAfterMs }
      : {}),
  }
}

/** Factory: build a retry policy. */
export function retryInterceptor(options: RetryInterceptorOptions = {}): ExecutorPolicy {
  return new RetryInterceptor(options)
}
