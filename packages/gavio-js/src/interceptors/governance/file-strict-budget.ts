/** Same-host, cross-process strict-budget journal for a local POSIX filesystem. */

import {
  closeSync,
  constants,
  fsyncSync,
  ftruncateSync,
  mkdirSync,
  openSync,
  readFileSync,
  rmdirSync,
  writeSync,
} from 'node:fs'
import { resolve } from 'node:path'
import {
  InMemoryStrictBudgetStore,
  type StrictBudgetLimit,
  type StrictBudgetReservationRecord,
  type StrictBudgetReserveResult,
  type StrictBudgetSettlementResult,
  type StrictBudgetStore,
  type StrictBudgetTotals,
} from './strict-budget.js'

const JOURNAL_MAGIC = 'GAVIO-STRICT-BUDGET'
const JOURNAL_VERSION = '1'
const DEFAULT_LOCK_TIMEOUT_MS = 5_000
const SLEEP_CELL = new Int32Array(new SharedArrayBuffer(4))

export interface FileStrictBudgetStoreOptions {
  /** How long to wait for another process to finish a journal transaction. */
  lockTimeoutMs?: number
  /** Receives elapsed microseconds after the journal lock has been acquired. */
  onLockWaitUs?: (waitUs: number) => void
}

/**
 * Append-only, restart-safe store shared by SDKs using the same resolved path.
 * The lock uses atomic directory creation and is intended for same-host local
 * POSIX filesystems. It does not claim network-filesystem or multi-host safety.
 */
export class FileStrictBudgetStore implements StrictBudgetStore {
  readonly filePath: string
  private readonly lockPath: string
  private readonly lockTimeoutMs: number
  private readonly onLockWaitUs: ((waitUs: number) => void) | undefined

  constructor(filePath: string, options: FileStrictBudgetStoreOptions = {}) {
    if (typeof filePath !== 'string' || filePath.trim() === '') {
      throw new TypeError('filePath must be a non-empty path')
    }
    const lockTimeoutMs = options.lockTimeoutMs ?? DEFAULT_LOCK_TIMEOUT_MS
    if (!Number.isInteger(lockTimeoutMs) || lockTimeoutMs < 1) {
      throw new TypeError('lockTimeoutMs must be a positive integer')
    }
    this.filePath = resolve(filePath)
    this.lockPath = `${this.filePath}.lock`
    this.lockTimeoutMs = lockTimeoutMs
    this.onLockWaitUs = options.onLockWaitUs
  }

  reserve(
    reservationId: string,
    limits: readonly StrictBudgetLimit[],
    requestUpperBoundUsd: string,
  ): StrictBudgetReserveResult {
    return this.withStore((store) => {
      const before = store.reservation(reservationId)
      const result = store.reserve(reservationId, limits, requestUpperBoundUsd)
      const after = store.reservation(reservationId)
      if (!before && after) this.append(after)
      return result
    })
  }

  release(reservationId: string): boolean {
    return this.withStore((store) => {
      const before = store.reservation(reservationId)
      const released = store.release(reservationId)
      const after = store.reservation(reservationId)
      if (before?.status === 'reserved' && after?.status === 'released') this.append(after)
      return released
    })
  }

  settle(reservationId: string, actualUsd: string): StrictBudgetSettlementResult {
    return this.withStore((store) => {
      const result = store.settle(reservationId, actualUsd)
      if (!result.replayed) {
        const record = store.reservation(reservationId)
        if (!record) throw new Error(`settled reservation ${reservationId} disappeared`)
        this.append(record)
      }
      return result
    })
  }

  totals(scope: string): StrictBudgetTotals {
    return this.withStore((store) => store.totals(scope))
  }

  reservation(reservationId: string): StrictBudgetReservationRecord | undefined {
    return this.withStore((store) => store.reservation(reservationId))
  }

  private withStore<T>(operation: (store: InMemoryStrictBudgetStore) => T): T {
    return this.withLock(() => {
      const records = this.readRecords()
      const store = restoreStore(records)
      return operation(store)
    })
  }

  private withLock<T>(operation: () => T): T {
    const waitStarted = performance.now()
    const deadline = Date.now() + this.lockTimeoutMs
    while (true) {
      try {
        mkdirSync(this.lockPath, { mode: 0o700 })
        break
      } catch (error) {
        if (!isAlreadyExists(error)) throw error
        if (Date.now() >= deadline) {
          throw new Error(
            `strict budget journal lock timed out at ${this.lockPath}; verify no owner is active before removing a stale lock`,
          )
        }
        Atomics.wait(SLEEP_CELL, 0, 0, 10)
      }
    }
    try {
      this.onLockWaitUs?.((performance.now() - waitStarted) * 1000)
      return operation()
    } finally {
      rmdirSync(this.lockPath)
    }
  }

  private readRecords(): StrictBudgetReservationRecord[] {
    let data: Buffer
    try {
      data = readFileSync(this.filePath)
    } catch (error) {
      if (isMissing(error)) return []
      throw error
    }
    if (data.length === 0) return []
    const lastNewline = data.lastIndexOf(0x0a)
    if (lastNewline !== data.length - 1) {
      const fd = openSync(this.filePath, constants.O_RDWR)
      try {
        ftruncateSync(fd, lastNewline + 1)
        fsyncSync(fd)
      } finally {
        closeSync(fd)
      }
      data = data.subarray(0, lastNewline + 1)
    }
    const text = data.toString('utf8')
    const lines = text.slice(0, -1).split('\n')
    return lines.map((line, index) => decodeRecord(line, index + 1))
  }

  private append(record: StrictBudgetReservationRecord): void {
    const line = Buffer.from(`${encodeRecord(record)}\n`, 'utf8')
    const fd = openSync(this.filePath, constants.O_WRONLY | constants.O_APPEND | constants.O_CREAT, 0o600)
    try {
      let offset = 0
      while (offset < line.length) {
        const written = writeSync(fd, line, offset, line.length - offset, null)
        if (written <= 0) throw new Error('strict budget journal append made no progress')
        offset += written
      }
      fsyncSync(fd)
    } finally {
      closeSync(fd)
    }
  }
}

function restoreStore(records: readonly StrictBudgetReservationRecord[]): InMemoryStrictBudgetStore {
  const store = new InMemoryStrictBudgetStore()
  for (const record of records) {
    const before = store.reservation(record.reservationId)
    if (!before) {
      if (record.status !== 'reserved' && record.status !== 'denied') {
        throw new Error(`invalid first journal state ${record.status} for ${record.reservationId}`)
      }
      const result = store.reserve(record.reservationId, record.scopes, record.requestUpperBoundUsd)
      const restored = store.reservation(record.reservationId)
      if (!restored || (record.status === 'reserved' && !result.accepted) ||
          (record.status === 'denied' && (result.accepted || result.reason !== 'cap_exceeded'))) {
        throw new Error(`strict budget journal admission replay failed for ${record.reservationId}`)
      }
      if (!sameScopes(restored.scopes, record.scopes) || restored.requestUpperBoundUsd !== record.requestUpperBoundUsd) {
        throw new Error(`strict budget journal admission differs for ${record.reservationId}`)
      }
      continue
    }
    if (before.status !== 'reserved' || before.requestUpperBoundUsd !== record.requestUpperBoundUsd ||
        !sameScopes(before.scopes, record.scopes)) {
      throw new Error(`invalid strict budget journal transition for ${record.reservationId}`)
    }
    if (record.status === 'released') {
      if (!store.release(record.reservationId)) throw new Error(`could not replay release for ${record.reservationId}`)
    } else if (record.status === 'settled' || record.status === 'breached') {
      if (record.actualUsd === null) throw new Error(`missing actual USD in ${record.status} record ${record.reservationId}`)
      const settlement = store.settle(record.reservationId, record.actualUsd)
      if (settlement.status !== record.status) throw new Error(`settlement replay differs for ${record.reservationId}`)
    } else {
      throw new Error(`invalid strict budget journal transition ${record.status} for ${record.reservationId}`)
    }
  }
  return store
}

function encodeRecord(record: StrictBudgetReservationRecord): string {
  const fields = [
    JOURNAL_MAGIC,
    JOURNAL_VERSION,
    record.status,
    encodeText(record.reservationId),
    record.requestUpperBoundUsd,
    record.actualUsd ?? '-',
    record.reason === null ? '-' : encodeText(record.reason),
    String(record.scopes.length),
  ]
  for (const scope of record.scopes) fields.push(encodeText(scope.scope), scope.capUsd)
  return fields.join('\t')
}

/** Internal G5d fixture helper that uses the SDK's canonical journal encoder. */
export function encodeStrictBudgetJournalRecordForBenchmark(
  record: StrictBudgetReservationRecord,
): string {
  return encodeRecord(record)
}

function decodeRecord(line: string, lineNumber: number): StrictBudgetReservationRecord {
  const fields = line.split('\t')
  const count = Number(fields[7])
  if (fields[0] !== JOURNAL_MAGIC || fields[1] !== JOURNAL_VERSION ||
      !Number.isSafeInteger(count) || count < 0 || fields.length !== 8 + count * 2) {
    throw new Error(`invalid strict budget journal record at line ${lineNumber}`)
  }
  const status = fields[2]
  if (!['reserved', 'settled', 'breached', 'released', 'denied'].includes(status!)) {
    throw new Error(`invalid strict budget journal status at line ${lineNumber}`)
  }
  const requestUpperBoundUsd = fields[4]!
  validateUsd(requestUpperBoundUsd, lineNumber)
  const actualUsd = fields[5] === '-' ? null : fields[5]!
  if (actualUsd !== null) validateUsd(actualUsd, lineNumber)
  const scopes: StrictBudgetLimit[] = []
  for (let index = 0; index < count; index++) {
    const scope = decodeText(fields[8 + index * 2]!, lineNumber)
    const capUsd = fields[9 + index * 2]!
    validateUsd(capUsd, lineNumber)
    scopes.push({ scope, capUsd })
  }
  return {
    reservationId: decodeText(fields[3]!, lineNumber),
    status: status as StrictBudgetReservationRecord['status'],
    requestUpperBoundUsd,
    actualUsd,
    scopes,
    reason: fields[6] === '-' ? null : decodeText(fields[6]!, lineNumber),
  }
}

function encodeText(value: string): string {
  return Buffer.from(value, 'utf8').toString('base64url')
}

function decodeText(value: string, lineNumber: number): string {
  try {
    const decoded = Buffer.from(value, 'base64url').toString('utf8')
    if (encodeText(decoded) !== value) throw new Error('non-canonical base64url')
    return decoded
  } catch (error) {
    throw new Error(`invalid encoded text at strict budget journal line ${lineNumber}`, { cause: error })
  }
}

function validateUsd(value: string, lineNumber: number): void {
  if (!/^(?:0|[1-9]\d*)(?:\.\d{1,12})?$/.test(value)) {
    throw new Error(`invalid USD amount at strict budget journal line ${lineNumber}`)
  }
}

function sameScopes(left: readonly StrictBudgetLimit[], right: readonly StrictBudgetLimit[]): boolean {
  return left.length === right.length && left.every((item, index) =>
    item.scope === right[index]?.scope && item.capUsd === right[index]?.capUsd)
}

function isAlreadyExists(error: unknown): boolean {
  return typeof error === 'object' && error !== null && 'code' in error && error.code === 'EEXIST'
}

function isMissing(error: unknown): boolean {
  return typeof error === 'object' && error !== null && 'code' in error && error.code === 'ENOENT'
}
