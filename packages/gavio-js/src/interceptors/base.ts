/** The Interceptor interface — the unit of composition in Gavio. */

import type { InterceptorContext } from '../context.js'
import type { GavioRequest } from '../request.js'
import type { GavioResponse } from '../response.js'

/**
 * A pre/post hook around the provider call.
 *
 * `before` runs in registration order on the request; `after` runs in reverse
 * order on the response (onion model). Either may be omitted. Throwing from
 * `before` aborts the call.
 */
export interface Interceptor {
  /** Unique name used in audit logs and metrics. */
  readonly name: string

  /** Pre-interceptor: runs before the provider call. */
  before?(
    request: GavioRequest,
    ctx: InterceptorContext,
  ): Promise<GavioRequest> | GavioRequest

  /** Post-interceptor: runs after the provider call. */
  after?(
    response: GavioResponse,
    ctx: InterceptorContext,
  ): Promise<GavioResponse> | GavioResponse

  /** Called if the provider call or a downstream interceptor throws. */
  onError?(error: Error, ctx: InterceptorContext): void | Promise<void>

  /** If true (default), participates in dry-run mode (logs only). */
  readonly dryRunSafe?: boolean
}

/** Per-call state passed to incremental hooks while a provider is streaming. */
export interface StreamJudgeContext {
  /** Raw provider text received through the current chunk. */
  readonly rawText: string
  /** Text approved by every streaming interceptor before the current chunk. */
  readonly outputText: string
  /** Zero-based provider chunk index, or the final chunk count during flush. */
  readonly chunkIndex: number
  /** Mutable state unique to this stream invocation. */
  readonly state: Record<string, unknown>
  /** True when the provider has ended and buffered judge text is being flushed. */
  readonly final: boolean
}

/** A streaming interceptor may transform approved text or halt generation. */
export interface StreamDecision {
  /** Text safe to append after this interceptor has inspected the input. */
  readonly text: string
  /** Stop consuming provider chunks. A stop decision must include an error. */
  readonly stop?: boolean
  /** The error delivered to the consumer after any approved prefix is emitted. */
  readonly error?: Error
}

/** Incremental post-interceptor for provider stream chunks. */
export interface StreamingInterceptor extends Interceptor {
  onStreamChunk(
    chunk: string,
    stream: StreamJudgeContext,
    ctx: InterceptorContext,
  ): Promise<StreamDecision> | StreamDecision
}

export function isStreamingInterceptor(i: Interceptor): i is StreamingInterceptor {
  return typeof (i as Partial<StreamingInterceptor>).onStreamChunk === 'function'
}

/** A function that takes the final request and returns a response (the provider call). */
export type Executor = (request: GavioRequest) => Promise<GavioResponse>

/**
 * Base class for executor-wrapping reliability policies.
 *
 * Retry, timeout, and fallback can't be expressed as plain before/after hooks:
 * they need to re-invoke (or race) the executor. They implement `around` so the
 * Gateway composes them *around* the provider call, innermost-last.
 */
export interface ExecutorPolicy extends Interceptor {
  readonly isExecutorPolicy: true
  /** Gateway keeps reservation gates inside retries and route-changing policies. */
  readonly strictReservationInnermost?: boolean
  around(
    request: GavioRequest,
    ctx: InterceptorContext,
    callNext: Executor,
  ): Promise<GavioResponse>
}

export function isExecutorPolicy(i: Interceptor): i is ExecutorPolicy {
  return (i as Partial<ExecutorPolicy>).isExecutorPolicy === true
}
