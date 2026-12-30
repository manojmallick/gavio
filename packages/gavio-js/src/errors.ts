/**
 * Gavio error hierarchy. All Gavio errors derive from {@link GavioError} so
 * callers can catch the whole family with a single check.
 */

export class GavioError extends Error {
  constructor(message?: string) {
    super(message)
    this.name = new.target.name
    Object.setPrototypeOf(this, new.target.prototype)
  }
}

/** Raised when the gateway is misconfigured (e.g. no provider set). */
export class ConfigurationError extends GavioError {}

/** Metadata attached to provider failures when the HTTP response includes it. */
export interface ProviderErrorDetails {
  statusCode?: number
  providerRequestId?: string
  /** Normalized provider retry/reset hint in milliseconds, when supplied. */
  retryAfterMs?: number
}

/** Base class for provider-adapter failures. */
export class ProviderError extends GavioError {
  readonly statusCode: number | null
  readonly providerRequestId: string | null
  readonly retryAfterMs: number | null

  constructor(message?: string, details: ProviderErrorDetails = {}) {
    super(message)
    this.statusCode = Number.isInteger(details.statusCode) && details.statusCode! >= 100 && details.statusCode! <= 599
      ? details.statusCode!
      : null
    this.providerRequestId = details.providerRequestId?.trim().slice(0, 512) || null
    this.retryAfterMs = Number.isSafeInteger(details.retryAfterMs) && details.retryAfterMs! >= 0
      ? details.retryAfterMs!
      : null
  }
}

/** A provider request was cancelled before or after dispatch. */
export class ProviderCancelledError extends GavioError {
  readonly costAssessment: Record<string, unknown>

  constructor(readonly providerDispatched: boolean) {
    super(providerDispatched
      ? 'provider request cancelled after dispatch; spend is unknown'
      : 'provider request cancelled before dispatch')
    this.costAssessment = {
      status: providerDispatched ? 'unknown' : 'not-applicable',
      amount: null,
      amountUsd: null,
      reason: providerDispatched ? 'provider-acceptance-unknown' : 'cancelled-before-provider-dispatch',
    }
  }
}

/**
 * The provider returned a tool call whose arguments are not a JSON object.
 *
 * The message names the tool only — never the arguments, which may hold PII.
 */
export class MalformedToolCallError extends ProviderError {}

/** The provider could not be reached (network / health-check failure). */
export class ProviderUnavailableError extends ProviderError {}

/** The provider returned a rate-limit (HTTP 429) signal. */
export class RateLimitError extends ProviderError {}

/** The provider returned a 5xx server error. */
export class ServerError extends ProviderError {}

/** A request exceeded its configured timeout. */
export class TimeoutError extends ProviderError {}

/** PiiGuard is in BLOCK mode and detected PII in the request. */
export class PiiBlockedError extends GavioError {
  readonly entityTypes: string[]

  constructor(entityTypes: string[]) {
    const sorted = Array.from(new Set(entityTypes)).sort()
    super(`Request blocked: PII detected (${sorted.join(', ')})`)
    this.entityTypes = entityTypes
  }
}

/** A multimodal request could not be scanned or safely masked before dispatch. */
export class ModalitySecurityError extends GavioError {}

/** A request's residency selector does not match the provider endpoint. */
export class ResidencyPolicyBlockedError extends GavioError {
  constructor(
    readonly requestedResidency: string | readonly string[],
    readonly endpointRegions: Array<{ id: string; jurisdiction: string }>,
    readonly reason: string,
  ) {
    super(`residency policy blocked provider call: ${reason}`)
  }
}

/** An MCP call was rejected by the configured server allow-list. */
export class McpGovernanceBlockedError extends GavioError {
  readonly server: string | null
  readonly tool: string
  readonly reason: string

  constructor(server: string | null, tool: string, reason: string) {
    super(`MCP tool ${JSON.stringify(tool)} blocked by governance policy (${reason})`)
    this.name = 'McpGovernanceBlockedError'
    this.server = server
    this.tool = tool
    this.reason = reason
  }
}

/** A hard budget cap was exceeded. Never swallow this — surface to user. */
export class BudgetExceededError extends GavioError {}

/**
 * A loop guard stopped a run that reached one of its limits (F-REL-09).
 *
 * The message names the limit and the run's counts, never prompts or tool arguments.
 * `decision` is the loop guard's verdict (a `LoopGuardDecision`), for callers that want to
 * react (log, alert, ask a human).
 */
export class LoopGuardError extends GavioError {
  readonly decision: Record<string, unknown>

  constructor(message: string, decision: Record<string, unknown> = {}) {
    super(message)
    this.decision = decision
  }
}

/** The circuit breaker is open; the call was rejected without hitting the provider. */
export class CircuitOpenError extends ProviderUnavailableError {}

/** A local rate limit (requests/tokens per minute) was exceeded. */
export class RateLimitExceededError extends GavioError {}

/** The caller's role is not permitted to use the requested model (RBAC). */
export class ModelNotAllowedError extends GavioError {
  readonly role: string
  readonly model: string

  constructor(role: string, model: string) {
    super(`role ${JSON.stringify(role)} may not use model ${JSON.stringify(model)}`)
    this.role = role
    this.model = model
  }
}

/** Output failed a guardrail validator with onFailure='error'. */
export class GuardrailViolationError extends GavioError {}

/** Tool Runtime blocked invalid or stale tool context. */
export class ToolRuntimeError extends GavioError {}

/** A prompt-injection attempt was detected and the guard is in block mode. */
export class PromptInjectionError extends GavioError {
  readonly patterns: string[]

  constructor(patterns: string[]) {
    super(`prompt injection detected: ${patterns.join(', ')}`)
    this.patterns = patterns
  }
}
