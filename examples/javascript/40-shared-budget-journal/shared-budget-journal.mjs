import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { FileStrictBudgetStore } from 'gavio/interceptors/governance'

const args = process.argv.slice(2)
const limits = [
  { scope: 'tenant:shared-demo', capUsd: '1.00' },
  { scope: 'feature:shared-demo', capUsd: '1.00' },
  { scope: 'task:shared-demo', capUsd: '1.00' },
]
const startGate = process.env.GAVIO_DEMO_START_GATE
if (startGate) {
  writeFileSync(`${startGate}.ready-${process.pid}`, '')
  const deadline = Date.now() + 10_000
  const cell = new Int32Array(new SharedArrayBuffer(4))
  while (!existsSync(startGate)) {
    if (Date.now() >= deadline) throw new Error('timed out waiting for the local test start gate')
    Atomics.wait(cell, 0, 0, 10)
  }
}

function reserve(path, reservationId) {
  const result = new FileStrictBudgetStore(path).reserve(reservationId, limits, '0.30')
  if (!result.accepted) throw new Error(`reservation was not admitted: ${result.reason}`)
  return new FileStrictBudgetStore(path).totals('tenant:shared-demo')
}

function settle(path, reservationId) {
  const store = new FileStrictBudgetStore(path)
  if (store.reservation(reservationId)?.status !== 'reserved') {
    throw new Error(`reservation ${reservationId} is not outstanding`)
  }
  const result = store.settle(reservationId, '0.20')
  if (result.status !== 'settled') throw new Error(`unexpected settlement status ${result.status}`)
  return new FileStrictBudgetStore(path).totals('tenant:shared-demo')
}

function waitForGate(gatePath, readyPath) {
  writeFileSync(readyPath, '')
  const deadline = Date.now() + 10_000
  const cell = new Int32Array(new SharedArrayBuffer(4))
  while (!existsSync(gatePath)) {
    if (Date.now() >= deadline) throw new Error('timed out waiting for the local test schedule')
    Atomics.wait(cell, 0, 0, 5)
  }
}

function runBatch(directory, workerId) {
  const scheduleCount = Number(process.env.GAVIO_DEMO_BATCH_SCHEDULES ?? 0)
  if (!Number.isInteger(scheduleCount) || scheduleCount < 1) {
    throw new Error('GAVIO_DEMO_BATCH_SCHEDULES must be a positive integer')
  }
  for (let schedule = 0; schedule < scheduleCount; schedule++) {
    const gate = join(directory, `schedule-${schedule}.gate`)
    const ready = `${gate}.ready-${process.pid}`
    const done = `${gate}.done-${process.pid}`
    waitForGate(gate, ready)
    const limits = [
      { scope: `tenant:shared-demo|${schedule}`, capUsd: '1.00' },
      { scope: `feature:shared-demo|${schedule}`, capUsd: '1.00' },
      { scope: `task:shared-demo|${schedule}`, capUsd: '1.00' },
    ]
    const result = new FileStrictBudgetStore(join(directory, `schedule-${schedule}.journal`))
      .reserve(`${workerId}-${schedule}`, limits, '0.30')
    writeFileSync(done, '')
    console.log(`schedule-${schedule}: Admission: ${result.accepted ? 'accepted' : `blocked (${result.reason})`}`)
  }
}

if (args.length === 3) {
  const [filePath, reservationId, phase] = args
  if (phase === 'batch') {
    runBatch(resolve(filePath), reservationId)
  } else if (phase === 'reserve') {
    const totals = reserve(resolve(filePath), reservationId)
    console.log(`Reserved USD ${totals.reservedUsd} for ${reservationId}`)
  } else if (phase === 'try-reserve') {
    const result = new FileStrictBudgetStore(resolve(filePath)).reserve(reservationId, limits, '0.30')
    console.log(`Admission: ${result.accepted ? 'accepted' : `blocked (${result.reason})`}`)
  } else if (phase === 'settle') {
    const totals = settle(resolve(filePath), reservationId)
    console.log(`Settled USD ${totals.settledUsd} for ${reservationId}`)
  } else if (phase === 'status') {
    const store = new FileStrictBudgetStore(resolve(filePath))
    const record = store.reservation(reservationId)
    if (!record) throw new Error(`reservation ${reservationId} was not found`)
    const totals = store.totals('tenant:shared-demo')
    console.log(`Journal status: ${record.status}`)
    console.log(`Settled USD ${totals.settledUsd}, reserved USD ${totals.reservedUsd}`)
  } else {
    throw new Error('phase must be reserve, try-reserve, settle, or status')
  }
} else if (args.length === 0) {
  const directory = mkdtempSync(join(tmpdir(), 'gavio-budget-journal-'))
  const path = join(directory, 'budget.journal')
  try {
    const held = reserve(path, 'shared-demo-1')
    console.log(`Reopened journal hold: USD ${held.reservedUsd}`)
    const settled = settle(path, 'shared-demo-1')
    console.log(`Reopened journal settlement: USD ${settled.settledUsd}`)
    console.log(`Reopened journal remaining hold: USD ${settled.reservedUsd}`)
    console.log('Guarantee scope: shared SDK file format, same-host local POSIX filesystem, synthetic amounts')
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
} else {
  throw new Error('usage: script [journal-path reservation-id reserve|settle]')
}
