/**
 * Classifier judge batching benchmark (F-EVAL-10).
 *
 * Compares a suite using one-request adapters with a suite using a batch adapter.
 * Both adapters use the same fixed simulated transport delay and identical
 * requests/responses; this measures call-count and latency overhead, not provider
 * token billing.
 *
 * Requires the built SDK: cd packages/gavio-js && npm ci && npm run build
 * Run from the repository root: node benchmarks/eval-judge-batch/bench.mjs
 */

import { readFileSync } from 'node:fs'
import { performance } from 'node:perf_hooks'

import {
  ClassifierJudge,
  ClassifierJudgeBatchResponse,
  ClassifierJudgeBatchResult,
  ClassifierJudgeResponse,
  EvalSuite,
  PromptRegistry,
  VERSION,
} from '../../packages/gavio-js/dist/esm/index.js'

const CASE_COUNT = Number(process.env.GAVIO_JUDGE_BATCH_CASES ?? 50)
const SAMPLE_COUNT = Number(process.env.GAVIO_JUDGE_BATCH_SAMPLES ?? 5)
const SIMULATED_DELAY_MS = Number(process.env.GAVIO_JUDGE_BATCH_DELAY_MS ?? 5)
const vector = JSON.parse(readFileSync(new URL('../../test-vectors/prompts/registry-evals.json', import.meta.url), 'utf8'))
const registry = new PromptRegistry(vector.templates)
const suite = new EvalSuite({
  id: 'classifier-batch-benchmark',
  cases: Array.from({ length: CASE_COUNT }, (_, index) => ({
    id: `case-${index}`,
    templateId: 'support.reply',
    templateVersion: '2026-07-12',
    variables: { customerName: 'Avery', topic: 'refund status' },
    assertions: [],
    judge: { type: 'classifier', criteria: 'The answer accurately addresses the refund status.' },
  })),
})

const sleep = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds))

function createAdapter(kind) {
  const adapter = { calls: 0 }
  if (kind === 'single') {
    adapter.name = 'single-fixture'
    adapter.judge = async () => {
      adapter.calls += 1
      await sleep(SIMULATED_DELAY_MS)
      return new ClassifierJudgeResponse({ label: 'pass', confidence: 0.99 })
    }
  } else {
    adapter.name = 'batch-fixture'
    adapter.judgeBatch = async (requests) => {
      adapter.calls += 1
      await sleep(SIMULATED_DELAY_MS)
      return new ClassifierJudgeBatchResponse({
        schemaVersion: 'gavio.classifier-judge-batch-response.v1',
        results: requests.map((request) => new ClassifierJudgeBatchResult({
          caseId: request.caseId,
          response: new ClassifierJudgeResponse({ label: 'pass', confidence: 0.99 }),
        })),
      })
    }
  }
  return adapter
}

async function runSample(kind) {
  const adapter = createAdapter(kind)
  const started = performance.now()
  const report = await suite.run(
    registry,
    (_prompt, testCase) => `answer for ${testCase.id}`,
    { judge: new ClassifierJudge([adapter]) },
  )
  const elapsedMs = performance.now() - started
  if (report.passedCases !== CASE_COUNT || report.failedCases !== 0) {
    throw new Error(`${kind} fixture did not pass all ${CASE_COUNT} cases`)
  }
  return { calls: adapter.calls, elapsedMs }
}

function median(values) {
  const sorted = [...values].sort((a, b) => a - b)
  const middle = Math.floor(sorted.length / 2)
  return sorted.length % 2 === 0
    ? (sorted[middle - 1] + sorted[middle]) / 2
    : sorted[middle]
}

const samples = { single: [], batch: [] }
for (let index = 0; index < SAMPLE_COUNT; index += 1) {
  const order = index % 2 === 0 ? ['single', 'batch'] : ['batch', 'single']
  for (const kind of order) samples[kind].push(await runSample(kind))
}

const singleCalls = median(samples.single.map((sample) => sample.calls))
const batchCalls = median(samples.batch.map((sample) => sample.calls))
const singleElapsed = median(samples.single.map((sample) => sample.elapsedMs))
const batchElapsed = median(samples.batch.map((sample) => sample.elapsedMs))
const report = {
  schemaVersion: 'gavio.eval-judge-batch-benchmark.v1',
  gavioVersion: VERSION,
  runtime: { node: process.version, platform: process.platform, architecture: process.arch },
  fixture: {
    source: 'test-vectors/prompts/registry-evals.json',
    caseCount: CASE_COUNT,
    sampleCount: SAMPLE_COUNT,
    simulatedDelayMsPerAdapterCall: SIMULATED_DELAY_MS,
  },
  single: { adapterCallsPerSuite: singleCalls, medianElapsedMs: Number(singleElapsed.toFixed(3)) },
  batch: { adapterCallsPerSuite: batchCalls, medianElapsedMs: Number(batchElapsed.toFixed(3)) },
  adapterCallReductionPct: Number((((singleCalls - batchCalls) / singleCalls) * 100).toFixed(2)),
  elapsedTimeReductionPct: Number((((singleElapsed - batchElapsed) / singleElapsed) * 100).toFixed(2)),
  billingNote: 'Adapter-call count and simulated transport latency are measured; provider token billing is not modeled.',
}
process.stdout.write(`${JSON.stringify(report, null, 2)}\n`)
