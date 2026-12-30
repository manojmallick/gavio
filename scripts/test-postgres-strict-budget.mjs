import { createRequire } from 'node:module'
import { spawn } from 'node:child_process'
import { mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const databaseUrl = process.env.GAVIO_TEST_DATABASE_URL
if (!databaseUrl) {
  throw new Error('Set GAVIO_TEST_DATABASE_URL to run the PostgreSQL strict-budget checks')
}

const requireFromJsPackage = createRequire(join(root, 'packages/gavio-js/package.json'))
const { Pool } = requireFromJsPackage('pg')
const schema = `gavio_gov10_${process.pid}_${Date.now()}`
const adminPool = new Pool({ connectionString: databaseUrl, max: 1 })
const scopedPool = new Pool({ connectionString: databaseUrl, options: `-c search_path=${schema}`, max: 2 })
let schemaCreated = false

try {
  await adminPool.query(`CREATE SCHEMA "${schema}"`)
  schemaCreated = true
  await scopedPool.query(
    await readFile(join(root, 'schemas/postgres/V001__strict_budget_reservations.sql'), 'utf8'),
  )
  const sharedEnv = {
    ...process.env,
    GAVIO_TEST_DATABASE_URL: databaseUrl,
    GAVIO_TEST_POSTGRES_SCHEMA: schema,
  }

  await run('Python PostgreSQL integration tests', process.env.PYTHON ?? 'python3', [
    '-m',
    'pytest',
    'tests/integration/test_postgres_strict_budget.py',
    '-q',
  ], join(root, 'packages/gavio-py'), sharedEnv)
  await run('JavaScript PostgreSQL integration tests', process.execPath, [
    'node_modules/vitest/vitest.mjs',
    'run',
    'tests/integration/postgres-strict-budget.test.ts',
  ], join(root, 'packages/gavio-js'), sharedEnv)
  await run('Java PostgreSQL integration tests', 'mvn', [
    '-B',
    '-q',
    '-pl',
    'gavio-interceptor-governance',
    '-am',
    '-Dtest=PostgresStrictBudgetStoreTest',
    '-Dsurefire.failIfNoSpecifiedTests=false',
    'test',
  ], join(root, 'packages/gavio-java'), sharedEnv)

  const barrier = await mkdtemp(join(tmpdir(), 'gavio-postgres-budget-'))
  const sharedScope = `cross-sdk:${schema}`
  const workerEnv = {
    ...sharedEnv,
    GAVIO_TEST_SHARED_SCOPE: sharedScope,
    GAVIO_TEST_BARRIER_DIR: barrier,
  }
  const workers = [
    launch('Python shared-store worker', process.env.PYTHON ?? 'python3', [
      'tests/integration/postgres_budget_worker.py',
    ], join(root, 'packages/gavio-py'), workerEnv),
    launch('JavaScript shared-store worker', process.execPath, [
      'tests/integration/postgres-budget-worker.mjs',
    ], join(root, 'packages/gavio-js'), workerEnv),
    launch('Java shared-store worker', 'mvn', [
      '-B',
      '-q',
      '-pl',
      'gavio-interceptor-governance',
      '-am',
      '-Dtest=PostgresStrictBudgetCrossSdkWorkerTest',
      '-Dsurefire.failIfNoSpecifiedTests=false',
      'test',
    ], join(root, 'packages/gavio-java'), workerEnv),
  ]
  const completion = Promise.all(workers.map((worker) => worker.result))
  try {
    await Promise.race([waitForWorkers(barrier), completion])
    await writeFile(join(barrier, 'go'), 'go', 'utf8')
    const outputs = await completion
    for (const output of outputs) if (output.trim()) process.stdout.write(`${output.trim()}\n`)
  } catch (error) {
    for (const worker of workers) worker.child.kill('SIGTERM')
    await Promise.allSettled(workers.map((worker) => worker.result))
    throw error
  } finally {
    await rm(barrier, { recursive: true, force: true })
  }

  const baselineTree = process.env.GAVIO_G5D_BASELINE_TREE
  if (!baselineTree) throw new Error('Set GAVIO_G5D_BASELINE_TREE for the Python G5d smoke')
  const g5dRunDir = await mkdtemp(join(tmpdir(), 'gavio-g5d-postgres-'))
  try {
    const g5dBundle = join(g5dRunDir, 'python-shared-budget-smoke.json')
    await run('Python G5d shared-budget process smoke', process.env.PYTHON ?? 'python3', [
      join(root, 'benchmarks/g5d/process_runner.py'),
      '--baseline-tree',
      baselineTree,
      '--candidate-tree',
      root,
      '--variant',
      'candidate-shared-budget',
      '--output',
      g5dBundle,
      '--restarts',
      '2',
      '--warmup',
      '1',
      '--observations',
      '2',
    ], root, sharedEnv)
    await run('Validate Python G5d shared-budget process smoke', process.env.PYTHON ?? 'python3', [
      join(root, 'benchmarks/g5d/validate.py'),
      g5dBundle,
    ], root, sharedEnv)
  } finally {
    await rm(g5dRunDir, { recursive: true, force: true })
  }

  const jsG5dRunDir = await mkdtemp(join(tmpdir(), 'gavio-g5d-js-postgres-'))
  try {
    const jsG5dBundle = join(jsG5dRunDir, 'javascript-process-smoke.json')
    await run('JavaScript G5d process smoke', process.execPath, [
      join(root, 'benchmarks/g5d/javascript_process_runner.mjs'),
      '--baseline-tree',
      baselineTree,
      '--candidate-tree',
      root,
      '--output',
      jsG5dBundle,
      '--restarts',
      '2',
      '--warmup',
      '1',
      '--observations',
      '2',
    ], root, sharedEnv)
  } finally {
    await rm(jsG5dRunDir, { recursive: true, force: true })
  }

  const javaG5dRunDir = await mkdtemp(join(tmpdir(), 'gavio-g5d-java-postgres-'))
  try {
    const javaG5dBundle = join(javaG5dRunDir, 'java-process-smoke.json')
    await run('Java G5d process smoke', process.env.PYTHON ?? 'python3', [
      join(root, 'benchmarks/g5d/java_process_runner.py'),
      '--baseline-tree',
      baselineTree,
      '--candidate-tree',
      root,
      '--output',
      javaG5dBundle,
      '--restarts',
      '2',
      '--warmup',
      '1',
      '--observations',
      '2',
    ], root, sharedEnv)
  } finally {
    await rm(javaG5dRunDir, { recursive: true, force: true })
  }

  const statusResult = await scopedPool.query(
    `SELECT reservation.status, count(*)::text AS count
     FROM gavio_strict_budget_reservations AS reservation
     JOIN gavio_strict_budget_reservation_scopes AS reservation_scope
       ON reservation_scope.reservation_id = reservation.reservation_id
     WHERE reservation_scope.scope = $1 AND reservation.reservation_id LIKE 'cross-%'
     GROUP BY reservation.status`,
    [sharedScope],
  )
  const counts = Object.fromEntries(statusResult.rows.map((row) => [row.status, Number(row.count)]))
  const totalsResult = await scopedPool.query(
    `SELECT settled_units::text AS settled, reserved_units::text AS reserved
     FROM gavio_strict_budget_totals WHERE scope = $1`,
    [sharedScope],
  )
  const totals = totalsResult.rows[0]
  if (counts.reserved !== 2 || counts.denied !== 1 || totals?.settled !== '0' || totals?.reserved !== '800000000000') {
    throw new Error(`Cross-SDK shared-cap invariant failed: ${JSON.stringify({ counts, totals })}`)
  }
  process.stdout.write('Cross-SDK PostgreSQL gate passed with two reservations admitted and one denied.\n')
} finally {
  await scopedPool.end()
  if (schemaCreated) await adminPool.query(`DROP SCHEMA "${schema}" CASCADE`)
  await adminPool.end()
}

async function run(title, command, args, cwd, env) {
  process.stdout.write(`${title}\n`)
  const result = launch(title, command, args, cwd, env)
  const output = await result.result
  if (output.trim()) process.stdout.write(`${output.trim()}\n`)
}

function launch(title, command, args, cwd, env) {
  const child = spawn(command, args, { cwd, env, stdio: ['ignore', 'pipe', 'pipe'] })
  let output = ''
  child.stdout.setEncoding('utf8')
  child.stderr.setEncoding('utf8')
  child.stdout.on('data', (chunk) => { output += chunk })
  child.stderr.on('data', (chunk) => { output += chunk })
  const result = new Promise((resolvePromise, rejectPromise) => {
    child.on('error', rejectPromise)
    child.on('close', (code) => {
      if (code === 0) resolvePromise(output)
      else rejectPromise(new Error(`${title} exited ${code}\n${output}`))
    })
  })
  return { child, result }
}

async function waitForWorkers(barrier) {
  const deadline = Date.now() + 30_000
  while (Date.now() < deadline) {
    const files = await readdir(barrier)
    if (['python.ready', 'javascript.ready', 'java.ready'].every((name) => files.includes(name))) return
    await new Promise((resolvePromise) => setTimeout(resolvePromise, 20))
  }
  throw new Error('Cross-SDK workers did not reach the shared PostgreSQL barrier')
}
