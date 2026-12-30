import { randomUUID } from 'node:crypto'
import pg from 'pg'
import { PostgresStrictBudgetStore } from 'gavio/interceptors/governance'

const databaseUrl = process.env.DATABASE_URL
if (!databaseUrl) throw new Error('Set DATABASE_URL to a PostgreSQL connection string')

const schema = process.env.GAVIO_TEST_POSTGRES_SCHEMA
const pool = new pg.Pool({
  connectionString: databaseUrl,
  options: schema ? `-c search_path=${schema}` : undefined,
  max: 4,
})
try {
  const store = new PostgresStrictBudgetStore(pool)
  const suffix = randomUUID()
  const scope = `example:tenant:${suffix}`
  const reservationId = `example-47:${suffix}`
  const result = await store.reserve(
    reservationId,
    [{ scope, capUsd: '1.000000000000' }],
    '0.300000000000',
  )
  if (!result.accepted) throw new Error(`reservation blocked: ${result.reason}`)
  console.log(`Admission: ${result.reason}`)
  console.log(`Held USD: ${(await store.totals(scope)).reservedUsd}`)

  const settlement = await store.settle(reservationId, '0.200000000000')
  const totals = await store.totals(scope)
  console.log(`Settlement: ${settlement.status}`)
  console.log(`Settled USD: ${totals.settledUsd}`)
  console.log(`Reserved USD: ${totals.reservedUsd}`)
} finally {
  await pool.end()
}
