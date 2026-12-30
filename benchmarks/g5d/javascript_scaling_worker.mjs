#!/usr/bin/env node
/** Run one JavaScript G5d file-journal scaling condition. */

import { createHash } from 'node:crypto'
import { mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { cpus } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { Worker, isMainThread, parentPort, workerData } from 'node:worker_threads'
import process from 'node:process'

const ROOT = resolve(fileURLToPath(new URL('../..', import.meta.url)))
const GOVERNANCE_MODULE = pathToFileURL(join(
  ROOT,
  'packages/gavio-js/dist/esm/interceptors/governance/index.js',
)).href
const JOURNAL_MODULE = pathToFileURL(join(
  ROOT,
  'packages/gavio-js/dist/esm/interceptors/governance/file-strict-budget.js',
)).href
const { FileStrictBudgetStore } = await import(GOVERNANCE_MODULE)
const { encodeStrictBudgetJournalRecordForBenchmark } = await import(JOURNAL_MODULE)

const SCOPE = 'tenant:g5d-journal-scaling'
const CAP_USD = '1000000000.000000000000'
const UPPER_USD = '0.010000000000'
const ACTUAL_USD = '0.005000000000'

function parseArgs(argv) {
  const values = {}
  for (let index = 0; index < argv.length; index += 2) {
    const option = argv[index]
    const value = argv[index + 1]
    if (!option?.startsWith('--') || value === undefined || value.startsWith('--')) {
      throw new Error(`invalid option near ${option ?? ''}`)
    }
    values[option.slice(2)] = value
  }
  const args = {
    entries: Number(values.entries),
    workers: Number(values.workers),
    iterations: Number(values.iterations),
    runDir: resolve(values['run-dir'] ?? ''),
  }
  if (!Number.isInteger(args.entries) || args.entries < 0) throw new Error('entries must be a non-negative integer')
  for (const key of ['workers', 'iterations']) {
    if (!Number.isInteger(args[key]) || args[key] < 1) throw new Error(`${key} must be a positive integer`)
  }
  if (values['run-dir'] === undefined) throw new Error('--run-dir is required')
  return args
}

function encodeUsdUnits(value) {
  const [whole, fraction = ''] = value.split('.')
  return BigInt(whole) * 1_000_000_000_000n + BigInt(fraction.padEnd(12, '0'))
}

function formatUsdUnits(value) {
  const whole = value / 1_000_000_000_000n
  const fraction = String(value % 1_000_000_000_000n).padStart(12, '0')
  return `${whole}.${fraction}`
}

function seedJournal(path, entries) {
  const scope = [{ scope: SCOPE, capUsd: CAP_USD }]
  const lines = []
  for (let index = 0; index < entries; index += 1) {
    const reservationId = `g5d-seed-${String(index).padStart(6, '0')}`
    const base = {
      reservationId,
      requestUpperBoundUsd: UPPER_USD,
      scopes: scope,
      reason: null,
    }
    lines.push(encodeStrictBudgetJournalRecordForBenchmark({
      ...base, status: 'reserved', actualUsd: null,
    }))
    lines.push(encodeStrictBudgetJournalRecordForBenchmark({
      ...base, status: 'settled', actualUsd: ACTUAL_USD,
    }))
  }
  writeFileSync(path, lines.length ? `${lines.join('\n')}\n` : '', 'utf8')
}

async function workerThread() {
  const { path, workerIndex, workers, iterations, barrierBuffer } = workerData
  const lockWaitUs = []
  const store = new FileStrictBudgetStore(path, {
    lockTimeoutMs: 3_600_000,
    onLockWaitUs: (waitUs) => lockWaitUs.push(waitUs),
  })
  const barrier = new Int32Array(barrierBuffer)
  const arrived = Atomics.add(barrier, 0, 1) + 1
  if (arrived === workers) Atomics.notify(barrier, 0, workers)
  else while (Atomics.load(barrier, 0) < workers) Atomics.wait(barrier, 0, arrived)

  const reserveUs = []
  const settleUs = []
  const tailLatencyUs = []
  for (let iteration = 0; iteration < iterations; iteration += 1) {
    const reservationId = `g5d-run-${workerData.entries}-${workers}-${workerIndex}-${iteration}`
    const pairStarted = process.hrtime.bigint()
    let waitIndex = lockWaitUs.length
    let operationStarted = process.hrtime.bigint()
    const reserveResult = store.reserve(reservationId, [{ scope: SCOPE, capUsd: CAP_USD }], UPPER_USD)
    const reserveElapsedUs = Number(process.hrtime.bigint() - operationStarted) / 1_000
    const reserveWaitUs = lockWaitUs[waitIndex]
    if (!reserveResult.accepted || reserveWaitUs === undefined) {
      throw new Error(`reservation failed or lock timing was absent for ${reservationId}`)
    }
    reserveUs.push(Math.max(0, reserveElapsedUs - reserveWaitUs))

    waitIndex = lockWaitUs.length
    operationStarted = process.hrtime.bigint()
    const settleResult = store.settle(reservationId, ACTUAL_USD)
    const settleElapsedUs = Number(process.hrtime.bigint() - operationStarted) / 1_000
    const settleWaitUs = lockWaitUs[waitIndex]
    if (settleResult.status !== 'settled' || settleWaitUs === undefined) {
      throw new Error(`settlement failed or lock timing was absent for ${reservationId}`)
    }
    settleUs.push(Math.max(0, settleElapsedUs - settleWaitUs))
    tailLatencyUs.push(Number(process.hrtime.bigint() - pairStarted) / 1_000)
  }
  return { lockWaitUs, reserveUs, settleUs, tailLatencyUs }
}

async function runCase(args) {
  mkdirSync(args.runDir, { recursive: true })
  const journalPath = join(args.runDir, 'strict-budget.journal')
  seedJournal(journalPath, args.entries)
  const initialStorageBytes = statSync(journalPath).size
  const store = new FileStrictBudgetStore(journalPath, { lockTimeoutMs: 3_600_000 })
  const recoveryStarted = process.hrtime.bigint()
  const recoveredTotals = store.totals(SCOPE)
  const recoveryUs = Number(process.hrtime.bigint() - recoveryStarted) / 1_000
  const expectedBefore = formatUsdUnits(encodeUsdUnits(ACTUAL_USD) * BigInt(args.entries))
  if (recoveredTotals.settledUsd !== expectedBefore || recoveredTotals.reservedUsd !== '0.000000000000') {
    throw new Error('recovered journal totals differ from the seeded fixture')
  }

  const barrierBuffer = new SharedArrayBuffer(Int32Array.BYTES_PER_ELEMENT)
  const elapsedStarted = process.hrtime.bigint()
  const results = await Promise.all(Array.from({ length: args.workers }, async (_, workerIndex) => {
    const worker = new Worker(new URL(import.meta.url), {
      workerData: {
        path: journalPath,
        entries: args.entries,
        workerIndex,
        workers: args.workers,
        iterations: args.iterations,
        barrierBuffer,
      },
    })
    return new Promise((resolveWorker, rejectWorker) => {
      worker.once('message', (result) => {
        if (result?.error) rejectWorker(new Error(result.error))
        else resolveWorker(result)
      })
      worker.once('error', rejectWorker)
      worker.once('exit', (code) => {
        if (code !== 0) rejectWorker(new Error(`scaling worker exited with status ${code}`))
      })
    })
  }))
  const elapsedSeconds = Number(process.hrtime.bigint() - elapsedStarted) / 1_000_000_000
  const samples = Object.fromEntries(
    ['lockWaitUs', 'reserveUs', 'settleUs', 'tailLatencyUs'].map((metric) => [
      metric,
      results.flatMap((result) => result[metric]),
    ]),
  )
  const sampleCount = args.workers * args.iterations
  const finalTotals = store.totals(SCOPE)
  const expectedAfter = formatUsdUnits(encodeUsdUnits(ACTUAL_USD) * BigInt(args.entries + sampleCount))
  if (finalTotals.settledUsd !== expectedAfter || finalTotals.reservedUsd !== '0.000000000000') {
    throw new Error('completed journal totals differ from the measured pairs')
  }
  const storageBytes = statSync(journalPath).size
  const journalSha256 = `sha256:${createHash('sha256').update(readFileSync(journalPath)).digest('hex')}`
  return {
    sdk: 'javascript',
    journalEntries: args.entries,
    workers: args.workers,
    iterationsPerWorker: args.iterations,
    sampleCount,
    wallSeconds: elapsedSeconds,
    recoveryUs,
    storageBytes,
    storageGrowthBytes: storageBytes - initialStorageBytes,
    throughputPerSecond: elapsedSeconds ? sampleCount / elapsedSeconds : 0,
    samples: {
      ...samples,
      recoveryUs,
      storageBytes,
      storageGrowthBytes: storageBytes - initialStorageBytes,
      throughputPerSecond: elapsedSeconds ? sampleCount / elapsedSeconds : 0,
    },
    checks: {
      pass: true,
      seedEntriesRecovered: args.entries,
      completedPairs: sampleCount,
      settledUsd: finalTotals.settledUsd,
      reservedUsd: finalTotals.reservedUsd,
      journalSha256,
    },
  }
}

if (!isMainThread) {
  try {
    parentPort.postMessage(await workerThread())
  } catch (error) {
    parentPort.postMessage({ error: error instanceof Error ? error.message : String(error) })
    process.exitCode = 1
  }
} else {
  try {
    const result = await runCase(parseArgs(process.argv.slice(2)))
    process.stdout.write(`${JSON.stringify(result)}\n`)
  } catch (error) {
    console.error(`JavaScript scaling worker failed: ${error instanceof Error ? error.message : String(error)}`)
    process.exitCode = 1
  }
}
