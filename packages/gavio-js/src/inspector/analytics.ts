/**
 * Aggregations over trace summaries — DAG, sessions, stats (F-OBS-10 / F-DX-08).
 *
 * Pure functions over the summary records produced by the {@link TraceBuffer}.
 * The JSON shapes are shared across all three SDK servers, so keep them
 * byte-compatible with the Python reference (`gavio/inspector/analytics.py`).
 */

const GROUP_BY_FIELDS = {
  provider: 'provider',
  model: 'model',
  agent_id: 'agentId',
  session_id: 'sessionId',
  feature: 'feature',
  tenant: 'tenant',
  user: 'user',
  endpoint: 'endpoint',
  environment: 'environment',
  workflow: 'workflow',
  tool: 'tool',
  middleware_chain: 'middlewareChain',
} as const

type GroupBy = keyof typeof GROUP_BY_FIELDS

/** Token usage as it appears on the wire (camelCase). */
export interface UsageJson {
  promptTokens?: number
  completionTokens?: number
  totalTokens?: number
}

/**
 * Structural view of a trace summary — accepts {@link TraceSummary} records
 * from the live buffer as well as plain objects (tests, seeded stores).
 */
export interface SummaryLike {
  traceId: string
  rootRunId?: string | null
  root_run_id?: string | null
  runId?: string | null
  run_id?: string | null
  parentTraceId?: string | null
  parent_trace_id?: string | null
  agentId?: string | null
  agent_id?: string | null
  sessionId?: string | null
  session_id?: string | null
  provider?: string | null
  model?: string | null
  status?: string | null
  latencyMs?: number | null
  latency_ms?: number | null
  costUsd?: number | null
  cost_usd?: number | null
  cacheHit?: boolean | null
  cacheType?: string | null
  wallTimeUtc?: string | null
  piiEntityTypes?: string[] | null
  interceptorsFired?: string[] | null
  costDimensions?: Record<string, string> | null
  feature?: string | null
  tenant?: string | null
  user?: string | null
  endpoint?: string | null
  environment?: string | null
  workflow?: string | null
  tool?: string | null
  middlewareChain?: string | null
  providerCallCount?: number | null
  retryCount?: number | null
  retry_count?: number | null
  toolCalls?: Array<string | { name?: string; [key: string]: unknown }> | null
  tool_calls?: Array<string | { name?: string; [key: string]: unknown }> | null
  toolCallCount?: number | null
  tool_call_count?: number | null
  toolCallsByName?: Record<string, number> | null
  tool_calls_by_name?: Record<string, number> | null
  tokenUsage?: UsageJson | null
  token_usage?: UsageJson | null
  retryOverheadUsd?: number | null
  cacheSavingsUsd?: number | null
  usage?: UsageJson | null
  promptHash?: string | null
  responseHash?: string | null
  driftAlerts?: string[] | null
}

export interface SessionAggregate {
  sessionId: string
  traces: number
  errors: number
  totalCostUsd: number
  totalLatencyMs: number
  agents: string[]
  firstWallTimeUtc: string | null
  lastWallTimeUtc: string | null
}

export interface SubtreeRollup {
  traces: number
  errors: number
  costUsd: number
  latencyMs: number
}

export interface DagNode {
  traceId: string
  parentTraceId: string | null
  agentId: string | null
  sessionId: string | null
  provider: string | null
  model: string | null
  status: string | null
  latencyMs: number | null
  costUsd: number | null
  cacheHit: boolean | null
  wallTimeUtc: string | null
  subtree: SubtreeRollup
}

export interface Dag {
  nodes: DagNode[]
  edges: Array<{ from: string; to: string }>
}

export interface StatsAggregate {
  requests: number
  errors: number
  errorRate: number
  latencyMs: { p50: number | null; p95: number | null; p99: number | null }
  tokens: { prompt: number; completion: number; total: number }
  costUsd: number
  averageCostUsd: number
  cacheHits: number
  cacheHitRate: number
  retryCount: number
  retryOverheadUsd: number
  cacheSavingsUsd: number
  piiDetections: Record<string, number>
  driftAlerts: Record<string, number>
}

export interface Stats {
  total: StatsAggregate
  groups?: Record<string, StatsAggregate>
}

export interface CostReport {
  total: StatsAggregate
  groups?: Record<string, StatsAggregate>
  topSpend: Record<string, Array<{ key: string; requests: number; costUsd: number }>>
  tasks: TaskRecord[]
}

export interface TaskRecord {
  schemaVersion: '1.0'
  rootRunId: string
  traceIds: string[]
  agentIds: string[]
  sessionIds: string[]
  outcome: 'ok' | 'running' | 'partial_error' | 'error' | 'blocked'
  callCount: number
  okCount: number
  errorCount: number
  blockedCount: number
  totalCostUsd: number
  tokens: { prompt: number; completion: number; total: number }
  totalLatencyMs: number
  retryCount: number
  toolCallCount: number
  toolCallsByName: Record<string, number>
}

const GROUP_BY_MESSAGE = `group_by must be one of ${JSON.stringify(Object.keys(GROUP_BY_FIELDS).sort())}`

function round(value: number, decimals: number): number {
  const factor = 10 ** decimals
  return Math.round(value * factor) / factor
}

function isError(s: SummaryLike): boolean {
  return s.status === 'error' || s.status === 'blocked'
}

/** Group summaries by sessionId — trace counts, cost, duration, agents. */
export function buildSessions(summaries: SummaryLike[]): SessionAggregate[] {
  const sessions = new Map<string, SessionAggregate>()
  for (const s of summaries) {
    const sessionId = s.sessionId
    if (!sessionId) continue
    let entry = sessions.get(sessionId)
    if (entry === undefined) {
      entry = {
        sessionId,
        traces: 0,
        errors: 0,
        totalCostUsd: 0,
        totalLatencyMs: 0,
        agents: [],
        firstWallTimeUtc: s.wallTimeUtc ?? null,
        lastWallTimeUtc: s.wallTimeUtc ?? null,
      }
      sessions.set(sessionId, entry)
    }
    entry.traces += 1
    if (isError(s)) entry.errors += 1
    entry.totalCostUsd = round(entry.totalCostUsd + (s.costUsd ?? 0), 8)
    entry.totalLatencyMs += s.latencyMs ?? 0
    const agent = s.agentId
    if (agent && !entry.agents.includes(agent)) entry.agents.push(agent)
    entry.lastWallTimeUtc = s.wallTimeUtc ?? entry.lastWallTimeUtc
  }
  return [...sessions.values()]
}

/** Aggregate calls into task records. Latency is summed work time, not wall time. */
export function buildTaskRecords(summaries: SummaryLike[]): TaskRecord[] {
  const byId = new Map(summaries.map((summary) => [summary.traceId, summary]))
  const roots = new Map<string, string>()
  const resolve = (summary: SummaryLike): string => {
    const chain: string[] = []
    const seen = new Set<string>()
    let current = summary
    let root = summary.traceId
    while (true) {
      const currentId = current.traceId
      const cached = roots.get(currentId)
      if (cached !== undefined) { root = cached; break }
      if (seen.has(currentId)) { root = [...seen].sort()[0] ?? currentId; break }
      seen.add(currentId)
      chain.push(currentId)
      const explicit = current.rootRunId || current.root_run_id || current.runId || current.run_id
      if (typeof explicit === 'string' && explicit.length > 0) { root = explicit; break }
      const parent = current.parentTraceId || current.parent_trace_id
      if (!parent) { root = currentId; break }
      const parentSummary = byId.get(parent)
      if (parentSummary === undefined) { root = parent; break }
      current = parentSummary
    }
    for (const id of chain) roots.set(id, root)
    return root
  }

  type Working = Omit<TaskRecord, 'outcome'> & { outcome: TaskRecord['outcome']; statuses: string[] }
  const tasks = new Map<string, Working>()
  for (const summary of summaries) {
    const rootRunId = resolve(summary)
    let task = tasks.get(rootRunId)
    if (task === undefined) {
      task = {
        schemaVersion: '1.0', rootRunId, traceIds: [], agentIds: [], sessionIds: [],
        outcome: 'ok', callCount: 0, okCount: 0, errorCount: 0, blockedCount: 0,
        totalCostUsd: 0, tokens: { prompt: 0, completion: 0, total: 0 },
        totalLatencyMs: 0, retryCount: 0, toolCallCount: 0, toolCallsByName: {}, statuses: [],
      }
      tasks.set(rootRunId, task)
    }
    if (!task.traceIds.includes(summary.traceId)) task.traceIds.push(summary.traceId)
    const agentId = summary.agentId || summary.agent_id
    const sessionId = summary.sessionId || summary.session_id
    if (agentId && !task.agentIds.includes(agentId)) task.agentIds.push(agentId)
    if (sessionId && !task.sessionIds.includes(sessionId)) task.sessionIds.push(sessionId)
    let status = (summary.status ?? 'ok').toLowerCase()
    if (status === 'success') status = 'ok'
    if (!['ok', 'running', 'pending', 'error', 'blocked'].includes(status)) status = 'error'
    task.statuses.push(status)
    task.callCount += 1
    task.okCount += Number(status === 'ok')
    task.errorCount += Number(status === 'error')
    task.blockedCount += Number(status === 'blocked')
    task.totalCostUsd += finite(summary.costUsd ?? summary.cost_usd)
    task.totalLatencyMs += Math.trunc(finite(summary.latencyMs ?? summary.latency_ms))
    task.retryCount += Math.trunc(finite(summary.retryCount ?? summary.retry_count))
    const usage = summary.usage ?? summary.tokenUsage ?? summary.token_usage
    task.tokens.prompt += Math.trunc(finite(usage?.promptTokens ?? (usage as Record<string, unknown> | undefined)?.['prompt_tokens']))
    task.tokens.completion += Math.trunc(finite(usage?.completionTokens ?? (usage as Record<string, unknown> | undefined)?.['completion_tokens']))
    const calls = summary.toolCalls ?? summary.tool_calls
    if (Array.isArray(calls)) {
      for (const call of calls) {
        const name = typeof call === 'string' ? call : call.name
        if (!name) continue
        task.toolCallCount += 1
        task.toolCallsByName[name] = (task.toolCallsByName[name] ?? 0) + 1
      }
    } else {
      task.toolCallCount += Math.trunc(finite(summary.toolCallCount ?? summary.tool_call_count))
      for (const [name, count] of Object.entries(summary.toolCallsByName ?? summary.tool_calls_by_name ?? {})) {
        task.toolCallsByName[name] = (task.toolCallsByName[name] ?? 0) + Math.trunc(finite(count))
      }
    }
  }

  return [...tasks.values()].map(({ statuses, ...task }) => {
    if (statuses.some((status) => status === 'running' || status === 'pending')) {
      task.outcome = 'running'
    } else if (statuses.some((status) => status === 'error' || status === 'blocked')) {
      task.outcome = statuses.includes('ok')
        ? 'partial_error'
        : statuses.includes('error') ? 'error' : 'blocked'
    }
    task.totalCostUsd = round(task.totalCostUsd, 8)
    task.tokens.total = task.tokens.prompt + task.tokens.completion
    task.toolCallsByName = Object.fromEntries(Object.entries(task.toolCallsByName).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0))
    return task
  })
}

function finite(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

/**
 * Agent call graph from parentTraceId links, with subtree rollups.
 *
 * Select nodes by `sessionId` or by `root` trace id (the root plus every
 * descendant). Returns null when `root` is given but unknown.
 */
export function buildDag(
  summaries: SummaryLike[],
  root?: string,
  sessionId?: string,
): Dag | null {
  const byId = new Map<string, SummaryLike>(summaries.map((s) => [s.traceId, s]))
  const children = new Map<string, string[]>()
  for (const s of summaries) {
    const parent = s.parentTraceId
    if (!parent) continue
    const siblings = children.get(parent)
    if (siblings === undefined) children.set(parent, [s.traceId])
    else siblings.push(s.traceId)
  }

  let selected: string[]
  if (sessionId !== undefined) {
    selected = summaries.filter((s) => s.sessionId === sessionId).map((s) => s.traceId)
  } else {
    if (root === undefined || !byId.has(root)) return null
    selected = []
    const stack = [root]
    const seen = new Set<string>()
    while (stack.length > 0) {
      const traceId = stack.pop()!
      if (seen.has(traceId)) continue // defensive: a parentTraceId cycle must not hang us
      seen.add(traceId)
      selected.push(traceId)
      stack.push(...(children.get(traceId) ?? []))
    }
  }

  const nodeSet = new Set(selected)

  const subtree = (traceId: string, seen: Set<string>): SubtreeRollup => {
    seen.add(traceId)
    const s = byId.get(traceId)!
    const rollup: SubtreeRollup = {
      traces: 1,
      errors: isError(s) ? 1 : 0,
      costUsd: s.costUsd ?? 0,
      latencyMs: s.latencyMs ?? 0,
    }
    for (const child of children.get(traceId) ?? []) {
      if (nodeSet.has(child) && !seen.has(child)) {
        const childRollup = subtree(child, seen)
        rollup.traces += childRollup.traces
        rollup.errors += childRollup.errors
        rollup.costUsd += childRollup.costUsd
        rollup.latencyMs += childRollup.latencyMs
      }
    }
    rollup.costUsd = round(rollup.costUsd, 8)
    return rollup
  }

  const nodes: DagNode[] = []
  for (const traceId of selected) {
    const s = byId.get(traceId)
    if (s === undefined) continue
    nodes.push({
      traceId,
      parentTraceId: s.parentTraceId ?? null,
      agentId: s.agentId ?? null,
      sessionId: s.sessionId ?? null,
      provider: s.provider ?? null,
      model: s.model ?? null,
      status: s.status ?? null,
      latencyMs: s.latencyMs ?? null,
      costUsd: s.costUsd ?? null,
      cacheHit: s.cacheHit ?? null,
      wallTimeUtc: s.wallTimeUtc ?? null,
      subtree: subtree(traceId, new Set()),
    })
  }
  const edges: Array<{ from: string; to: string }> = []
  for (const traceId of selected) {
    const s = byId.get(traceId)
    if (s === undefined) continue
    const parent = s.parentTraceId
    if (parent && nodeSet.has(parent)) edges.push({ from: parent, to: s.traceId })
  }
  return { nodes, edges }
}

/**
 * RED aggregates: rate, errors, latency percentiles, tokens, cost, cache, PII.
 *
 * Throws an Error for an unknown `groupBy` or an unparsable `since`.
 */
export function buildStats(
  summaries: SummaryLike[],
  groupBy?: string,
  since?: string,
): Stats {
  summaries = filterAndValidate(summaries, groupBy, since)

  const out: Stats = { total: aggregate(summaries) }
  if (groupBy !== undefined) {
    const groups = new Map<string, SummaryLike[]>()
    for (const s of summaries) {
      const key = groupKey(s, groupBy as GroupBy)
      const members = groups.get(key)
      if (members === undefined) groups.set(key, [s])
      else members.push(s)
    }
    out.groups = {}
    for (const [key, members] of groups) out.groups[key] = aggregate(members)
  }
  return out
}

export function buildCostReport(
  summaries: SummaryLike[],
  groupBy?: string,
  since?: string,
): CostReport {
  summaries = filterAndValidate(summaries, groupBy, since)

  const out: CostReport = {
    total: aggregate(summaries),
    topSpend: topSpend(summaries),
    tasks: buildTaskRecords(summaries),
  }
  if (groupBy !== undefined) {
    const groups = new Map<string, SummaryLike[]>()
    for (const s of summaries) {
      const key = groupKey(s, groupBy as GroupBy)
      const members = groups.get(key)
      if (members === undefined) groups.set(key, [s])
      else members.push(s)
    }
    out.groups = {}
    for (const [key, members] of groups) out.groups[key] = aggregate(members)
  }
  return out
}

function filterAndValidate(
  summaries: SummaryLike[],
  groupBy?: string,
  since?: string,
): SummaryLike[] {
  if (groupBy !== undefined && !(groupBy in GROUP_BY_FIELDS)) {
    throw new Error(GROUP_BY_MESSAGE)
  }
  if (since === undefined) return summaries
  const sinceMs = Date.parse(since)
  if (Number.isNaN(sinceMs)) {
    throw new Error(`invalid since timestamp: ${JSON.stringify(since)}`)
  }
  return summaries.filter(
    (s) => s.wallTimeUtc != null && Date.parse(s.wallTimeUtc) >= sinceMs,
  )
}

function groupKey(s: SummaryLike, groupBy: GroupBy): string {
  const field = GROUP_BY_FIELDS[groupBy]
  const value = s[field]
  if (value === undefined || value === null || value === '') return 'unknown'
  return String(value)
}

function aggregate(summaries: SummaryLike[]): StatsAggregate {
  const latencies = summaries
    .map((s) => s.latencyMs)
    .filter((v): v is number => v !== null && v !== undefined)
    .sort((a, b) => a - b)
  const errors = summaries.filter(isError).length
  const cacheHits = summaries.filter((s) => s.cacheHit).length
  let prompt = 0
  let completion = 0
  for (const s of summaries) {
    prompt += s.usage?.promptTokens ?? 0
    completion += s.usage?.completionTokens ?? 0
  }
  const pii: Record<string, number> = {}
  for (const s of summaries) {
    for (const entityType of s.piiEntityTypes ?? []) {
      pii[entityType] = (pii[entityType] ?? 0) + 1
    }
  }
  const drift: Record<string, number> = {}
  for (const s of summaries) {
    for (const metric of s.driftAlerts ?? []) {
      drift[metric] = (drift[metric] ?? 0) + 1
    }
  }
  const n = summaries.length
  const costUsd = round(
    summaries.reduce((sum, s) => sum + (s.costUsd ?? 0), 0),
    8,
  )
  return {
    requests: n,
    errors,
    errorRate: n > 0 ? round(errors / n, 4) : 0,
    latencyMs: {
      p50: percentile(latencies, 50),
      p95: percentile(latencies, 95),
      p99: percentile(latencies, 99),
    },
    tokens: { prompt, completion, total: prompt + completion },
    costUsd,
    averageCostUsd: n > 0 ? round(costUsd / n, 8) : 0,
    cacheHits,
    cacheHitRate: n > 0 ? round(cacheHits / n, 4) : 0,
    retryCount: summaries.reduce((sum, s) => sum + (s.retryCount ?? 0), 0),
    retryOverheadUsd: round(
      summaries.reduce((sum, s) => sum + (s.retryOverheadUsd ?? 0), 0),
      8,
    ),
    cacheSavingsUsd: round(
      summaries.reduce((sum, s) => sum + (s.cacheSavingsUsd ?? 0), 0),
      8,
    ),
    piiDetections: pii,
    driftAlerts: drift,
  }
}

function topSpend(
  summaries: SummaryLike[],
): Record<string, Array<{ key: string; requests: number; costUsd: number }>> {
  const dimensions: GroupBy[] = [
    'provider',
    'model',
    'agent_id',
    'session_id',
    'feature',
    'tenant',
    'user',
    'endpoint',
    'environment',
    'workflow',
    'tool',
    'middleware_chain',
  ]
  const out: Record<string, Array<{ key: string; requests: number; costUsd: number }>> = {}
  for (const dimension of dimensions) {
    const groups = new Map<string, { key: string; requests: number; costUsd: number }>()
    for (const s of summaries) {
      const key = groupKey(s, dimension)
      const entry = groups.get(key) ?? { key, requests: 0, costUsd: 0 }
      entry.requests += 1
      entry.costUsd = round(entry.costUsd + (s.costUsd ?? 0), 8)
      groups.set(key, entry)
    }
    out[dimension] = [...groups.values()]
      .sort((a, b) => b.costUsd - a.costUsd || b.requests - a.requests || a.key.localeCompare(b.key))
      .slice(0, 5)
  }
  return out
}

/** Nearest-rank percentile over an ascending list; null when empty. */
function percentile(sortedValues: number[], pct: number): number | null {
  if (sortedValues.length === 0) return null
  const rank = Math.max(1, Math.ceil((pct / 100) * sortedValues.length))
  return sortedValues[rank - 1]!
}
