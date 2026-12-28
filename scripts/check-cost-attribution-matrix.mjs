import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { existsSync, mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { delimiter, dirname, join, resolve } from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const fixturePath = join(repoRoot, 'test-vectors/cost-governance/cost-attribution-p1.json')
const pythonRunner = join(repoRoot, 'scripts/cost-attribution-matrix/python-runner.py')
const javascriptRunner = join(repoRoot, 'scripts/cost-attribution-matrix/javascript-runner.mjs')
const javaRunnerSource = join(repoRoot, 'scripts/cost-attribution-matrix/CostAttributionMatrixRunner.java')
const javaClasses = join(repoRoot, 'packages/gavio-java/gavio-core/target/classes')
const auditSchemaPath = join(repoRoot, 'spec/AuditRecord.schema.json')
const python = process.env.PYTHON ?? 'python3'

function main() {
  const fixtures = JSON.parse(readFileSync(fixturePath, 'utf8'))
  const auditSchemaBefore = digest(readFileSync(auditSchemaPath))
  const jsModule = join(repoRoot, 'packages/gavio-js/dist/esm/inspector/cost-attribution.js')
  assert.ok(existsSync(jsModule), 'build packages/gavio-js before running the cross-SDK matrix')
  assert.ok(existsSync(javaClasses), 'compile packages/gavio-java before running the cross-SDK matrix')

  const workDir = mkdtempSync(join(tmpdir(), 'gavio-cost-attribution-matrix-'))
  try {
    const javaOutput = join(workDir, 'java-classes')
    mkdirSync(javaOutput, { recursive: true })
    runChecked('javac', ['-cp', javaClasses, '-d', javaOutput, javaRunnerSource], 'compile Java matrix runner')
    const javaClasspath = [javaClasses, javaOutput].join(delimiter)
    const pythonEnv = {
      ...process.env,
      PYTHONPATH: [join(repoRoot, 'packages/gavio-py'), process.env.PYTHONPATH].filter(Boolean).join(delimiter),
      PYTHONDONTWRITEBYTECODE: '1',
    }
    const producers = {
      python: (eventsPath, outputPath) => runChecked(
        python,
        [pythonRunner, 'produce', eventsPath, outputPath],
        'write Python runtime-event JSONL',
        pythonEnv,
      ),
      javascript: (eventsPath, outputPath) => runChecked(
        process.execPath,
        [javascriptRunner, 'produce', eventsPath, outputPath],
        'write JavaScript runtime-event JSONL',
      ),
      java: (eventsPath, outputPath) => runChecked(
        'java',
        ['-cp', javaClasspath, 'CostAttributionMatrixRunner', 'produce', eventsPath, outputPath],
        'write Java runtime-event JSONL',
      ),
    }
    const consumers = {
      python: (path, groupBy) => runConsumer(
        python,
        [pythonRunner, 'consume', path, groupBy],
        'read Python runtime-event JSONL',
        pythonEnv,
      ),
      javascript: (path, groupBy) => runConsumer(
        process.execPath,
        [javascriptRunner, 'consume', path, groupBy],
        'read JavaScript runtime-event JSONL',
      ),
      java: (path, groupBy) => runConsumer(
        'java',
        ['-cp', javaClasspath, 'CostAttributionMatrixRunner', 'consume', path, groupBy],
        'read Java runtime-event JSONL',
      ),
    }
    const rejectors = {
      python: (path, groupBy) => runProcess(
        python,
        [pythonRunner, 'reject', path, groupBy],
        pythonEnv,
      ),
      javascript: (path, groupBy) => runProcess(
        process.execPath,
        [javascriptRunner, 'reject', path, groupBy],
      ),
      java: (path, groupBy) => runProcess(
        'java',
        ['-cp', javaClasspath, 'CostAttributionMatrixRunner', 'reject', path, groupBy],
      ),
    }

    const sdks = ['python', 'javascript', 'java']
    let reportCount = 0
    for (const fixture of fixtures.fixtures) {
      const events = makeEvents(fixture, fixtures.contentMarker)
      const eventsPath = join(workDir, `${fixture.id}.events.json`)
      writeFileSync(eventsPath, JSON.stringify(events), 'utf8')

      for (const producer of sdks) {
        const jsonlPath = join(workDir, `${fixture.id}.${producer}.jsonl`)
        producers[producer](eventsPath, jsonlPath)
        const persistedBeforeRead = readFileSync(jsonlPath)
        assert.ok(
          !persistedBeforeRead.includes(Buffer.from(fixtures.contentMarker)),
          `${producer} exporter leaked content for ${fixture.id}`,
        )

        for (const consumer of sdks) {
          const report = consumers[consumer](jsonlPath, fixture.groupBy)
          assertReport(report, fixture.expected, `${fixture.id} ${producer}→${consumer}`)
          reportCount += 1

          for (const [dimension, expectedGroups] of Object.entries(fixture.alternateGroups ?? {})) {
            const alternateReport = consumers[consumer](jsonlPath, dimension)
            assertGroups(alternateReport, expectedGroups, `${fixture.id} ${producer}→${consumer} ${dimension}`)
            reportCount += 1
          }

          if (fixture.unsupportedGroupBy) {
            const rejected = rejectors[consumer](jsonlPath, fixture.unsupportedGroupBy)
            assert.notEqual(rejected.status, 0, `${consumer} accepted unsupported dimension`)
            assert.ok(!rejected.stderr.includes('was accepted'), `${consumer} accepted unsupported dimension`)
            assert.ok(!rejected.stderr.includes(fixtures.contentMarker), `${consumer} leaked content in diagnostics`)
          }
          if (fixture.verifyInputUnchanged) {
            assert.deepEqual(readFileSync(jsonlPath), persistedBeforeRead, `${consumer} changed ${fixture.id} input`)
          }
        }
      }
    }

    assert.equal(digest(readFileSync(auditSchemaPath)), auditSchemaBefore, 'AuditRecord schema changed during matrix')
    console.log(`Cost Attribution P1 matrix passed ${reportCount} reports across 8 fixtures and 3 producers × 3 consumers.`)
    console.log('Default JSONL exporters removed the synthetic content marker. Persisted inputs and AuditRecord schema stayed unchanged.')
  } finally {
    rmSync(workDir, { recursive: true, force: true })
  }
}

function makeEvents(fixture, contentMarker) {
  const events = []
  for (const trace of fixture.traces) {
    const data = {
      rootRunId: trace.traceId,
      provider: 'mock',
      model: 'dev-model',
      agentId: 'matrix-agent',
      sessionId: 'matrix-session',
      wallTimeUtc: '2026-12-27T00:00:00+00:00',
      content: contentMarker,
    }
    if (Object.hasOwn(trace, 'dimensions')) data.costDimensions = trace.dimensions
    events.push(makeEvent(`${trace.traceId}:start`, trace.traceId, 'trace.start', 0, data))
    let seq = 1
    trace.attempts.forEach((attempt, index) => {
      const attemptNumber = index + 1
      const attemptId = `${trace.traceId}:${attemptNumber}`
      const provider = attempt.provider ?? 'mock'
      const model = attempt.model ?? 'dev-model'
      events.push(makeEvent(`${trace.traceId}:attempt:${attemptNumber}:start`, trace.traceId,
        'provider.call.start', seq++, { provider, model, attempt: attemptNumber, attemptId }))
      const status = attempt.status ?? 'priced'
      const assessment = {
        status,
        model,
        currency: attempt.currency ?? 'USD',
        amount: attempt.amount,
      }
      if (status === 'priced') assessment.amountUsd = attempt.amount
      else assessment.reason = 'final-provider-usage-unavailable'
      events.push(makeEvent(`${trace.traceId}:attempt:${attemptNumber}:end`, trace.traceId,
        'provider.call.end', seq++, {
          durationUs: 100,
          status: 'ok',
          attempt: attemptNumber,
          attemptId,
          gavioCostAssessment: assessment,
        }))
    })
    events.push(makeEvent(`${trace.traceId}:end`, trace.traceId, 'trace.end', seq, {
      status: 'ok',
      latencyMs: 1,
      interceptorsFired: ['audit'],
      cacheHit: false,
    }))
  }

  for (const delivery of fixture.redeliveries ?? []) {
    const original = events.find((event) => event.eventId === delivery.eventId)
    assert.ok(original, `${fixture.id} redelivery source is missing`)
    const duplicate = structuredClone(original)
    if (delivery.amount !== undefined) {
      duplicate.data.gavioCostAssessment.amount = delivery.amount
      duplicate.data.gavioCostAssessment.amountUsd = delivery.amount
    }
    events.push(duplicate)
  }
  return events
}

function makeEvent(eventId, traceId, type, seq, data) {
  return { schemaVersion: '1.0', eventId, traceId, type, tNs: seq + 1, seq, data }
}

function assertReport(report, expected, label) {
  for (const [field, expectedValue] of Object.entries(expected)) {
    if (field === 'groups') assertGroups(report, expectedValue, `${label} groups`)
    else assert.deepEqual(canonical(report[field]), canonical(expectedValue), `${label} ${field}`)
  }
  assert.equal(report.schemaVersion, 'gavio.cost-attribution.v1', `${label} schema version`)
}

function assertGroups(report, expectedGroups, label) {
  const actualGroups = report.groups ?? []
  for (const expected of expectedGroups) {
    const actual = actualGroups.find((group) => group.value === expected.value)
    assert.ok(actual, `${label} missing group ${String(expected.value)}`)
    for (const [field, expectedValue] of Object.entries(expected)) {
      assert.deepEqual(canonical(actual[field]), canonical(expectedValue), `${label} ${field}`)
    }
  }
}

function canonical(value) {
  if (Array.isArray(value)) return value.map(canonical)
  if (value !== null && typeof value === 'object') {
    return Object.fromEntries(Object.keys(value).sort().map((key) => [key, canonical(value[key])]))
  }
  return value
}

function runConsumer(command, args, label, env) {
  const result = runProcess(command, args, env)
  assert.equal(result.status, 0, `${label} failed\n${result.stderr}`)
  try {
    return JSON.parse(result.stdout)
  } catch (error) {
    throw new Error(`${label} did not emit JSON\n${result.stdout}\n${result.stderr}`, { cause: error })
  }
}

function runChecked(command, args, label, env) {
  const result = runProcess(command, args, env)
  assert.equal(result.status, 0, `${label} failed\n${result.stderr}`)
  return result
}

function runProcess(command, args, env = process.env) {
  const result = spawnSync(command, args, { cwd: repoRoot, env, encoding: 'utf8' })
  if (result.error) throw result.error
  return result
}

function digest(bytes) {
  return createHash('sha256').update(bytes).digest('hex')
}

try {
  main()
} catch (error) {
  console.error(error instanceof Error ? error.message : String(error))
  process.exitCode = 1
}
