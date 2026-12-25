import { writeFileSync } from 'node:fs'
import { performance } from 'node:perf_hooks'
import {
  FileStrictBudgetStore,
  InMemoryStrictBudgetStore,
} from '../../packages/gavio-js/dist/esm/interceptors/governance/index.js'

const LIMITS = [{ scope: 'tenant:governance-store-bench', capUsd: '100000.00' }]

function parseArgs(argv) {
  const result = {}
  for (let index = 0; index < argv.length; index += 2) {
    const key = argv[index]
    if (!key?.startsWith('--') || argv[index + 1] === undefined) {
      throw new Error(`expected a flag and value near ${key ?? 'end of arguments'}`)
    }
    result[key.slice(2)] = argv[index + 1]
  }
  return {
    journal: result.journal,
    out: result.out,
    warmup: Number(result.warmup ?? 100),
    iterations: Number(result.iterations ?? 1000),
    seed: Number(result.seed ?? 271828),
    restart: Number(result.restart),
  }
}

function makeRandom(seed) {
  let state = seed >>> 0
  return () => {
    state ^= state << 13
    state ^= state >>> 17
    state ^= state << 5
    return (state >>> 0) / 0x1_0000_0000
  }
}

function percentile(samples, quantile) {
  const ordered = [...samples].sort((a, b) => a - b)
  const index = Math.max(0, Math.min(ordered.length - 1, Math.ceil(ordered.length * quantile) - 1))
  return ordered[index]
}

function formatUsd(units) {
  return `${units / 1_000_000_000_000n}.${String(units % 1_000_000_000_000n).padStart(12, '0')}`
}

function measurePair(store, reservationId) {
  const start = performance.now()
  const reserve = store.reserve(reservationId, LIMITS, '0.01')
  const settlement = reserve.accepted ? store.settle(reservationId, '0.005') : null
  const elapsedUs = (performance.now() - start) * 1000
  const passed = reserve.accepted && settlement?.status === 'settled'
  return {
    elapsedUs,
    passed,
    failure: passed ? null : `reserve=${reserve.reason}, settlement=${settlement?.status ?? null}`,
  }
}

function summarize(variant, values, successfulPairs, totals) {
  const median = percentile(values, 0.5)
  return {
    variant,
    samplesUs: values,
    p50Us: median,
    p95Us: percentile(values, 0.95),
    p99Us: percentile(values, 0.99),
    medianThroughputPairsPerSecond: 1_000_000 / median,
    checks: {
      successfulReservationSettlementPairs: successfulPairs,
      settledUsd: totals.settledUsd,
      reservedUsd: totals.reservedUsd,
    },
  }
}

function main() {
  const args = parseArgs(process.argv.slice(2))
  if (!args.journal || !args.out || !Number.isInteger(args.restart) || args.restart < 0) {
    throw new Error('--journal, --out, and a non-negative --restart are required')
  }
  if (!Number.isInteger(args.warmup) || args.warmup < 0 || !Number.isInteger(args.iterations) || args.iterations < 1) {
    throw new Error('warmup must be non-negative and iterations must be positive integers')
  }

  const memory = new InMemoryStrictBudgetStore()
  const durable = new FileStrictBudgetStore(args.journal)
  const random = makeRandom(args.seed + args.restart * 104729)
  const values = { 'in-memory': [], 'file-journal': [] }
  const successfulPairs = { 'in-memory': 0, 'file-journal': 0 }
  const failures = []

  for (let pairIndex = 0; pairIndex < args.warmup + args.iterations; pairIndex += 1) {
    const order = random() < 0.5 ? ['in-memory', 'file-journal'] : ['file-journal', 'in-memory']
    for (const variant of order) {
      const store = variant === 'in-memory' ? memory : durable
      const result = measurePair(store, `${variant}-${args.restart}-${pairIndex}`)
      if (!result.passed) {
        failures.push(`${variant} pair ${pairIndex}: ${result.failure}`)
        continue
      }
      successfulPairs[variant] += 1
      if (pairIndex >= args.warmup) values[variant].push(result.elapsedUs)
    }
  }

  const expectedSettled = formatUsd(BigInt(args.warmup + args.iterations) * 5_000_000_000n)
  const totals = {
    'in-memory': memory.totals(LIMITS[0].scope),
    'file-journal': durable.totals(LIMITS[0].scope),
  }
  for (const variant of Object.keys(values)) {
    if (totals[variant].settledUsd !== expectedSettled || totals[variant].reservedUsd !== '0.000000000000') {
      failures.push(`${variant} totals mismatch: ${JSON.stringify(totals[variant])}`)
    }
    if (values[variant].length !== args.iterations) {
      failures.push(`${variant} captured ${values[variant].length} samples, expected ${args.iterations}`)
    }
  }

  const output = {
    schemaVersion: 1,
    benchmark: 'governance-store-round-trip',
    sdk: 'javascript',
    restart: args.restart,
    seed: args.seed,
    warmup: args.warmup,
    iterations: args.iterations,
    workload: {
      scope: LIMITS[0].scope,
      capUsd: LIMITS[0].capUsd,
      requestUpperBoundUsd: '0.01',
      actualUsd: '0.005',
      operation: 'reserve plus settle',
      providerDispatches: 0,
      orderRandomizedWithinPairedBlocks: true,
      journalGuarantee: 'same-host local POSIX filesystem',
    },
    variants: [
      summarize('in-memory', values['in-memory'], successfulPairs['in-memory'], totals['in-memory']),
      summarize('file-journal', values['file-journal'], successfulPairs['file-journal'], totals['file-journal']),
    ],
    pass: failures.length === 0,
    failures,
  }
  writeFileSync(args.out, `${JSON.stringify(output, null, 2)}\n`)
  if (failures.length) {
    for (const failure of failures) process.stderr.write(`${failure}\n`)
    process.exitCode = 1
  }
}

main()
