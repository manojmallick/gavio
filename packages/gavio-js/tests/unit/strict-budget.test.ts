import { describe, expect, it } from 'vitest'
import { appendFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { tmpdir } from 'node:os'
import { BudgetExceededError } from '../../src/errors.js'
import { Gateway } from '../../src/gateway.js'
import { InterceptorContext } from '../../src/context.js'
import type { ExecutorPolicy } from '../../src/interceptors/base.js'
import { GavioRequest } from '../../src/request.js'
import { GavioResponse } from '../../src/response.js'
import { mockProvider } from '../../src/providers/mock.js'
import {
  InMemoryStrictBudgetStore,
  StrictBudgetPolicy,
  type StrictBudgetAdmission,
} from '../../src/interceptors/governance/strict-budget.js'
import { FileStrictBudgetStore } from '../../src/interceptors/governance/file-strict-budget.js'

const limits = [{ scope: 'tenant:acme', capUsd: '1.000000000000' }]

function request(traceId = 'trace-1'): GavioRequest {
  return new GavioRequest({
    traceId,
    messages: [{ role: 'user', content: 'synthetic request' }],
    model: 'mock',
    provider: 'mock',
  })
}

function response(traceId = 'trace-1'): GavioResponse {
  return new GavioResponse({ traceId, content: 'ok', model: 'mock', provider: 'mock' })
}

function admission(upperBound = '0.300000000000'): StrictBudgetAdmission {
  return { limits, requestUpperBoundUsd: upperBound }
}

describe('InMemoryStrictBudgetStore', () => {
  it('matches the serial reference for 100 schedules at each worker count', async () => {
    let schedules = 0
    for (const workers of [1, 8, 32]) {
      for (let schedule = 0; schedule < 100; schedule++) {
        const store = new InMemoryStrictBudgetStore()
        const results = await Promise.all(Array.from({ length: workers }, async (_, index) => {
          await Promise.resolve()
          const reservationId = `w${workers}-s${schedule}-a${index}`
          return { reservationId, result: store.reserve(reservationId, limits, '0.30') }
        }))
        const admitted = results.filter(({ result }) => result.accepted)
        const expectedAdmitted = Math.min(workers, 3)
        expect(admitted).toHaveLength(expectedAdmitted)
        expect(store.totals('tenant:acme').reservedUsd)
          .toBe(['0.000000000000', '0.300000000000', '0.600000000000', '0.900000000000'][expectedAdmitted])
        for (const { reservationId } of admitted) store.settle(reservationId, '0.20')
        expect(store.totals('tenant:acme').settledUsd)
          .toBe(['0.000000000000', '0.200000000000', '0.400000000000', '0.600000000000'][expectedAdmitted])
        expect(store.reserve(`post-settle-${workers}-${schedule}`, limits, '0.30').accepted).toBe(true)
        schedules++
      }
    }
    expect(schedules).toBe(300)
  })

  it('atomically admits only three of eight concurrent requests under a USD 1 cap', async () => {
    const store = new InMemoryStrictBudgetStore()
    const results = await Promise.all(
      Array.from({ length: 8 }, (_, index) =>
        Promise.resolve().then(() =>
          store.reserve(`attempt-${index}`, limits, '0.300000000000'),
        ),
      ),
    )
    expect(results.filter((item) => item.accepted)).toHaveLength(3)
    expect(store.totals('tenant:acme')).toEqual({
      settledUsd: '0.000000000000',
      reservedUsd: '0.900000000000',
    })

    for (let index = 0; index < 3; index++) {
      store.settle(`attempt-${index}`, '0.200000000000')
    }
    expect(store.totals('tenant:acme')).toEqual({
      settledUsd: '0.600000000000',
      reservedUsd: '0.000000000000',
    })
    expect(store.reserve('attempt-8', limits, '0.300000000000').accepted).toBe(true)
  })

  it('accepts the exact boundary and rejects one exact unit over', () => {
    const store = new InMemoryStrictBudgetStore()
    expect(
      store.reserve('at-boundary', [{ scope: 'global', capUsd: '0.30' }], '0.30').accepted,
    ).toBe(true)
    expect(
      store.reserve('over-boundary', [{ scope: 'global', capUsd: '0.30' }], '0.000000000001'),
    ).toMatchObject({ accepted: false, reason: 'cap_exceeded', scope: 'global' })
  })

  it('checks multiple scopes all-or-none and preserves an over-bound actual amount', () => {
    const store = new InMemoryStrictBudgetStore()
    expect(
      store.reserve(
        'multi-1',
        [
          { scope: 'tenant:acme', capUsd: '0.50' },
          { scope: 'feature:search', capUsd: '0.30' },
        ],
        '0.30',
      ).accepted,
    ).toBe(true)
    expect(
      store.reserve(
        'multi-2',
        [
          { scope: 'tenant:acme', capUsd: '0.50' },
          { scope: 'feature:search', capUsd: '0.30' },
        ],
        '0.01',
      ).accepted,
    ).toBe(false)
    expect(store.totals('tenant:acme').reservedUsd).toBe('0.300000000000')

    const breach = store.settle('multi-1', '0.35')
    expect(breach).toMatchObject({ status: 'breached', actualUsd: '0.350000000000', overageUsd: '0.050000000000' })
    expect(store.totals('feature:search').settledUsd).toBe('0.350000000000')
  })

  it('rejects reused reservations, settles an identical replay once, and flags conflicts', () => {
    const store = new InMemoryStrictBudgetStore()
    store.reserve('one', limits, '0.3')
    expect(store.reserve('one', limits, '0.3')).toMatchObject({
      accepted: false,
      reason: 'reservation_id_reused',
    })
    expect(store.settle('one', '0.2').replayed).toBe(false)
    expect(store.settle('one', '0.2').replayed).toBe(true)
    expect(() => store.settle('one', '0.21')).toThrow(/conflicting settlement/)
  })

  it('keeps a pending reservation in its original window and isolates separate store instances', () => {
    const store = new InMemoryStrictBudgetStore()
    const oldWindow = [{ scope: 'tenant:acme|2026-12-25', capUsd: '1.00' }]
    const newWindow = [{ scope: 'tenant:acme|2026-12-26', capUsd: '1.00' }]
    store.reserve('old-window', oldWindow, '0.30')
    store.reserve('new-window', newWindow, '0.30')
    store.settle('old-window', '0.20')
    expect(store.totals('tenant:acme|2026-12-25').settledUsd).toBe('0.200000000000')
    expect(store.totals('tenant:acme|2026-12-26').reservedUsd).toBe('0.300000000000')

    const isolated = new InMemoryStrictBudgetStore()
    expect(isolated.reserve('separate-worker', [{ scope: 'tenant:acme', capUsd: '0.30' }], '0.30').accepted).toBe(true)
  })
})

describe('FileStrictBudgetStore', () => {
  it('reports lock-wait microseconds after acquiring the journal lock', () => {
    const directory = mkdtempSync(join(tmpdir(), 'gavio-strict-budget-'))
    const path = join(directory, 'budget.journal')
    const lockWaitUs: number[] = []
    try {
      const store = new FileStrictBudgetStore(path, {
        onLockWaitUs: (waitUs) => lockWaitUs.push(waitUs),
      })
      expect(store.reserve('observed', limits, '0.30').accepted).toBe(true)
      expect(store.settle('observed', '0.20').status).toBe('settled')
      expect(store.totals('tenant:acme').settledUsd).toBe('0.200000000000')
      expect(lockWaitUs).toHaveLength(3)
      expect(lockWaitUs.every((waitUs) => Number.isFinite(waitUs) && waitUs >= 0)).toBe(true)
    } finally {
      rmSync(directory, { recursive: true, force: true })
    }
  })

  it('recovers outstanding holds and settlements across store instances', () => {
    const directory = mkdtempSync(join(tmpdir(), 'gavio-strict-budget-'))
    const path = join(directory, 'budget.journal')
    try {
      const first = new FileStrictBudgetStore(path)
      expect(first.reserve('restart-hold', limits, '0.30').accepted).toBe(true)
      expect(first.reserve('restart-denied', limits, '0.80').reason).toBe('cap_exceeded')
      expect(first.reserve('restart-release', limits, '0.10').accepted).toBe(true)
      expect(first.release('restart-release')).toBe(true)

      const afterRestart = new FileStrictBudgetStore(path)
      expect(afterRestart.totals('tenant:acme')).toEqual({
        settledUsd: '0.000000000000',
        reservedUsd: '0.300000000000',
      })
      expect(afterRestart.reservation('restart-hold')?.status).toBe('reserved')
      expect(afterRestart.reservation('restart-denied')?.status).toBe('denied')
      expect(afterRestart.reservation('restart-release')?.status).toBe('released')

      const settlement = new FileStrictBudgetStore(path).settle('restart-hold', '0.20')
      expect(settlement).toMatchObject({ status: 'settled', replayed: false })
      expect(new FileStrictBudgetStore(path).settle('restart-hold', '0.20').replayed).toBe(true)
      expect(new FileStrictBudgetStore(path).reserve('restart-hold', limits, '0.30').reason)
        .toBe('reservation_id_reused')
      expect(new FileStrictBudgetStore(path).totals('tenant:acme')).toEqual({
        settledUsd: '0.200000000000',
        reservedUsd: '0.000000000000',
      })
    } finally {
      rmSync(directory, { recursive: true, force: true })
    }
  })

  it('writes the shared SDK journal format and repairs an incomplete final append', () => {
    const directory = mkdtempSync(join(tmpdir(), 'gavio-strict-budget-'))
    const path = join(directory, 'budget.journal')
    try {
      const store = new FileStrictBudgetStore(path)
      expect(store.reserve('fixture-1', limits, '0.30').accepted).toBe(true)
      store.settle('fixture-1', '0.20')
      const expected = [
        'GAVIO-STRICT-BUDGET\t1\treserved\tZml4dHVyZS0x\t0.300000000000\t-\t-\t1\tdGVuYW50OmFjbWU\t1.000000000000',
        'GAVIO-STRICT-BUDGET\t1\tsettled\tZml4dHVyZS0x\t0.300000000000\t0.200000000000\t-\t1\tdGVuYW50OmFjbWU\t1.000000000000',
      ].join('\n') + '\n'
      expect(readFileSync(path, 'utf8')).toBe(expected)

      appendFileSync(path, 'unfinished-record')
      expect(new FileStrictBudgetStore(path).totals('tenant:acme').settledUsd).toBe('0.200000000000')
      expect(readFileSync(path, 'utf8')).toBe(expected)
    } finally {
      rmSync(directory, { recursive: true, force: true })
    }
  })

  it('keeps a denied multi-scope reservation all-or-none across journal replay', () => {
    const directory = mkdtempSync(join(tmpdir(), 'gavio-strict-budget-'))
    const path = join(directory, 'multi-scope.journal')
    try {
      const store = new FileStrictBudgetStore(path)
      expect(store.reserve('feature-occupant', [{ scope: 'feature', capUsd: '0.80' }], '0.80').accepted)
        .toBe(true)
      const result = store.reserve('multi-denied', [
        { scope: 'tenant', capUsd: '1.00' },
        { scope: 'feature', capUsd: '1.00' },
        { scope: 'task', capUsd: '1.00' },
      ], '0.30')
      expect(result).toMatchObject({ accepted: false, reason: 'cap_exceeded', scope: 'feature' })
      const reopened = new FileStrictBudgetStore(path)
      expect(reopened.totals('tenant').reservedUsd).toBe('0.000000000000')
      expect(reopened.totals('task').reservedUsd).toBe('0.000000000000')
      expect(reopened.totals('feature').reservedUsd).toBe('0.800000000000')
      expect(reopened.reservation('multi-denied')?.status).toBe('denied')
    } finally {
      rmSync(directory, { recursive: true, force: true })
    }
  })

  it('fails closed when the local journal lock remains held', () => {
    const directory = mkdtempSync(join(tmpdir(), 'gavio-strict-budget-'))
    const path = join(directory, 'budget.journal')
    try {
      mkdirSync(`${path}.lock`)
      const store = new FileStrictBudgetStore(path, { lockTimeoutMs: 20 })
      expect(() => store.reserve('blocked-by-lock', limits, '0.30'))
        .toThrow(/verify no owner is active before removing a stale lock/)
    } finally {
      rmSync(directory, { recursive: true, force: true })
    }
  })
})

describe('StrictBudgetPolicy', () => {
  it('releases a reservation when an inner policy returns without dispatch', async () => {
    const store = new InMemoryStrictBudgetStore()
    const policy = new StrictBudgetPolicy({
      policyId: 'strict-demo',
      resolveAdmission: () => admission(),
      resolveActualUsd: () => '0.000000000000',
      store,
    })
    const req = request()
    const ctx = InterceptorContext.fromRequest(req)
    const result = await policy.around(req, ctx, async () => response())
    expect(result.content).toBe('ok')
    expect(store.totals('tenant:acme').reservedUsd).toBe('0.000000000000')
    expect(store.reservation('strict-demo:trace-1:1')?.status).toBe('released')
  })

  it('blocks before dispatch when the upper bound cannot fit', async () => {
    const store = new InMemoryStrictBudgetStore()
    store.reserve('occupy', limits, '0.8')
    const policy = new StrictBudgetPolicy({
      policyId: 'strict-demo',
      resolveAdmission: () => admission('0.3'),
      resolveActualUsd: () => '0',
      store,
    })
    const req = request()
    const ctx = InterceptorContext.fromRequest(req)
    let dispatched = false
    await expect(
      policy.around(req, ctx, async () => {
        dispatched = true
        return response()
      }),
    ).rejects.toBeInstanceOf(BudgetExceededError)
    expect(dispatched).toBe(false)
  })

  it('blocks before dispatch when the operation has no valid caller-supplied bound', async () => {
    const store = new InMemoryStrictBudgetStore()
    const policy = new StrictBudgetPolicy({
      policyId: 'strict-demo',
      resolveAdmission: () => { throw new Error('unknown model has no bound') },
      resolveActualUsd: () => '0',
      store,
    })
    const req = request('trace-unbounded')
    const ctx = InterceptorContext.fromRequest(req)
    let dispatched = false
    await expect(policy.around(req, ctx, async () => {
      dispatched = true
      return response(req.traceId)
    })).rejects.toBeInstanceOf(BudgetExceededError)
    expect(dispatched).toBe(false)
  })

  it('keeps post-dispatch unknown usage reserved and settles exact evidence', async () => {
    const store = new InMemoryStrictBudgetStore()
    const req = request()
    const ctx = InterceptorContext.fromRequest(req)
    let actual: string | null = null
    const policy = new StrictBudgetPolicy({
      policyId: 'strict-demo',
      resolveAdmission: () => admission(),
      resolveActualUsd: () => actual,
      store,
    })
    const callNext = async () => {
      ctx.state['gavio:provider-dispatch-count'] = 1
      return response()
    }
    await policy.around(req, ctx, callNext)
    expect(store.totals('tenant:acme').reservedUsd).toBe('0.300000000000')
    actual = '0.20'
    const secondReq = request('trace-2')
    const secondCtx = InterceptorContext.fromRequest(secondReq)
    await policy.around(secondReq, secondCtx, async () => {
      secondCtx.state['gavio:provider-dispatch-count'] = 1
      return response('trace-2')
    })
    expect(store.totals('tenant:acme')).toEqual({
      settledUsd: '0.200000000000',
      reservedUsd: '0.300000000000',
    })
  })

  it('places strict admission inside a route-changing executor policy', async () => {
    const store = new InMemoryStrictBudgetStore()
    let resolvedModel = ''
    const strict = new StrictBudgetPolicy({
      policyId: 'strict-demo',
      resolveAdmission: (req) => {
        resolvedModel = req.model
        return admission()
      },
      resolveActualUsd: () => '0.20',
      store,
    })
    const route: ExecutorPolicy = {
      name: 'route-test',
      isExecutorPolicy: true,
      async around(req, _ctx, callNext) {
        return callNext(new GavioRequest({
          messages: req.messages,
          model: 'routed-model',
          provider: req.provider,
          traceId: req.traceId,
          agentId: req.agentId,
          parentTraceId: req.parentTraceId,
          sessionId: req.sessionId,
          options: req.options,
          metadata: req.metadata,
          images: req.images,
          lineage: req.lineage,
          tools: req.tools,
          toolChoice: req.toolChoice,
          residency: req.residency,
        }))
      },
    }
    const gateway = new Gateway({ adapter: mockProvider() }).use(strict).use(route)
    await gateway.complete({ messages: [{ role: 'user', content: 'route me' }], model: 'mock' })
    expect(resolvedModel).toBe('routed-model')
    expect(store.totals('tenant:acme').settledUsd).toBe('0.200000000000')
  })

  it('fails closed on reservation-store errors and returns the response when settlement storage fails', async () => {
    const unavailable = new class extends InMemoryStrictBudgetStore {
      override reserve(): ReturnType<InMemoryStrictBudgetStore['reserve']> {
        throw new Error('store offline')
      }
    }()
    const blocked = new StrictBudgetPolicy({
      policyId: 'strict-offline',
      resolveAdmission: () => admission(),
      resolveActualUsd: () => '0.2',
      store: unavailable,
    })
    const req = request('trace-store-down')
    const ctx = InterceptorContext.fromRequest(req)
    let dispatched = false
    await expect(blocked.around(req, ctx, async () => {
      dispatched = true
      return response(req.traceId)
    })).rejects.toBeInstanceOf(BudgetExceededError)
    expect(dispatched).toBe(false)

    const settlementDown = new class extends InMemoryStrictBudgetStore {
      override settle(): ReturnType<InMemoryStrictBudgetStore['settle']> {
        throw new Error('settlement unavailable')
      }
    }()
    const policy = new StrictBudgetPolicy({
      policyId: 'strict-settlement-down',
      resolveAdmission: () => admission(),
      resolveActualUsd: () => '0.2',
      store: settlementDown,
    })
    const dispatchedReq = request('trace-settlement-down')
    const dispatchedCtx = InterceptorContext.fromRequest(dispatchedReq)
    const result = await policy.around(dispatchedReq, dispatchedCtx, async () => {
      dispatchedCtx.state['gavio:provider-dispatch-count'] = 1
      return response(dispatchedReq.traceId)
    })
    expect(result.content).toBe('ok')
    expect(settlementDown.totals('tenant:acme').reservedUsd).toBe('0.300000000000')

    const releaseDown = new class extends InMemoryStrictBudgetStore {
      override release(): ReturnType<InMemoryStrictBudgetStore['release']> {
        throw new Error('release unavailable')
      }
    }()
    const releasePolicy = new StrictBudgetPolicy({
      policyId: 'strict-release-down',
      resolveAdmission: () => admission(),
      resolveActualUsd: () => '0',
      store: releaseDown,
    })
    const releaseReq = request('trace-release-down')
    const releaseCtx = InterceptorContext.fromRequest(releaseReq)
    const noDispatchResult = await releasePolicy.around(releaseReq, releaseCtx, async () => response(releaseReq.traceId))
    expect(noDispatchResult.content).toBe('ok')
    expect(releaseDown.totals('tenant:acme').reservedUsd).toBe('0.300000000000')
  })

  it('uses the durable file store for policy admission and post-dispatch settlement', async () => {
    const directory = mkdtempSync(join(tmpdir(), 'gavio-strict-budget-policy-'))
    const path = join(directory, 'budget.journal')
    try {
      const store = new FileStrictBudgetStore(path)
      const policy = new StrictBudgetPolicy({
        policyId: 'file-policy',
        resolveAdmission: () => admission(),
        resolveActualUsd: () => '0.20',
        store,
      })
      const req = request('trace-file-policy')
      const ctx = InterceptorContext.fromRequest(req)
      await policy.around(req, ctx, async () => {
        ctx.state['gavio:provider-dispatch-count'] = 1
        return response(req.traceId)
      })
      expect(new FileStrictBudgetStore(path).totals('tenant:acme')).toEqual({
        settledUsd: '0.200000000000',
        reservedUsd: '0.000000000000',
      })
    } finally {
      rmSync(directory, { recursive: true, force: true })
    }
  })

  it('keeps post-dispatch unknown usage held after reopening the journal', async () => {
    const directory = mkdtempSync(join(tmpdir(), 'gavio-strict-budget-policy-'))
    const path = join(directory, 'unknown-policy.journal')
    try {
      const store = new FileStrictBudgetStore(path)
      const req = request('trace-file-unknown')
      const ctx = InterceptorContext.fromRequest(req)
      const policy = new StrictBudgetPolicy({
        policyId: 'file-policy',
        resolveAdmission: () => admission(),
        resolveActualUsd: () => null,
        store,
      })
      await policy.around(req, ctx, async () => {
        ctx.state['gavio:provider-dispatch-count'] = 1
        return response(req.traceId)
      })
      const reopened = new FileStrictBudgetStore(path)
      expect(reopened.reservation('file-policy:trace-file-unknown:1')?.status).toBe('reserved')
      expect(reopened.totals('tenant:acme').reservedUsd).toBe('0.300000000000')
    } finally {
      rmSync(directory, { recursive: true, force: true })
    }
  })
})
