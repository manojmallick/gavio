import { writeFile } from 'node:fs/promises'
import { setTimeout as sleep } from 'node:timers/promises'
import pg from 'pg'
import { PostgresStrictBudgetStore } from '../../dist/esm/interceptors/governance/postgres-strict-budget.js'

const { Pool } = pg
const databaseUrl = process.env.GAVIO_TEST_DATABASE_URL
const schema = process.env.GAVIO_TEST_POSTGRES_SCHEMA
const scope = process.env.GAVIO_TEST_SHARED_SCOPE
const barrier = process.env.GAVIO_TEST_BARRIER_DIR
if (!databaseUrl || !schema || !scope || !barrier) throw new Error('cross-SDK PostgreSQL test environment is incomplete')

const pool = new Pool({ connectionString: databaseUrl, options: `-c search_path=${schema}`, max: 2 })
try {
  const client = await pool.connect()
  client.release()
  await writeFile(`${barrier}/javascript.ready`, 'ready', 'utf8')
  const deadline = Date.now() + 30_000
  while (true) {
    try {
      await import('node:fs/promises').then(({ access }) => access(`${barrier}/go`))
      break
    } catch {
      if (Date.now() >= deadline) throw new Error('cross-SDK PostgreSQL test barrier did not open')
      await sleep(10)
    }
  }
  const result = await new PostgresStrictBudgetStore(pool).reserve(
    'cross-javascript',
    [{ scope, capUsd: '1.000000000000' }],
    '0.400000000000',
  )
  process.stdout.write(`${JSON.stringify({ sdk: 'javascript', accepted: result.accepted, reason: result.reason })}\n`)
} finally {
  await pool.end()
}
