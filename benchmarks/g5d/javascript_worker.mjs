#!/usr/bin/env node
/** Run one isolated JavaScript G5d process measurement. */

import { createRequire } from 'node:module'
import { readFile, mkdir } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import process from 'node:process'

const FIXTURE_MESSAGES = [{ role: 'user', content: 'g5d fixed input' }]
const FIXTURE_MODEL = 'gpt-4o-mini'
const FIXTURE_RESPONSE = 'g5d fixed response'
const SHARED_BUDGET = {
  requestUpperBoundUsd: '0.000100000000',
  actualUsd: '0.000010000000',
  scopeCapUsd: '1000.000000000000',
}
const SUPPORTED_VARIANTS = new Set([
  'direct-mock',
  'existing-stable-build',
  'candidate-metadata-only',
  'candidate-durable-local-audit',
  'candidate-shared-budget',
  'candidate-streaming',
])
let activePool = null

function parseArgs(argv) {
  const values = {}
  for (let index = 0; index < argv.length; index += 1) {
    const key = argv[index]
    if (!key.startsWith('--')) throw new Error(`unexpected argument ${key}`)
    const name = key.slice(2)
    const value = argv[index + 1]
    if (value === undefined || value.startsWith('--')) throw new Error(`${key} needs a value`)
    values[name] = value
    index += 1
  }
  for (const required of ['source-tree', 'variant', 'warmup', 'observations', 'run-dir']) {
    if (values[required] === undefined) throw new Error(`--${required} is required`)
  }
  const args = {
    sourceTree: resolve(values['source-tree']),
    variant: values.variant,
    warmup: Number(values.warmup),
    observations: Number(values.observations),
    runDir: resolve(values['run-dir']),
    scope: values.scope,
    previousCalls: Number(values['previous-calls'] ?? 0),
  }
  if (!SUPPORTED_VARIANTS.has(args.variant)) throw new Error(`unsupported variant ${args.variant}`)
  if (!Number.isInteger(args.warmup) || args.warmup < 0) throw new Error('warmup must be a non-negative integer')
  if (!Number.isInteger(args.observations) || args.observations < 1) throw new Error('observations must be a positive integer')
  if (!Number.isInteger(args.previousCalls) || args.previousCalls < 0) throw new Error('previous-calls must be a non-negative integer')
  return args
}

function elapsedUs(startedNs) {
  return Number(process.hrtime.bigint() - startedNs) / 1_000
}

function createTimedPool(pool, lockWaitUs) {
  return {
    async connect() {
      const client = await pool.connect()
      return {
        async query(...args) {
          const query = args[0]
          const sql = typeof query === 'string' ? query : query?.text ?? ''
          if (!/\bFOR\s+UPDATE\b/i.test(sql)) return client.query(...args)
          const startedNs = process.hrtime.bigint()
          try {
            return await client.query(...args)
          } finally {
            lockWaitUs.push(elapsedUs(startedNs))
          }
        },
        release() {
          client.release()
        },
      }
    },
  }
}

class TimedBudgetStore {
  constructor(store) {
    this.store = store
    this.reserveUs = []
    this.settleUs = []
    this.reserveCount = 0
    this.settleCount = 0
  }

  async reserve(...args) {
    const startedNs = process.hrtime.bigint()
    this.reserveCount += 1
    try {
      return await this.store.reserve(...args)
    } finally {
      this.reserveUs.push(elapsedUs(startedNs))
    }
  }

  release(...args) {
    return this.store.release(...args)
  }

  async settle(...args) {
    const startedNs = process.hrtime.bigint()
    this.settleCount += 1
    try {
      return await this.store.settle(...args)
    } finally {
      this.settleUs.push(elapsedUs(startedNs))
    }
  }

  totals(...args) {
    return this.store.totals(...args)
  }

  reservation(...args) {
    return this.store.reservation(...args)
  }
}

async function postgresStorageBytes(pool) {
  const tableNames = [
    'gavio_strict_budget_reservations',
    'gavio_strict_budget_reservation_scopes',
    'gavio_strict_budget_totals',
  ]
  const result = await pool.query(
    `SELECT COALESCE(SUM(pg_total_relation_size(
       (current_schema() || '.' || table_name)::regclass
     )), 0)::bigint AS storage_bytes
     FROM unnest($1::text[]) AS relations(table_name)`,
    [tableNames],
  )
  return Number(result.rows[0]?.storage_bytes ?? 0)
}

async function main() {
  const args = parseArgs(process.argv.slice(2))
  const packageDir = join(args.sourceTree, 'packages', 'gavio-js')
  const packageJsonPath = join(packageDir, 'package.json')
  try {
    await readFile(packageJsonPath, 'utf8')
  } catch {
    throw new Error(`JavaScript SDK source is missing under ${args.sourceTree}`)
  }
  await mkdir(args.runDir, { recursive: true })

  const core = await import(pathToFileURL(join(packageDir, 'dist/esm/index.js')).href)
  const providers = await import(pathToFileURL(join(packageDir, 'dist/esm/providers/index.js')).href)
  const audit = await import(pathToFileURL(join(packageDir, 'dist/esm/interceptors/audit/index.js')).href)
  const governance = await import(pathToFileURL(join(packageDir, 'dist/esm/interceptors/governance/index.js')).href)
  const baseAdapter = providers.mockProvider({ response: FIXTURE_RESPONSE, modelVersion: FIXTURE_MODEL })
  const provider = {
    providerName: baseAdapter.providerName,
    reportedModelVersion: baseAdapter.reportedModelVersion,
    supportsPdfs: baseAdapter.supportsPdfs,
    endpointRegions: baseAdapter.endpointRegions,
    dispatchCount: 0,
    callStartedNs: 0n,
    lastFirstChunkUs: null,
    lastFirstCallerEventUs: null,
    lastStreamCompletionUs: null,
    async complete(request) {
      this.dispatchCount += 1
      return baseAdapter.complete(request)
    },
    async *stream(request) {
      this.dispatchCount += 1
      this.lastFirstChunkUs = null
      const text = FIXTURE_RESPONSE.split(' ')
      for (let index = 0; index < text.length; index += 1) {
        if (this.lastFirstChunkUs === null) this.lastFirstChunkUs = elapsedUs(this.callStartedNs)
        yield text[index] + (index < text.length - 1 ? ' ' : '')
      }
    },
    buildStreamResponse(request, content, startedAt) {
      return baseAdapter.buildStreamResponse(request, content, startedAt)
    },
    healthCheck() {
      return baseAdapter.healthCheck()
    },
  }

  let gateway = null
  let pool = null
  let budgetStore = null
  let budgetScope = null
  let initialTotals = null
  let recoveryUs = null
  let sink = null
  const sharedBudgetLockWaitUs = []

  if (args.variant === 'direct-mock') {
    // This is the provider-only control with no Gateway.
  } else {
    gateway = new core.Gateway({ adapter: provider, model: FIXTURE_MODEL })
    if (args.variant === 'candidate-durable-local-audit') {
      const path = join(args.runDir, 'audit.jsonl')
      sink = audit.jsonlSink({ path, fsync: true })
      gateway.use(new audit.AuditInterceptor({ sink }))
    } else if (args.variant === 'candidate-shared-budget') {
      const databaseUrl = process.env.GAVIO_TEST_DATABASE_URL
      const schema = process.env.GAVIO_TEST_POSTGRES_SCHEMA
      if (!databaseUrl || !schema) throw new Error('candidate-shared-budget requires GAVIO_TEST_DATABASE_URL and GAVIO_TEST_POSTGRES_SCHEMA')
      if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(schema)) throw new Error('GAVIO_TEST_POSTGRES_SCHEMA must be a simple SQL identifier')
      if (!args.scope) throw new Error('candidate-shared-budget requires --scope')
      const requireFromPackage = createRequire(packageJsonPath)
      const { Pool } = requireFromPackage('pg')
      pool = new Pool({ connectionString: databaseUrl, options: `-c search_path=${schema}`, max: 8 })
      activePool = pool
      budgetScope = args.scope
      const timedPool = createTimedPool(pool, sharedBudgetLockWaitUs)
      budgetStore = new TimedBudgetStore(new governance.PostgresStrictBudgetStore(timedPool))
      const recoveryStartedNs = process.hrtime.bigint()
      initialTotals = await budgetStore.totals(budgetScope)
      recoveryUs = elapsedUs(recoveryStartedNs)
      gateway.use(new governance.StrictBudgetPolicy({
        policyId: budgetScope,
        resolveAdmission: () => ({
          limits: [{ scope: budgetScope, capUsd: SHARED_BUDGET.scopeCapUsd }],
          requestUpperBoundUsd: SHARED_BUDGET.requestUpperBoundUsd,
        }),
        resolveActualUsd: () => SHARED_BUDGET.actualUsd,
        store: budgetStore,
      }))
    }
  }

  const callCount = args.warmup + args.observations
  const latencyUs = []
  const providerFirstChunkUs = []
  const firstCallerEventUs = []
  const streamCompletionUs = []
  const lockWaitUs = []
  const reserveUs = []
  const settleUs = []
  const outputHash = await import('node:crypto').then(({ createHash }) => createHash('sha256'))
  let measuredStartedNs = null
  const cpuBefore = process.resourceUsage()
  const maximumRss = () => process.resourceUsage().maxRSS * 1024

  const invoke = async (startedNs) => {
    provider.callStartedNs = startedNs
    provider.lastFirstChunkUs = null
    provider.lastFirstCallerEventUs = null
    provider.lastStreamCompletionUs = null
    if (args.variant === 'direct-mock') {
      const request = new core.GavioRequest({ messages: FIXTURE_MESSAGES, model: FIXTURE_MODEL, provider: provider.providerName })
      return (await provider.complete(request)).content
    }
    if (args.variant === 'candidate-streaming') {
      const chunks = []
      let firstEventUs = null
      for await (const chunk of gateway.stream({ messages: FIXTURE_MESSAGES })) {
        if (firstEventUs === null) firstEventUs = elapsedUs(startedNs)
        chunks.push(chunk)
      }
      if (firstEventUs === null || provider.lastFirstChunkUs === null) throw new Error('stream did not produce a provider chunk and caller event')
      provider.lastFirstCallerEventUs = firstEventUs
      provider.lastStreamCompletionUs = elapsedUs(startedNs)
      return chunks.join('')
    }
    return (await gateway.complete({ messages: FIXTURE_MESSAGES })).content
  }

  for (let index = 0; index < callCount; index += 1) {
    const startedNs = process.hrtime.bigint()
    if (index === args.warmup) measuredStartedNs = startedNs
    const lockStart = sharedBudgetLockWaitUs.length
    const reserveStart = budgetStore?.reserveUs.length ?? 0
    const settleStart = budgetStore?.settleUs.length ?? 0
    const output = await invoke(startedNs)
    const latency = elapsedUs(startedNs)
    if (index >= args.warmup) {
      latencyUs.push(latency)
      outputHash.update(output).update('\n')
      if (args.variant === 'candidate-streaming') {
        if (provider.lastFirstChunkUs === null || provider.lastFirstCallerEventUs === null || provider.lastStreamCompletionUs === null) {
          throw new Error('stream latency metrics were not captured')
        }
        providerFirstChunkUs.push(provider.lastFirstChunkUs)
        firstCallerEventUs.push(provider.lastFirstCallerEventUs)
        streamCompletionUs.push(provider.lastStreamCompletionUs)
      }
      if (budgetStore) {
        lockWaitUs.push(sharedBudgetLockWaitUs.slice(lockStart).reduce((sum, value) => sum + value, 0))
        reserveUs.push(budgetStore.reserveUs.slice(reserveStart).reduce((sum, value) => sum + value, 0))
        settleUs.push(budgetStore.settleUs.slice(settleStart).reduce((sum, value) => sum + value, 0))
      }
    }
  }

  const measurementSeconds = Number(process.hrtime.bigint() - measuredStartedNs) / 1e9
  const cpuAfter = process.resourceUsage()
  const samples = {
    latencyUs,
    throughputPerSecond: args.observations / measurementSeconds,
    peakRssBytes: maximumRss(),
    cpuTimeUs: (cpuAfter.userCPUTime - cpuBefore.userCPUTime) + (cpuAfter.systemCPUTime - cpuBefore.systemCPUTime),
    errorCount: 0,
  }

  if (args.variant === 'candidate-durable-local-audit') {
    const records = (await readFile(join(args.runDir, 'audit.jsonl'), 'utf8')).split('\n').filter(Boolean)
    if (records.length !== callCount) throw new Error(`audit record count ${records.length} differs from ${callCount}`)
    if (records.some((line) => JSON.parse(line).status !== 'ok')) throw new Error('durable audit output contains a non-ok record')
    Object.assign(samples, {
      auditRecords: records.length,
      droppedAuditEvents: 0,
      queueBacklogMax: 0,
      // JSONL fsync is synchronous and each audit write is awaited before the call resolves.
      shutdownDrainUs: 0,
      fsyncEnabled: true,
    })
  }
  if (args.variant === 'candidate-streaming') {
    Object.assign(samples, { providerFirstChunkUs, firstCallerEventUs, streamCompletionUs })
  }

  const checks = {
    pass: latencyUs.length === args.observations && provider.dispatchCount === callCount,
    callCount,
    providerDispatches: provider.dispatchCount,
    outputDigest: `sha256:${outputHash.digest('hex')}`,
  }
  if (budgetStore) {
    const finalTotals = await budgetStore.totals(budgetScope)
    const expectedBefore = (Number(SHARED_BUDGET.actualUsd) * args.previousCalls).toFixed(12)
    const expectedAfter = (Number(SHARED_BUDGET.actualUsd) * (args.previousCalls + callCount)).toFixed(12)
    const equalMoney = (left, right) => Number(left).toFixed(12) === Number(right).toFixed(12)
    const reservations = budgetStore.reserveCount
    const settlements = budgetStore.settleCount
    checks.pass = checks.pass
      && equalMoney(initialTotals.settledUsd, expectedBefore)
      && equalMoney(initialTotals.reservedUsd, '0')
      && equalMoney(finalTotals.settledUsd, expectedAfter)
      && equalMoney(finalTotals.reservedUsd, '0')
      && reservations === callCount
      && settlements === callCount
    checks.reservations = reservations
    checks.settlements = settlements
    checks.persistedSettledUsdBefore = initialTotals.settledUsd
    checks.persistedSettledUsdAfter = finalTotals.settledUsd
    Object.assign(samples, {
      lockWaitUs,
      reserveUs,
      settleUs,
      recoveryUs,
      storageBytes: await postgresStorageBytes(pool),
    })
  }

  if (pool) {
    await pool.end()
    activePool = null
  }
  if (!checks.pass) throw new Error('worker correctness self-check failed')
  process.stdout.write(`${JSON.stringify({ sdk: 'javascript', variant: args.variant, samples, checks })}\n`)
}

try {
  // Keep the worker JSON-only on stdout so the harness can hash and verify it.
  const originalWarn = console.warn
  console.warn = (...values) => console.error(...values)
  await main()
  console.warn = originalWarn
} catch (error) {
  if (activePool) await activePool.end().catch(() => undefined)
  console.error(`G5d JavaScript worker failed: ${error instanceof Error ? error.message : String(error)}`)
  process.exitCode = 1
}
