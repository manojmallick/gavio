/** Opt-in reservation gate for bounded provider operations. */

import type { InterceptorContext } from '../../context.js'
import { BudgetExceededError } from '../../errors.js'
import type { GavioRequest } from '../../request.js'
import type { GavioResponse } from '../../response.js'
import type { Executor, ExecutorPolicy } from '../base.js'

const SCALE = 1_000_000_000_000n
const DISPATCH_COUNT = 'gavio:provider-dispatch-count'
const SEQUENCE_PREFIX = 'strict-budget:sequence:'

export interface StrictBudgetLimit {
  scope: string
  capUsd: string
}

export interface StrictBudgetAdmission {
  /** One or more caps checked together in one atomic operation. */
  limits: readonly StrictBudgetLimit[]
  /** Caller-proven upper bound for this single provider attempt. */
  requestUpperBoundUsd: string
}

export interface StrictBudgetReservationRecord {
  reservationId: string
  status: 'reserved' | 'settled' | 'breached' | 'released' | 'denied'
  requestUpperBoundUsd: string
  actualUsd: string | null
  scopes: readonly StrictBudgetLimit[]
  reason: string | null
}

export interface StrictBudgetTotals {
  settledUsd: string
  reservedUsd: string
}

export interface StrictBudgetReserveResult {
  accepted: boolean
  reason: 'reserved' | 'cap_exceeded' | 'reservation_id_reused'
  scope?: string
}

export interface StrictBudgetSettlementResult {
  status: 'settled' | 'breached'
  requestUpperBoundUsd: string
  actualUsd: string
  overageUsd: string
  replayed: boolean
}

export interface StrictBudgetStore {
  reserve(
    reservationId: string,
    limits: readonly StrictBudgetLimit[],
    requestUpperBoundUsd: string,
  ): StrictBudgetReserveResult | Promise<StrictBudgetReserveResult>
  release(reservationId: string): boolean | Promise<boolean>
  settle(reservationId: string, actualUsd: string): StrictBudgetSettlementResult | Promise<StrictBudgetSettlementResult>
  totals(scope: string): StrictBudgetTotals | Promise<StrictBudgetTotals>
  reservation(reservationId: string): StrictBudgetReservationRecord | undefined | Promise<StrictBudgetReservationRecord | undefined>
}

export class InMemoryStrictBudgetStore implements StrictBudgetStore {
  private readonly records = new Map<string, StrictBudgetReservationRecord>()
  private readonly settled = new Map<string, bigint>()
  private readonly reserved = new Map<string, bigint>()

  reserve(
    reservationId: string,
    limits: readonly StrictBudgetLimit[],
    requestUpperBoundUsd: string,
  ): StrictBudgetReserveResult {
    if (this.records.has(reservationId)) {
      return { accepted: false, reason: 'reservation_id_reused' }
    }
    const upperBound = parseUsd(requestUpperBoundUsd, 'requestUpperBoundUsd')
    const normalized = normalizeLimits(limits)
    for (const limit of normalized) {
      const current = this.settled.get(limit.scope) ?? 0n
      const reserved = this.reservedFor(limit.scope)
      if (current + reserved + upperBound > parseUsd(limit.capUsd, 'capUsd')) {
        this.records.set(reservationId, {
          reservationId,
          status: 'denied',
          requestUpperBoundUsd: formatUsd(upperBound),
          actualUsd: null,
          scopes: normalized,
          reason: 'cap_exceeded',
        })
        return { accepted: false, reason: 'cap_exceeded', scope: limit.scope }
      }
    }
    this.records.set(reservationId, {
      reservationId,
      status: 'reserved',
      requestUpperBoundUsd: formatUsd(upperBound),
      actualUsd: null,
      scopes: normalized,
      reason: null,
    })
    for (const limit of normalized) {
      this.reserved.set(limit.scope, (this.reserved.get(limit.scope) ?? 0n) + upperBound)
    }
    return { accepted: true, reason: 'reserved' }
  }

  release(reservationId: string): boolean {
    const record = this.records.get(reservationId)
    if (!record) return false
    if (record.status === 'released') return true
    if (record.status !== 'reserved') return false
    this.removeHold(record)
    this.records.set(reservationId, { ...record, status: 'released', reason: 'no-provider-dispatch' })
    return true
  }

  settle(reservationId: string, actualUsd: string): StrictBudgetSettlementResult {
    const record = this.records.get(reservationId)
    if (!record) throw new Error(`unknown strict budget reservation ${reservationId}`)
    const actual = parseUsd(actualUsd, 'actualUsd')
    const upperBound = parseUsd(record.requestUpperBoundUsd, 'requestUpperBoundUsd')
    if (record.status === 'settled' || record.status === 'breached') {
      if (record.actualUsd !== formatUsd(actual)) {
        throw new Error(`conflicting settlement for reservation ${reservationId}`)
      }
      return {
        status: record.status,
        requestUpperBoundUsd: record.requestUpperBoundUsd,
        actualUsd: formatUsd(actual),
        overageUsd: formatUsd(actual > upperBound ? actual - upperBound : 0n),
        replayed: true,
      }
    }
    if (record.status !== 'reserved') {
      throw new Error(`reservation ${reservationId} is ${record.status} and cannot settle`)
    }
    this.removeHold(record)
    for (const limit of record.scopes) {
      this.settled.set(limit.scope, (this.settled.get(limit.scope) ?? 0n) + actual)
    }
    const breached = actual > upperBound
    this.records.set(reservationId, {
      ...record,
      status: breached ? 'breached' : 'settled',
      actualUsd: formatUsd(actual),
      reason: breached ? 'actual-exceeded-reservation' : null,
    })
    return {
      status: breached ? 'breached' : 'settled',
      requestUpperBoundUsd: record.requestUpperBoundUsd,
      actualUsd: formatUsd(actual),
      overageUsd: formatUsd(breached ? actual - upperBound : 0n),
      replayed: false,
    }
  }

  totals(scope: string): StrictBudgetTotals {
    return {
      settledUsd: formatUsd(this.settled.get(scope) ?? 0n),
      reservedUsd: formatUsd(this.reservedFor(scope)),
    }
  }

  reservation(reservationId: string): StrictBudgetReservationRecord | undefined {
    const record = this.records.get(reservationId)
    return record ? { ...record, scopes: record.scopes.map((scope) => ({ ...scope })) } : undefined
  }

  private reservedFor(scope: string): bigint {
    return this.reserved.get(scope) ?? 0n
  }

  private removeHold(record: StrictBudgetReservationRecord): void {
    const upperBound = parseUsd(record.requestUpperBoundUsd, 'requestUpperBoundUsd')
    for (const limit of record.scopes) {
      const remaining = (this.reserved.get(limit.scope) ?? 0n) - upperBound
      if (remaining < 0n) throw new Error(`strict budget reservation hold underflow for ${limit.scope}`)
      if (remaining === 0n) this.reserved.delete(limit.scope)
      else this.reserved.set(limit.scope, remaining)
    }
  }
}

export type StrictBudgetAdmissionResolver = (
  request: GavioRequest,
  ctx: InterceptorContext,
) => StrictBudgetAdmission

export type StrictBudgetActualResolver = (
  request: GavioRequest,
  response: GavioResponse,
) => string | null | undefined

export interface StrictBudgetPolicyOptions {
  policyId: string
  resolveAdmission: StrictBudgetAdmissionResolver
  resolveActualUsd: StrictBudgetActualResolver
  store?: StrictBudgetStore
}

/**
 * Atomically reserve a caller-supplied upper bound immediately around each
 * provider attempt. Registering order is normalized by Gateway so this runs
 * inside retry, fallback, and cache executor policies.
 */
export class StrictBudgetPolicy implements ExecutorPolicy {
  readonly name = 'strict_budget_reservation'
  readonly isExecutorPolicy = true as const
  readonly strictReservationInnermost = true
  readonly dryRunSafe = true
  readonly store: StrictBudgetStore

  constructor(private readonly options: StrictBudgetPolicyOptions) {
    if (!options.policyId.trim()) throw new TypeError('policyId must be non-empty')
    this.store = options.store ?? new InMemoryStrictBudgetStore()
  }

  async around(
    request: GavioRequest,
    ctx: InterceptorContext,
    callNext: Executor,
  ): Promise<GavioResponse> {
    let admission: StrictBudgetAdmission
    try {
      admission = this.options.resolveAdmission(request, ctx)
      validateAdmission(admission)
    } catch (error) {
      const reason = error instanceof Error ? error.message : String(error)
      ctx.inspect('strict_budget_decision', { policyId: this.options.policyId, status: 'blocked', reason })
      ctx.recordGovernanceEvent({ kind: 'strict_budget', policyId: this.options.policyId, status: 'blocked', reason })
      throw new BudgetExceededError(`strict budget admission unavailable: ${reason}`)
    }

    const sequenceKey = `${SEQUENCE_PREFIX}${this.options.policyId}`
    const attempt = Number(ctx.state[sequenceKey] ?? 0) + 1
    ctx.state[sequenceKey] = attempt
    const reservationId = `${this.options.policyId}:${ctx.traceId}:${attempt}`
    let result: StrictBudgetReserveResult
    try {
      result = await this.store.reserve(reservationId, admission.limits, admission.requestUpperBoundUsd)
    } catch (error) {
      const reason = error instanceof Error ? error.message : String(error)
      this.record(ctx, { reservationId, status: 'blocked', reason: `reservation-store-unavailable: ${reason}` })
      throw new BudgetExceededError(`strict budget reservation store unavailable: ${reason}`)
    }
    if (!result.accepted) {
      const decision = { policyId: this.options.policyId, reservationId, status: 'blocked', reason: result.reason, scope: result.scope ?? null }
      ctx.inspect('strict_budget_decision', decision)
      ctx.recordGovernanceEvent({ kind: 'strict_budget', ...decision })
      throw new BudgetExceededError(`strict budget admission blocked for ${result.scope ?? 'reservation'}: ${result.reason}`)
    }

    const dispatchBefore = Number(ctx.state[DISPATCH_COUNT] ?? 0)
    try {
      const response = await callNext(request)
      const dispatched = Number(ctx.state[DISPATCH_COUNT] ?? 0) > dispatchBefore
      if (!dispatched) {
        try {
          await this.store.release(reservationId)
          this.record(ctx, { reservationId, status: 'released', reason: 'no-provider-dispatch' })
        } catch (error) {
          this.record(ctx, {
            reservationId,
            status: 'pending',
            reason: `reservation-release-store-unavailable: ${error instanceof Error ? error.message : String(error)}`,
          })
        }
        return response
      }
      let actualUsd: string | null | undefined
      try {
        actualUsd = this.options.resolveActualUsd(request, response)
        if (actualUsd !== null && actualUsd !== undefined) parseUsd(actualUsd, 'actualUsd')
      } catch (error) {
        this.record(ctx, { reservationId, status: 'pending', reason: `settlement-assessment-failed: ${error instanceof Error ? error.message : String(error)}` })
        return response
      }
      if (actualUsd === null || actualUsd === undefined) {
        this.record(ctx, { reservationId, status: 'pending', reason: 'actual-usage-unavailable' })
        return response
      }
      let settlement: StrictBudgetSettlementResult
      try {
        settlement = await this.store.settle(reservationId, actualUsd)
      } catch (error) {
        this.record(ctx, {
          reservationId,
          status: 'pending',
          reason: `settlement-store-unavailable: ${error instanceof Error ? error.message : String(error)}`,
        })
        return response
      }
      this.record(ctx, {
        reservationId,
        status: settlement.status,
        requestUpperBoundUsd: settlement.requestUpperBoundUsd,
        actualUsd: settlement.actualUsd,
        overageUsd: settlement.overageUsd,
        replayed: settlement.replayed,
      })
      return response
    } catch (error) {
      const dispatched = Number(ctx.state[DISPATCH_COUNT] ?? 0) > dispatchBefore
      if (!dispatched) {
        try {
          await this.store.release(reservationId)
          this.record(ctx, { reservationId, status: 'released', reason: 'provider-not-dispatched' })
        } catch (releaseError) {
          this.record(ctx, {
            reservationId,
            status: 'pending',
            reason: `reservation-release-store-unavailable: ${releaseError instanceof Error ? releaseError.message : String(releaseError)}`,
          })
        }
      } else {
        this.record(ctx, { reservationId, status: 'pending', reason: 'provider-outcome-unknown' })
      }
      throw error
    }
  }

  private record(ctx: InterceptorContext, details: Record<string, unknown>): void {
    const event = { kind: 'strict_budget', policyId: this.options.policyId, ...details }
    ctx.inspect('strict_budget_decision', event)
    ctx.recordGovernanceEvent(event)
  }
}

function validateAdmission(admission: StrictBudgetAdmission): void {
  if (!admission || !Array.isArray(admission.limits) || admission.limits.length === 0) {
    throw new TypeError('at least one strict budget limit is required')
  }
  parseUsd(admission.requestUpperBoundUsd, 'requestUpperBoundUsd')
  normalizeLimits(admission.limits)
}

function normalizeLimits(limits: readonly StrictBudgetLimit[]): StrictBudgetLimit[] {
  if (!Array.isArray(limits) || limits.length === 0) throw new TypeError('at least one limit is required')
  const seen = new Set<string>()
  return limits.map((item) => {
    if (!item || typeof item.scope !== 'string' || item.scope.trim() === '') {
      throw new TypeError('limit scope must be a non-empty string')
    }
    const scope = item.scope.trim()
    if (seen.has(scope)) throw new TypeError(`duplicate strict budget scope ${scope}`)
    seen.add(scope)
    return { scope, capUsd: formatUsd(parseUsd(item.capUsd, 'capUsd')) }
  })
}

function parseUsd(value: string, label: string): bigint {
  if (typeof value !== 'string' || !/^(?:0|[1-9]\d*)(?:\.\d{1,12})?$/.test(value)) {
    throw new TypeError(`${label} must be a non-negative USD decimal string with at most 12 places`)
  }
  const [whole, fraction = ''] = value.split('.')
  return BigInt(whole!) * SCALE + BigInt(fraction.padEnd(12, '0') || '0')
}

function formatUsd(value: bigint): string {
  const whole = value / SCALE
  const fraction = String(value % SCALE).padStart(12, '0')
  return `${whole}.${fraction}`
}
