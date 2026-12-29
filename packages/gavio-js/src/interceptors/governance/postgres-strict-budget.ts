/** Multi-process, multi-host strict-budget store backed by PostgreSQL. */

import type {
  StrictBudgetLimit,
  StrictBudgetReservationRecord,
  StrictBudgetReserveResult,
  StrictBudgetSettlementResult,
  StrictBudgetStore,
  StrictBudgetTotals,
} from './strict-budget.js'

const SCALE = 1_000_000_000_000n

export interface PostgresStrictBudgetQueryResult {
  rows: Array<Record<string, unknown>>
}

export interface PostgresStrictBudgetClient {
  query(sql: string, values?: unknown[]): Promise<PostgresStrictBudgetQueryResult>
  release(): void
}

/** Structural subset implemented by node-postgres Pool. The driver is injected. */
export interface PostgresStrictBudgetPool {
  connect(): Promise<PostgresStrictBudgetClient>
}

export class PostgresStrictBudgetStore implements StrictBudgetStore {
  constructor(private readonly pool: PostgresStrictBudgetPool) {
    if (!pool || typeof pool.connect !== 'function') {
      throw new TypeError('pool must provide connect()')
    }
  }

  async reserve(
    reservationId: string,
    limits: readonly StrictBudgetLimit[],
    requestUpperBoundUsd: string,
  ): Promise<StrictBudgetReserveResult> {
    const upperUnits = parseUsd(requestUpperBoundUsd, 'requestUpperBoundUsd')
    const normalized = normalizeLimits(limits)
    return this.transaction(async (client) => {
      const inserted = await client.query(
        `INSERT INTO gavio_strict_budget_reservations
           (reservation_id, status, request_upper_bound_units, actual_units, reason)
         VALUES ($1, 'reserved', $2::numeric, NULL, NULL)
         ON CONFLICT (reservation_id) DO NOTHING
         RETURNING reservation_id`,
        [reservationId, upperUnits.toString()],
      )
      if (inserted.rows.length === 0) {
        return { accepted: false, reason: 'reservation_id_reused' }
      }

      const locked = await this.lockTotals(client, normalized.map((limit) => limit.scope))
      for (const limit of normalized) {
        const current = locked.get(limit.scope)
        if (!current) throw new Error(`strict budget totals row disappeared for ${limit.scope}`)
        const cap = parseUsd(limit.capUsd, 'capUsd')
        if (current.settled + current.reserved + upperUnits > cap) {
          await this.insertScopes(client, reservationId, normalized)
          await client.query(
            `UPDATE gavio_strict_budget_reservations SET status = 'denied', reason = 'cap_exceeded'
             WHERE reservation_id = $1`,
            [reservationId],
          )
          return { accepted: false, reason: 'cap_exceeded', scope: limit.scope }
        }
      }

      for (const limit of normalized) {
        await client.query(
          `UPDATE gavio_strict_budget_totals
           SET reserved_units = reserved_units + $2::numeric WHERE scope = $1`,
          [limit.scope, upperUnits.toString()],
        )
      }
      await this.insertScopes(client, reservationId, normalized)
      return { accepted: true, reason: 'reserved' }
    })
  }

  async release(reservationId: string): Promise<boolean> {
    return this.transaction(async (client) => {
      const row = await this.lockReservation(client, reservationId)
      if (!row) return false
      if (row.status === 'released') return true
      if (row.status !== 'reserved') return false
      const upperUnits = parseIntegerUnits(row.request_upper_bound_units)
      const scopes = await this.readScopes(client, reservationId)
      await this.lockTotals(client, scopes.map((limit) => limit.scope))
      for (const limit of scopes) {
        const updated = await client.query(
          `UPDATE gavio_strict_budget_totals
           SET reserved_units = reserved_units - $2::numeric
           WHERE scope = $1 AND reserved_units >= $2::numeric
           RETURNING scope`,
          [limit.scope, upperUnits.toString()],
        )
        if (updated.rows.length === 0) throw new Error(`strict budget reservation hold underflow for ${limit.scope}`)
      }
      await client.query(
        `UPDATE gavio_strict_budget_reservations
         SET status = 'released', reason = 'no-provider-dispatch'
         WHERE reservation_id = $1`,
        [reservationId],
      )
      return true
    })
  }

  async settle(reservationId: string, actualUsd: string): Promise<StrictBudgetSettlementResult> {
    const actualUnits = parseUsd(actualUsd, 'actualUsd')
    return this.transaction(async (client) => {
      const row = await this.lockReservation(client, reservationId)
      if (!row) throw new Error(`unknown strict budget reservation ${reservationId}`)
      const upperUnits = parseIntegerUnits(row.request_upper_bound_units)
      if (row.status === 'settled' || row.status === 'breached') {
        const recorded = parseIntegerUnits(row.actual_units)
        if (recorded !== actualUnits) {
          throw new Error(`conflicting settlement for reservation ${reservationId}`)
        }
        return settlement(row.status, upperUnits, actualUnits, true)
      }
      if (row.status !== 'reserved') {
        throw new Error(`reservation ${reservationId} is ${row.status} and cannot settle`)
      }

      const scopes = await this.readScopes(client, reservationId)
      await this.lockTotals(client, scopes.map((limit) => limit.scope))
      for (const limit of scopes) {
        const updated = await client.query(
          `UPDATE gavio_strict_budget_totals
           SET reserved_units = reserved_units - $2::numeric,
               settled_units = settled_units + $3::numeric
           WHERE scope = $1 AND reserved_units >= $2::numeric
           RETURNING scope`,
          [limit.scope, upperUnits.toString(), actualUnits.toString()],
        )
        if (updated.rows.length === 0) throw new Error(`strict budget reservation hold underflow for ${limit.scope}`)
      }
      const breached = actualUnits > upperUnits
      const status = breached ? 'breached' : 'settled'
      await client.query(
        `UPDATE gavio_strict_budget_reservations
         SET status = $2, actual_units = $3::numeric,
             reason = CASE WHEN $2 = 'breached' THEN 'actual-exceeded-reservation' ELSE NULL END
         WHERE reservation_id = $1`,
        [reservationId, status, actualUnits.toString()],
      )
      return settlement(status, upperUnits, actualUnits, false)
    })
  }

  async totals(scope: string): Promise<StrictBudgetTotals> {
    const client = await this.pool.connect()
    try {
      const result = await client.query(
        `SELECT settled_units::text AS settled_units, reserved_units::text AS reserved_units
         FROM gavio_strict_budget_totals WHERE scope = $1`,
        [scope],
      )
      const row = result.rows[0]
      return row
        ? {
            settledUsd: formatUsd(parseIntegerUnits(row.settled_units)),
            reservedUsd: formatUsd(parseIntegerUnits(row.reserved_units)),
          }
        : { settledUsd: formatUsd(0n), reservedUsd: formatUsd(0n) }
    } finally {
      client.release()
    }
  }

  async reservation(reservationId: string): Promise<StrictBudgetReservationRecord | undefined> {
    const client = await this.pool.connect()
    try {
      const result = await client.query(
        `SELECT status, request_upper_bound_units::text AS request_upper_bound_units,
                actual_units::text AS actual_units, reason
         FROM gavio_strict_budget_reservations WHERE reservation_id = $1`,
        [reservationId],
      )
      const row = result.rows[0]
      if (!row) return undefined
      const scopes = await this.readScopes(client, reservationId)
      return {
        reservationId,
        status: String(row.status) as StrictBudgetReservationRecord['status'],
        requestUpperBoundUsd: formatUsd(parseIntegerUnits(row.request_upper_bound_units)),
        actualUsd: row.actual_units === null ? null : formatUsd(parseIntegerUnits(row.actual_units)),
        scopes,
        reason: row.reason === null ? null : String(row.reason),
      }
    } finally {
      client.release()
    }
  }

  private async transaction<T>(operation: (client: PostgresStrictBudgetClient) => Promise<T>): Promise<T> {
    const client = await this.pool.connect()
    try {
      await client.query('BEGIN')
      try {
        const result = await operation(client)
        await client.query('COMMIT')
        return result
      } catch (error) {
        try {
          await client.query('ROLLBACK')
        } catch {
          // Preserve the transaction error. The pool will discard broken clients.
        }
        throw error
      }
    } finally {
      client.release()
    }
  }

  private async lockReservation(
    client: PostgresStrictBudgetClient,
    reservationId: string,
  ): Promise<Record<string, unknown> | undefined> {
    const result = await client.query(
      `SELECT status, request_upper_bound_units::text AS request_upper_bound_units,
              actual_units::text AS actual_units
       FROM gavio_strict_budget_reservations WHERE reservation_id = $1 FOR UPDATE`,
      [reservationId],
    )
    return result.rows[0]
  }

  private async lockTotals(
    client: PostgresStrictBudgetClient,
    scopes: readonly string[],
  ): Promise<Map<string, { settled: bigint; reserved: bigint }>> {
    const uniqueSorted = [...new Set(scopes)].sort()
    const totals = new Map<string, { settled: bigint; reserved: bigint }>()
    for (const scope of uniqueSorted) {
      await client.query(
        `INSERT INTO gavio_strict_budget_totals (scope, settled_units, reserved_units)
         VALUES ($1, 0, 0) ON CONFLICT (scope) DO NOTHING`,
        [scope],
      )
      const result = await client.query(
        `SELECT settled_units::text AS settled_units, reserved_units::text AS reserved_units
         FROM gavio_strict_budget_totals WHERE scope = $1 FOR UPDATE`,
        [scope],
      )
      const row = result.rows[0]
      if (!row) throw new Error(`could not lock strict budget totals for ${scope}`)
      totals.set(scope, {
        settled: parseIntegerUnits(row.settled_units),
        reserved: parseIntegerUnits(row.reserved_units),
      })
    }
    return totals
  }

  private async insertScopes(
    client: PostgresStrictBudgetClient,
    reservationId: string,
    limits: readonly StrictBudgetLimit[],
  ): Promise<void> {
    for (const [ordinal, limit] of limits.entries()) {
      await client.query(
        `INSERT INTO gavio_strict_budget_reservation_scopes
           (reservation_id, scope, cap_units, ordinal)
         VALUES ($1, $2, $3::numeric, $4)`,
        [reservationId, limit.scope, parseUsd(limit.capUsd, 'capUsd').toString(), ordinal],
      )
    }
  }

  private async readScopes(
    client: PostgresStrictBudgetClient,
    reservationId: string,
  ): Promise<StrictBudgetLimit[]> {
    const result = await client.query(
      `SELECT scope, cap_units::text AS cap_units
       FROM gavio_strict_budget_reservation_scopes
       WHERE reservation_id = $1 ORDER BY ordinal`,
      [reservationId],
    )
    return result.rows.map((row) => ({
      scope: String(row.scope),
      capUsd: formatUsd(parseIntegerUnits(row.cap_units)),
    }))
  }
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

function parseIntegerUnits(value: unknown): bigint {
  if (typeof value !== 'string' || !/^(?:0|[1-9]\d*)$/.test(value)) {
    throw new TypeError('PostgreSQL returned an invalid strict budget amount')
  }
  return BigInt(value)
}

function formatUsd(value: bigint): string {
  return `${value / SCALE}.${String(value % SCALE).padStart(12, '0')}`
}

function settlement(
  status: 'settled' | 'breached',
  upperUnits: bigint,
  actualUnits: bigint,
  replayed: boolean,
): StrictBudgetSettlementResult {
  return {
    status,
    requestUpperBoundUsd: formatUsd(upperUnits),
    actualUsd: formatUsd(actualUnits),
    overageUsd: formatUsd(actualUnits > upperUnits ? actualUnits - upperUnits : 0n),
    replayed,
  }
}
