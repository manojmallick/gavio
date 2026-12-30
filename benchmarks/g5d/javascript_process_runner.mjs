#!/usr/bin/env node
/** Run paired G5d smoke processes for the JavaScript SDK. */

import { createHash, randomUUID } from 'node:crypto'
import { cpus } from 'node:os'
import { spawnSync } from 'node:child_process'
import { mkdtemp, mkdir, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '../..')
const WORKER = fileURLToPath(new URL('./javascript_worker.mjs', import.meta.url))
const SPEC = JSON.parse(await readFile(join(ROOT, 'benchmarks/g5d/spec.json'), 'utf8'))
const SMOKE_VARIANTS = [
  'direct-mock',
  'candidate-metadata-only',
  'candidate-durable-local-audit',
  'candidate-shared-budget',
  'candidate-streaming',
]
const MESSAGES = [{ role: 'user', content: 'g5d fixed input' }]
const MODEL = 'gpt-4o-mini'
const RESPONSE = 'g5d fixed response'

function parseArgs(argv) {
  const result = { variants: [] }
  const scalar = new Set(['baseline-tree', 'candidate-tree', 'output', 'seed', 'restarts', 'warmup', 'observations', 'timeout-seconds'])
  for (let index = 0; index < argv.length; index += 1) {
    const option = argv[index]
    const name = option?.startsWith('--') ? option.slice(2) : ''
    const value = argv[index + 1]
    if (!name || value === undefined || value.startsWith('--')) throw new Error(`invalid option near ${option ?? ''}`)
    if (name === 'variant') result.variants.push(value)
    else if (scalar.has(name)) result[name] = value
    else throw new Error(`unknown option --${name}`)
    index += 1
  }
  if (!result['baseline-tree'] || !result.output) throw new Error('--baseline-tree and --output are required')
  result['candidate-tree'] ??= ROOT
  result.seed = Number(result.seed ?? SPEC.defaultRun.seed)
  result.restarts = Number(result.restarts ?? 2)
  result.warmup = Number(result.warmup ?? 1)
  result.observations = Number(result.observations ?? 2)
  result['timeout-seconds'] = Number(result['timeout-seconds'] ?? 120)
  if (!result.variants.length) result.variants = [...SMOKE_VARIANTS]
  if (new Set(result.variants).size !== result.variants.length || result.variants.some((item) => !SMOKE_VARIANTS.includes(item))) {
    throw new Error('variants must be unique supported candidate variants')
  }
  for (const [label, value, minimum] of [
    ['seed', result.seed, 0], ['restarts', result.restarts, 1], ['warmup', result.warmup, 0],
    ['observations', result.observations, 1], ['timeout-seconds', result['timeout-seconds'], 1],
  ]) {
    if (!Number.isInteger(value) || value < minimum) throw new Error(`${label} must be an integer >= ${minimum}`)
  }
  return result
}

function gitOutput(tree, ...args) {
  const result = spawnSync('git', ['-C', tree, ...args], { encoding: 'utf8' })
  if (result.status !== 0) throw new Error(`git ${args.join(' ')} failed: ${result.stderr}`)
  return result.stdout.trim()
}

function sourceTreeInfo(tree, label) {
  const resolved = resolve(tree)
  const commit = gitOutput(resolved, 'rev-parse', 'HEAD')
  if (!/^[0-9a-f]{40}$/.test(commit)) throw new Error(`${label} did not resolve to a full commit`)
  const dirty = gitOutput(resolved, 'status', '--porcelain', '--untracked-files=all')
  if (dirty) throw new Error(`${label} source tree must be clean before G5d smoke runs`)
  return { tree: resolved, commit }
}

function balancedSide(seed, domain, identity, restart, restarts) {
  const schedule = Array.from({ length: restarts }, (_, index) => index + 1)
  schedule.sort((left, right) => {
    const leftHash = createHash('sha256').update(`g5d-order-v2\0${domain}\0${seed}\0${identity}\0${left}`).digest()
    const rightHash = createHash('sha256').update(`g5d-order-v2\0${domain}\0${seed}\0${identity}\0${right}`).digest()
    return Buffer.compare(leftHash, rightHash) || left - right
  })
  return schedule.indexOf(restart) < Math.ceil(restarts / 2) ? 0 : 1
}

export function expectedPairOrder(seed, sdk, pairId, restart, restarts) {
  const side = balancedSide(seed, 'baseline-candidate', `${sdk}\0${pairId}`, restart, restarts)
  return side === 0 ? 'baseline-first' : 'candidate-first'
}

export function expectedAaOrder(seed, sdk, restart, restarts) {
  const side = balancedSide(seed, 'identical-binary-aa', sdk, restart, restarts)
  return side === 0 ? 'left-first' : 'right-first'
}

function runWorker(sourceTree, variant, args, runDir, { scope, previousCalls = 0 } = {}) {
  const commandArgs = [
    WORKER,
    '--source-tree', sourceTree,
    '--variant', variant,
    '--warmup', String(args.warmup),
    '--observations', String(args.observations),
    '--run-dir', runDir,
  ]
  if (scope) commandArgs.push('--scope', scope, '--previous-calls', String(previousCalls))
  const environment = { ...process.env }
  const completed = spawnSync(process.execPath, commandArgs, {
    cwd: ROOT,
    env: environment,
    encoding: 'utf8',
    timeout: args['timeout-seconds'] * 1000,
    maxBuffer: 8 * 1024 * 1024,
  })
  if (completed.error) throw completed.error
  if (completed.status !== 0) throw new Error(`${variant} worker failed with status ${completed.status}: ${completed.stderr.slice(-3000)}`)
  let payload
  try {
    payload = JSON.parse(completed.stdout)
  } catch (error) {
    throw new Error(`${variant} worker returned invalid JSON: ${error}`)
  }
  const callCount = args.warmup + args.observations
  if (payload?.checks?.pass !== true || payload.checks.callCount !== callCount || payload.checks.providerDispatches !== callCount) {
    throw new Error(`${variant} worker failed its call-count self-check`)
  }
  if (!Array.isArray(payload.samples?.latencyUs) || payload.samples.latencyUs.length !== args.observations) {
    throw new Error(`${variant} worker returned an incomplete latency sample array`)
  }
  if (variant === 'candidate-shared-budget') {
    for (const metric of ['lockWaitUs', 'reserveUs', 'settleUs']) {
      if (!Array.isArray(payload.samples[metric]) || payload.samples[metric].length !== args.observations) {
        throw new Error(`${variant} worker returned incomplete ${metric} samples`)
      }
    }
    if (payload.checks.reservations !== callCount || payload.checks.settlements !== callCount) {
      throw new Error(`${variant} worker failed its reservation lifecycle check`)
    }
  }
  return payload
}

function attachRunMetadata(payload, metadata) {
  return { ...payload, ...metadata }
}

function canonicalize(value) {
  if (Array.isArray(value)) return value.map(canonicalize)
  if (value !== null && typeof value === 'object') {
    return Object.fromEntries(Object.keys(value).sort().map((key) => [key, canonicalize(value[key])]))
  }
  return value
}

function canonicalJsonDigest(value) {
  return `sha256:${createHash('sha256').update(JSON.stringify(canonicalize(value)), 'utf8').digest('hex')}`
}

function rawSamplesDigest(bundle) {
  return canonicalJsonDigest({
    processRuns: bundle.processRuns,
    aaControls: bundle.aaControls,
    scalingRuns: bundle.scalingRuns,
    scalingPreflight: bundle.scalingPreflight,
  })
}

function fixtureDigest(variants) {
  return canonicalJsonDigest({
    model: MODEL,
    messages: MESSAGES,
    response: RESPONSE,
    mockDelayMs: 0,
    variants,
    sharedBudget: SPEC.sharedBudgetFixture,
  })
}

async function runSmoke(args) {
  const baseline = sourceTreeInfo(args['baseline-tree'], 'baseline')
  const candidate = sourceTreeInfo(args['candidate-tree'], 'candidate')
  const tagCommit = gitOutput(candidate.tree, 'rev-parse', `${SPEC.baselineTag}^{commit}`)
  if (baseline.commit !== tagCommit) throw new Error(`baseline tree is ${baseline.commit}, expected ${SPEC.baselineTag} at ${tagCommit}`)
  if (baseline.commit === candidate.commit) throw new Error('baseline and candidate trees must use different commits')

  const digest = fixtureDigest(args.variants)
  const sharedScope = `g5d:js:${randomUUID()}`
  const processRuns = []
  const aaControls = []
  for (let restart = 1; restart <= args.restarts; restart += 1) {
    for (const pairId of args.variants) {
      const pairOrder = expectedPairOrder(args.seed, 'javascript', pairId, restart, args.restarts)
      const directory = await mkdtemp(join(tmpdir(), 'g5d-js-pair-'))
      try {
        const previousCalls = (restart - 1) * (args.warmup + args.observations)
        const baselineResult = () => runWorker(baseline.tree, 'existing-stable-build', args, join(directory, 'baseline'))
        const candidateResult = () => runWorker(candidate.tree, pairId, args, join(directory, 'candidate'), {
          scope: pairId === 'candidate-shared-budget' ? sharedScope : undefined,
          previousCalls: pairId === 'candidate-shared-budget' ? previousCalls : 0,
        })
        const [basePayload, candidatePayload] = pairOrder === 'baseline-first'
          ? [baselineResult(), candidateResult()]
          : [candidateResult(), baselineResult()]
        const baselinePayload = pairOrder === 'baseline-first' ? basePayload : candidatePayload
        const candidatePayloadOrdered = pairOrder === 'baseline-first' ? candidatePayload : basePayload
        processRuns.push(attachRunMetadata(baselinePayload, {
          sdk: 'javascript', variant: 'existing-stable-build', pairId, restart,
          runSequence: pairOrder === 'baseline-first' ? 1 : 2,
          sourceCommit: baseline.commit, pairOrder, fixtureDigest: digest,
        }))
        processRuns.push(attachRunMetadata(candidatePayloadOrdered, {
          sdk: 'javascript', variant: pairId, pairId, restart,
          runSequence: pairOrder === 'baseline-first' ? 2 : 1,
          sourceCommit: candidate.commit, pairOrder, fixtureDigest: digest,
        }))
      } finally {
        await rm(directory, { recursive: true, force: true })
      }
    }

    const aaOrder = expectedAaOrder(args.seed, 'javascript', restart, args.restarts)
    const aaDir = await mkdtemp(join(tmpdir(), 'g5d-js-aa-'))
    try {
      const first = () => runWorker(baseline.tree, 'existing-stable-build', args, join(aaDir, 'first'))
      const second = () => runWorker(baseline.tree, 'existing-stable-build', args, join(aaDir, 'second'))
      let left
      let right
      if (aaOrder === 'left-first') {
        left = first()
        right = second()
      } else {
        right = second()
        left = first()
      }
      aaControls.push({
        sdk: 'javascript', restart, binaryCommit: baseline.commit, pairOrder: aaOrder,
        leftUs: left.samples.latencyUs, rightUs: right.samples.latencyUs,
      })
    } finally {
      await rm(aaDir, { recursive: true, force: true })
    }
  }

  const bundle = {
    schemaVersion: SPEC.schemaVersion,
    benchmark: SPEC.benchmark,
    manifest: {
      mode: 'smoke', baselineTag: SPEC.baselineTag,
      baselineCommit: baseline.commit, candidateCommit: candidate.commit,
      workingTreeDirty: false, fixtureDigest: digest, rawSamplesDigest: '',
      randomizedPairOrder: true,
      runner: {
        os: process.platform, arch: process.arch, cpuModel: cpus()[0]?.model ?? 'unknown',
        cpuCount: cpus().length,
      },
      runtimeMatrix: { javascript: process.versions.node },
      selectedSdks: ['javascript'], selectedVariants: args.variants,
      seed: args.seed, restarts: args.restarts, warmup: args.warmup,
      observations: args.observations,
    },
    processRuns,
    aaControls,
    scalingRuns: [],
  }
  bundle.manifest.rawSamplesDigest = rawSamplesDigest(bundle)
  return bundle
}

async function main() {
  const args = parseArgs(process.argv.slice(2))
  const bundle = await runSmoke(args)
  const output = resolve(args.output)
  await mkdir(dirname(output), { recursive: true })
  await writeFile(output, `${JSON.stringify(bundle, null, 2)}\n`, 'utf8')
  const digestScript = [
    'import json, sys',
    'from pathlib import Path',
    'from validate import raw_samples_digest',
    'path = Path(sys.argv[1])',
    'bundle = json.loads(path.read_text(encoding="utf-8"))',
    'bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)',
    'path.write_text(json.dumps(bundle, indent=2, sort_keys=True) + "\\n", encoding="utf-8")',
  ].join('; ')
  const digestResult = spawnSync(process.env.PYTHON ?? 'python3', ['-c', digestScript, output], {
    cwd: join(ROOT, 'benchmarks/g5d'), encoding: 'utf8',
  })
  if (digestResult.status !== 0) throw new Error(`Could not calculate canonical G5d digest:\n${digestResult.stderr}`)
  const validator = spawnSync(process.env.PYTHON ?? 'python3', [join(ROOT, 'benchmarks/g5d/validate.py'), output], {
    cwd: ROOT, encoding: 'utf8', maxBuffer: 8 * 1024 * 1024,
  })
  if (validator.status !== 0) throw new Error(`G5d bundle validation failed:\n${validator.stdout}\n${validator.stderr}`)
  process.stdout.write(validator.stdout)
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    await main()
  } catch (error) {
    console.error(`G5d JavaScript smoke failed: ${error instanceof Error ? error.message : String(error)}`)
    process.exitCode = 1
  }
}
