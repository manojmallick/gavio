/**
 * Inspector (F-DX-09/F-DX-10) tests: shared cross-SDK event-sequence vectors,
 * the embedded HTTP server, and the capture-mode safety gates.
 *
 * Vector gateways use an explicit MockProvider adapter (not devMode, which
 * auto-wires an audit interceptor and would pollute the expected sequences),
 * so 'full' capture is acknowledged explicitly.
 */

import { describe, it, expect, afterEach } from 'vitest'
import { readFileSync } from 'node:fs'
import { runInNewContext } from 'node:vm'
import { fileURLToPath } from 'node:url'
import { Gateway } from '../../src/gateway.js'
import type { InterceptorContext } from '../../src/context.js'
import type { Interceptor } from '../../src/interceptors/base.js'
import { auditInterceptor, stdoutSink } from '../../src/interceptors/audit/index.js'
import { piiGuard } from '../../src/interceptors/pii/index.js'
import { mockProvider } from '../../src/providers/mock.js'
import { BaseProviderAdapter } from '../../src/providers/base.js'
import { GavioResponse } from '../../src/response.js'
import type { GavioRequest } from '../../src/request.js'
import type { InspectorEvent, InspectorMode } from '../../src/inspector/index.js'

interface VectorEvent {
  type: string
  name?: string
  status?: string
  mutated?: boolean
}

interface VectorCase {
  id: string
  mode: InspectorMode
  interceptors: string[]
  request: { messages: Array<{ role: string; content: string }> }
  expectedEvents: VectorEvent[]
  forbiddenDataKeys?: string[]
  requireError?: boolean
}

const vectors: { cases: VectorCase[] } = JSON.parse(
  readFileSync(
    fileURLToPath(new URL('../../../../test-vectors/inspector/event-sequences.json', import.meta.url)),
    'utf8',
  ),
)

const FACTORIES: Record<string, () => Interceptor> = {
  pii_guard: () => piiGuard(),
  audit: () => auditInterceptor({ sink: stdoutSink({ write: () => {} }) }),
}

class FailingProvider extends BaseProviderAdapter {
  get providerName(): string {
    return 'mock'
  }
  async complete(_request: GavioRequest): Promise<GavioResponse> {
    throw new Error('provider unavailable (vector requireError)')
  }
  async healthCheck(): Promise<boolean> {
    return false
  }
}

class ToolCallingProvider extends BaseProviderAdapter {
  get providerName(): string {
    return 'mock'
  }
  async complete(request: GavioRequest): Promise<GavioResponse> {
    return new GavioResponse({
      traceId: request.traceId,
      content: '',
      model: request.model,
      provider: this.providerName,
      toolCalls: [{ id: 'call_demo_1', name: 'lookup_order', arguments: { orderId: 'ORDER-47' } }],
    })
  }
  async healthCheck(): Promise<boolean> {
    return true
  }
}

function buildGateway(c: VectorCase): Gateway {
  const gw = new Gateway({
    model: 'mock',
    inspect: { mode: c.mode, startServer: false, unsafeContentCaptureAck: true },
  }).withAdapter(c.requireError ? new FailingProvider() : mockProvider())
  for (const name of c.interceptors) gw.use(FACTORIES[name]!())
  return gw
}

describe('inspector event-sequence vectors (shared cross-SDK)', () => {
  for (const c of vectors.cases) {
    it(`case: ${c.id}`, async () => {
      const gw = buildGateway(c)
      const events: InspectorEvent[] = []
      gw.inspector!.bus.subscribe((e) => events.push(e))

      const run = gw.complete({ messages: c.request.messages })
      if (c.requireError) {
        await expect(run).rejects.toThrow()
      } else {
        await run
      }

      expect(events.map((e) => e.type)).toEqual(c.expectedEvents.map((e) => e.type))
      c.expectedEvents.forEach((exp, i) => {
        const data = events[i]!.data as Record<string, unknown>
        if (exp.name !== undefined) expect(data['name']).toBe(exp.name)
        if (exp.status !== undefined) expect(data['status']).toBe(exp.status)
        if (exp.mutated !== undefined) expect(data['mutated']).toBe(exp.mutated)
      })

      for (const forbidden of c.forbiddenDataKeys ?? []) {
        for (const e of events) {
          expect(Object.keys(e.data as Record<string, unknown>)).not.toContain(forbidden)
        }
      }

      let prevSeq = -1
      for (const e of events) {
        expect(e.schemaVersion).toBe('1.0')
        expect(e.traceId).toBeTruthy()
        expect(e.tNs).toBeGreaterThanOrEqual(0)
        expect(e.seq).toBeGreaterThan(prevSeq)
        prevSeq = e.seq
        if (e.type.endsWith('.end') && e.type !== 'trace.end') {
          const dur = (e.data as Record<string, unknown>)['durationUs']
          expect(typeof dur).toBe('number')
          expect(dur as number).toBeGreaterThanOrEqual(0)
        }
      }
    })
  }
})

describe('inspector HTTP server', () => {
  const gateways: Gateway[] = []
  afterEach(async () => {
    for (const gw of gateways.splice(0)) await gw.inspector?.close()
  })

  async function serve(config: Record<string, unknown> = {}): Promise<{ gw: Gateway; base: string }> {
    const gw = new Gateway({
      model: 'mock',
      inspect: { mode: 'metadata', port: 0, ...config },
    }).withAdapter(mockProvider())
    gateways.push(gw)
    const port = await gw.inspector!.ready()
    return { gw, base: `http://127.0.0.1:${port}` }
  }

  it('serves health, traces, trace detail, and the UI', async () => {
    const { gw, base } = await serve()
    await gw.complete({ messages: [{ role: 'user', content: 'ping' }], agentId: 'srv-test' })

    const health = await fetch(`${base}/api/health`)
    expect(health.status).toBe(200)
    expect(health.headers.get('x-gavio-inspector-mode')).toBe('metadata')
    const h = (await health.json()) as Record<string, unknown>
    expect(h['status']).toBe('ok')
    expect(h['sdk']).toBe('js')
    expect(h['mode']).toBe('metadata')

    const list = (await (await fetch(`${base}/api/traces`)).json()) as {
      traces: Array<{ traceId: string }>
    }
    expect(list.traces).toHaveLength(1)

    const detail = await fetch(`${base}/api/traces/${list.traces[0]!.traceId}`)
    expect(detail.status).toBe(200)
    const d = (await detail.json()) as { events: unknown[] }
    expect(d.events.length).toBeGreaterThan(0)

    expect((await fetch(`${base}/api/traces/no-such-trace`)).status).toBe(404)

    const ui = await fetch(`${base}/`)
    expect(ui.headers.get('content-type')).toContain('text/html')
    const uiHtml = await ui.text()
    expect(uiHtml).toContain('Gavio Inspector')
    expect(uiHtml).toContain('Provider call diagnostics')
    expect(uiHtml).toContain('attempt / ID')
    expect(uiHtml).toContain('rate per unit')
    expect(uiHtml).toContain('Tool requests')
    expect(uiHtml).toContain('Your application executes tools')

    const pipeline = (await (await fetch(`${base}/api/pipeline`)).json()) as Record<string, unknown>
    expect(pipeline['provider']).toBe('mock')
    expect(Array.isArray(pipeline['interceptors'])).toBe(true)
  })

  it('records estimated mock usage and pricing diagnostics per provider call', async () => {
    const { gw, base } = await serve()
    const response = await gw.complete({ messages: [{ role: 'user', content: 'offline' }] })
    expect(response.metadata['usageBasis']).toBe('estimated-from-text')

    const detail = await fetch(`${base}/api/traces/${response.traceId}`)
    const trace = (await detail.json()) as {
      events: Array<{ type: string; data: Record<string, unknown> }>
    }
    const providerCall = trace.events.find((event) => event.type === 'provider.call.end')
    expect(providerCall?.data['usageBasis']).toBe('estimated-from-text')
    expect(providerCall?.data['usage']).toMatchObject({ promptTokens: expect.any(Number) })
    expect(providerCall?.data['gavioCostAssessment']).toMatchObject({ status: 'free' })
    expect(providerCall?.data).toMatchObject({ attempt: 1, attemptId: `${response.traceId}:1` })
    expect(providerCall?.data['modelVersion']).toBe(response.modelVersion)
    expect(providerCall?.data['durationUs']).toEqual(expect.any(Number))
  })

  it('records model-requested tools with call IDs and argument hashes only', async () => {
    const gw = new Gateway({
      model: 'mock',
      inspect: { mode: 'metadata', port: 0 },
    }).withAdapter(new ToolCallingProvider())
    gateways.push(gw)
    const response = await gw.complete({ messages: [{ role: 'user', content: 'look up order' }] })
    const record = gw.inspector!.buffer.get(response.traceId)
    const end = record?.events.find((event) => event.type === 'trace.end')
    const toolCalls = (end?.data as Record<string, unknown> | undefined)?.['toolCalls'] as
      Array<Record<string, unknown>> | undefined

    expect(toolCalls).toHaveLength(1)
    expect(toolCalls?.[0]).toMatchObject({ toolCallId: 'call_demo_1', name: 'lookup_order' })
    expect(toolCalls?.[0]?.['argumentsHash']).toMatch(/^[a-f0-9]{64}$/)
    expect(JSON.stringify(end?.data)).not.toContain('ORDER-47')
  })

  it('records bounded app-side operations and serves them by root run', async () => {
    const { gw, base } = await serve()
    const rootRunId = 'run-operation-http-test'
    const span = gw.inspector!.startOperation({
      rootRunId,
      kind: 'memory',
      name: 'context.lookup',
      store: 'test-memory',
    })
    expect(gw.inspector!.operations.get(rootRunId)[0]?.status).toBe('running')
    const runningResponse = await fetch(`${base}/api/operations?rootRunId=${rootRunId}`)
    const runningBody = (await runningResponse.json()) as {
      operations: Array<Record<string, unknown>>
    }
    expect(runningBody.operations[0]?.['status']).toBe('running')
    await gw.complete({
      messages: [{ role: 'user', content: 'search' }],
      metadata: { runId: rootRunId },
    })
    span.finish({ status: 'ok', resultCount: 2, queryTokens: 7, cacheHit: false })
    const failedTool = gw.inspector!.startOperation({
      rootRunId,
      kind: 'tool',
      name: 'search_sources',
      toolCallId: 'call_demo_search',
    })
    failedTool.finish({ status: 'error', errorType: 'ProviderTimeout' })
    const blockedApproval = gw.inspector!.startOperation({
      rootRunId,
      kind: 'approval',
      name: 'confirm_purchase',
    })
    blockedApproval.finish({ status: 'blocked', errorType: 'ApprovalRequired' })

    const roots = (await (await fetch(`${base}/api/operations`)).json()) as {
      rootRunIds: string[]
    }
    expect(roots.rootRunIds).toContain(rootRunId)
    const response = await fetch(`${base}/api/operations?rootRunId=${rootRunId}`)
    const body = (await response.json()) as { operations: Array<Record<string, unknown>> }
    expect(body.operations).toHaveLength(3)
    expect(body.operations[0]).toMatchObject({
      rootRunId,
      kind: 'memory',
      name: 'context.lookup',
      status: 'ok',
      resultCount: 2,
      queryTokens: 7,
      cacheHit: false,
    })
    expect(body.operations[0]?.['durationUs']).toEqual(expect.any(Number))
    expect(body.operations[1]).toMatchObject({
      kind: 'tool', toolCallId: 'call_demo_search', status: 'error', errorType: 'ProviderTimeout',
    })
    expect(body.operations[2]).toMatchObject({
      kind: 'approval', status: 'blocked', errorType: 'ApprovalRequired',
    })
    expect(JSON.stringify(body)).not.toContain('raw result')
    const ui = await (await fetch(`${base}/`)).text()
    expect(ui).toContain('Agent flow')
    expect(ui).toContain('/api/operations?rootRunId=')
    expect(ui).toContain('FLOW_REFRESH_INTERVAL_MS = 1500')
    expect(ui).toContain('startFlowRefresh')
    expect(ui).toContain('stopFlowRefresh')
    expect(ui).toContain('live updates')
  })

  it('requires the bearer token when authToken is set', async () => {
    const { base } = await serve({ authToken: 'hunter2' })
    expect((await fetch(`${base}/api/health`)).status).toBe(401)
    const ok = await fetch(`${base}/api/health`, { headers: { authorization: 'Bearer hunter2' } })
    expect(ok.status).toBe(200)
  })
})

describe('inspector safety gates and buffer', () => {
  it("refuses 'full' outside dev mode without the acknowledgement", () => {
    expect(() => new Gateway({ model: 'mock', inspect: { mode: 'full' } })).toThrow(
      /unsafeContentCaptureAck/,
    )
  })

  it('allows full mode in dev mode without the acknowledgement', () => {
    const gw = new Gateway({ devMode: true, inspect: { mode: 'full', startServer: false } })
    expect(gw.inspector).not.toBeNull()
    expect(gw.inspector!.config.mode).toBe('full')
  })

  it('refuses non-loopback binds without an auth token', () => {
    expect(
      () => new Gateway({ model: 'mock', inspect: { mode: 'metadata', bind: '0.0.0.0' } }),
    ).toThrow(/authToken/)
  })

  it('is off by default — even in dev mode — and ctx.inspect stays harmless', async () => {
    const recorder: Interceptor = {
      name: 'recorder',
      before(request: GavioRequest, ctx: InterceptorContext): GavioRequest {
        ctx.inspect('recorder', { saw: true })
        return request
      },
    }
    const gw = new Gateway({ devMode: true }).use(recorder)
    expect(gw.inspector).toBeNull()
    const response = await gw.complete({ messages: [{ role: 'user', content: 'no inspector' }] })
    expect(response.content).toContain('no inspector')
  })

  it('surfaces ctx.inspect entries as the decision on that hook event', async () => {
    const decider: Interceptor = {
      name: 'decider',
      before(request: GavioRequest, ctx: InterceptorContext): GavioRequest {
        ctx.inspect('rule', 'r42')
        return request
      },
    }
    const gw = new Gateway({
      model: 'mock',
      inspect: { mode: 'metadata', startServer: false },
    })
      .withAdapter(mockProvider())
      .use(decider)
    const events: InspectorEvent[] = []
    gw.inspector!.bus.subscribe((e) => events.push(e))
    await gw.complete({ messages: [{ role: 'user', content: 'decide' }] })
    const end = events.find((e) => e.type === 'interceptor.before.end')!
    expect((end.data as Record<string, unknown>)['decision']).toEqual({ rule: 'r42' })
  })

  it('evicts the oldest trace beyond maxTraces', async () => {
    const gw = new Gateway({
      model: 'mock',
      inspect: { mode: 'metadata', startServer: false, maxTraces: 2 },
    }).withAdapter(mockProvider())
    const first = await gw.complete({ messages: [{ role: 'user', content: 'one' }] })
    await gw.complete({ messages: [{ role: 'user', content: 'two' }] })
    await gw.complete({ messages: [{ role: 'user', content: 'three' }] })
    const buffer = gw.inspector!.buffer
    expect(buffer.size).toBe(2)
    expect(buffer.get(first.traceId)).toBeUndefined()
  })

  it('enables via GAVIO_INSPECT=1', () => {
    process.env['GAVIO_INSPECT'] = '1'
    try {
      const gw = new Gateway({ model: 'mock', inspect: { startServer: false } })
      expect(gw.inspector).not.toBeNull()
      expect(gw.inspector!.config.mode).toBe('metadata')
    } finally {
      delete process.env['GAVIO_INSPECT']
    }
  })
})

describe('Inspector Agent Flow refresh', () => {
  it('updates completed operations, serializes requests, and stops when the view closes', async () => {
    const uiPath = fileURLToPath(new URL('../../../../inspector-ui/index.html', import.meta.url))
    const html = readFileSync(uiPath, 'utf8')
    const start = html.indexOf('const FLOW_REFRESH_INTERVAL_MS = 1500')
    const end = html.indexOf('\nboot();', start)
    expect(start).toBeGreaterThanOrEqual(0)
    expect(end).toBeGreaterThan(start)

    let status = 'running'
    let taskTraceIds = ['trace-stable']
    let activeRequests = 0
    let maxActiveRequests = 0
    let apiCalls = 0
    let traceFetches = 0
    const api = async (path: string): Promise<Record<string, unknown>> => {
      activeRequests++
      apiCalls++
      maxActiveRequests = Math.max(maxActiveRequests, activeRequests)
      try {
        await new Promise<void>((resolve) => setTimeout(resolve, 5))
        if (path === '/api/tasks') {
          return { tasks: [{ rootRunId: 'run-live', traceIds: taskTraceIds, outcome: 'running', callCount: taskTraceIds.length }] }
        }
        if (path === '/api/operations') return { rootRunIds: ['run-live'] }
        if (path === '/api/operations?rootRunId=run-live') {
          return {
            operations: [{
              rootRunId: 'run-live',
              kind: 'memory',
              name: 'context.lookup',
              status,
              startedAtUtc: '2026-12-26T00:00:00Z',
              durationUs: status === 'running' ? null : 1700,
              resultCount: status === 'ok' ? 2 : undefined,
            }],
          }
        }
        if (path.startsWith('/api/traces/')) {
          traceFetches++
          const traceId = path.slice('/api/traces/'.length)
          return {
            summary: {
              traceId, provider: 'mock', model: 'mock-1', status: 'ok',
              latencyMs: 4, costUsd: 0, usage: { totalTokens: 2 },
            },
            events: [
              { type: 'trace.start', data: { wallTimeUtc: '2026-12-26T00:00:00Z' } },
              { type: 'trace.end', data: { wallTimeUtc: '2026-12-26T00:00:00Z', usage: { totalTokens: 2 } } },
            ],
          }
        }
        throw new Error(`unexpected API path ${path}`)
      } finally {
        activeRequests--
      }
    }
    type TestElement = {
      innerHTML: string
      style: { display: string }
      classList: { toggle: () => void }
      onclick?: () => void
      onchange?: (event: { target: { value: string } }) => void
      oninput?: () => void
    }
    const elements = new Map<string, TestElement>()
    const elementFor = (selector: string) => {
      let element = elements.get(selector)
      if (!element) {
        element = { innerHTML: '', style: { display: '' }, classList: { toggle: () => undefined } }
        elements.set(selector, element)
      }
      return element
    }
    const flowElement = elementFor('#flow')
    let nextTimerId = 0
    const timers = new Map<number, { callback: () => void; delayMs: number }>()
    const sandbox = {
      state: { flowRootRunId: null as string | null, traces: new Map() },
      api,
      esc: (value: unknown) => String(value),
      $: elementFor,
      loadTasks: () => undefined,
      loadSessions: () => undefined,
      loadDag: () => undefined,
      loadStats: () => undefined,
      loadPipeline: () => undefined,
      renderList: () => undefined,
      document: { querySelectorAll: () => [] },
      setTimeout: (callback: () => void, delayMs: number) => {
        const id = ++nextTimerId
        timers.set(id, { callback, delayMs })
        return id
      },
      clearTimeout: (id: number) => { timers.delete(id) },
    }
    const flowSource = html.slice(start, end)
    const hooks = runInNewContext(
      `${flowSource}\n({ showTab, startFlowRefresh, stopFlowRefresh, loadFlow, generation: () => flowRefreshGeneration })`,
      sandbox,
    ) as {
      showTab: (name: string) => void
      startFlowRefresh: () => void
      stopFlowRefresh: () => void
      loadFlow: (generation: number) => Promise<void>
      generation: () => number
    }
    const waitFor = async (condition: () => boolean) => {
      const deadline = Date.now() + 1000
      while (!condition()) {
        if (Date.now() >= deadline) throw new Error('Inspector Flow did not reach the expected state')
        await new Promise<void>((resolve) => setTimeout(resolve, 10))
      }
    }

    hooks.showTab('flow')
    await hooks.loadFlow(hooks.generation())
    await waitFor(() => flowElement.innerHTML.includes('class="tag running">running</span>') && traceFetches === 1 && timers.size === 1)
    expect(flowElement.innerHTML).toContain('class="tag running">running</span>')
    expect(flowElement.innerHTML).toContain('live updates')
    expect(maxActiveRequests).toBe(2)
    expect(traceFetches).toBe(1)
    expect(timers.size).toBe(1)

    const firstTimer = timers.entries().next().value!
    timers.delete(firstTimer[0])
    status = 'ok'
    taskTraceIds = ['trace-stable', 'trace-new']
    firstTimer[1].callback()
    await waitFor(() => flowElement.innerHTML.includes('class="tag ok">ok</span>') && flowElement.innerHTML.includes('data-trace="trace-new"') && traceFetches === 2)
    expect(flowElement.innerHTML).toContain('class="tag ok">ok</span>')
    expect(flowElement.innerHTML).toContain('data-trace="trace-new"')
    expect(traceFetches).toBe(2)
    const pendingTimer = timers.entries().next().value!
    const callsBeforeStop = apiCalls
    hooks.showTab('traces')
    expect(timers.size).toBe(0)
    pendingTimer[1].callback()
    await new Promise<void>((resolve) => setTimeout(resolve, 10))
    expect(apiCalls).toBe(callsBeforeStop)
  })
})
