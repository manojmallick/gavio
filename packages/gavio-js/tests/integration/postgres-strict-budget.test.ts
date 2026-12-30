import { randomUUID } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import { Pool } from 'pg'
import {
  PostgresStrictBudgetStore,
  type StrictBudgetLimit,
} from '../../src/interceptors/governance/index.js'

const databaseUrl = process.env.GAVIO_TEST_DATABASE_URL
const schema = process.env.GAVIO_TEST_POSTGRES_SCHEMA ?? 'public'
const postgresDescribe = databaseUrl ? describe : describe.skip
const vector = JSON.parse(
  readFileSync(new URL('../../../../test-vectors/governance/postgres-strict-budget.json', import.meta.url), 'utf8'),
) as {
  capUsd: string
  firstUpperBoundUsd: string
  secondUpperBoundUsd: string
  expectedDuplicateReason: string
  expectedDeniedReason: string
  settlementActualUsd: string
  expectedSettlementStatus: string
  expectedOverageUsd: string
  conflictingSettlementUsd: string
  expectedSettledUsd: string
  expectedReservedAfterSettlementUsd: string
  releaseUpperBoundUsd: string
  expectedReleaseStatus: string
  settlementReplay: boolean
}

postgresDescribe('PostgresStrictBudgetStore', () => {
  let pool: Pool
  let store: PostgresStrictBudgetStore

  beforeAll(() => {
    pool = new Pool({ connectionString: databaseUrl, options: `-c search_path=${schema}` })
    store = new PostgresStrictBudgetStore(pool)
  })

  afterAll(async () => {
    await pool?.end()
  })

  it('preserves exact amounts, scopes, denials, replays, and releases', async () => {
    const suffix = randomUUID()
    const limits: StrictBudgetLimit[] = [
      { scope: `tenant:${suffix}`, capUsd: vector.capUsd },
      { scope: `feature:${suffix}`, capUsd: vector.capUsd },
    ]
    expect(await store.reserve(`accepted:${suffix}`, limits, vector.firstUpperBoundUsd)).toMatchObject({ accepted: true })
    expect(await store.reserve(`accepted:${suffix}`, limits, vector.firstUpperBoundUsd)).toMatchObject({
      accepted: false,
      reason: vector.expectedDuplicateReason,
    })
    expect(await store.reserve(`denied:${suffix}`, limits, vector.secondUpperBoundUsd)).toMatchObject({
      accepted: false,
      reason: vector.expectedDeniedReason,
      scope: `tenant:${suffix}`,
    })

    const settlement = await store.settle(`accepted:${suffix}`, vector.settlementActualUsd)
    expect(settlement).toMatchObject({ status: vector.expectedSettlementStatus, overageUsd: vector.expectedOverageUsd, replayed: false })
    expect((await store.settle(`accepted:${suffix}`, vector.settlementActualUsd)).replayed).toBe(vector.settlementReplay)
    await expect(store.settle(`accepted:${suffix}`, vector.conflictingSettlementUsd)).rejects.toThrow('conflicting settlement')
    expect(await store.totals(`tenant:${suffix}`)).toEqual({
      settledUsd: vector.expectedSettledUsd,
      reservedUsd: vector.expectedReservedAfterSettlementUsd,
    })
    expect((await store.reservation(`denied:${suffix}`))?.status).toBe('denied')

    const restartedPool = new Pool({ connectionString: databaseUrl, options: `-c search_path=${schema}` })
    try {
      const restartedStore = new PostgresStrictBudgetStore(restartedPool)
      expect((await restartedStore.reservation(`accepted:${suffix}`))?.status).toBe(vector.expectedSettlementStatus)
      expect((await restartedStore.totals(`tenant:${suffix}`)).settledUsd).toBe(vector.expectedSettledUsd)
    } finally {
      await restartedPool.end()
    }

    const releasedId = `released:${suffix}`
    expect((await store.reserve(releasedId, [limits[0]!], vector.releaseUpperBoundUsd)).accepted).toBe(true)
    expect(await store.release(releasedId)).toBe(true)
    expect(await store.release(releasedId)).toBe(true)
    expect((await store.reservation(releasedId))?.status).toBe(vector.expectedReleaseStatus)
  })

  it('serializes concurrent reservations against one shared scope', async () => {
    const suffix = randomUUID()
    const limits = [{ scope: `concurrent:${suffix}`, capUsd: '1.000000000000' }]
    const results = await Promise.all(
      Array.from({ length: 12 }, (_unused, index) =>
        store.reserve(`worker:${suffix}:${index}`, limits, '0.300000000000')),
    )
    expect(results.filter((result) => result.accepted)).toHaveLength(3)
    expect(await store.totals(limits[0]!.scope)).toEqual({
      settledUsd: '0.000000000000',
      reservedUsd: '0.900000000000',
    })
  })
})
