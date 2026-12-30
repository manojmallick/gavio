/** Gateway — the entry point. Wires interceptors around a provider adapter. */

import { InterceptorContext } from './context.js'
import type { ControlPlaneRuntimeConfig } from './control-plane.js'
import { ConfigurationError, ProviderCancelledError, ProviderError } from './errors.js'
import type { GavioRuntimeExporter } from './exporters/index.js'
import { auditInterceptor, isAuditInterceptor } from './interceptors/audit/index.js'
import { isExecutorPolicy } from './interceptors/base.js'
import type {
  Executor,
  ExecutorPolicy,
  Interceptor,
  StreamJudgeContext,
  StreamingInterceptor,
} from './interceptors/base.js'
import { InterceptorChain } from './interceptors/chain.js'
import { envInspectEnabled, resolveInspectorConfig } from './inspector/config.js'
import type { InspectorConfig } from './inspector/config.js'
import { Inspector } from './inspector/inspector.js'
import type { TraceEmitter } from './inspector/emitter.js'
import { pipelineLints } from './inspector/server.js'
import type { PipelineInfo } from './inspector/server.js'
import { StreamBuffer } from './interceptors/reliability/stream-buffer.js'
import { ACTIVE_ADAPTER_KEY, ROUTING_DECISION_KEY } from './interceptors/reliability/router.js'
import { PricingProvider } from './pricing.js'
import { buildAdapter } from './providers/index.js'
import { assertPdfSupport, type ProviderAdapter } from './providers/base.js'
import { mockProvider } from './providers/mock.js'
import { GavioRequest } from './request.js'
import type { PdfInput } from './request.js'
import { RootRunResolver } from './root-run.js'
import type { GavioResponse } from './response.js'
import { Provider, coerceProvider } from './types.js'
import { enforceResidency } from './residency.js'
import type { ResidencyRequirement } from './residency.js'
import type {
  Message,
  PromptLineage,
  PromptLineageInit,
  ToolChoice,
  ToolDefinition,
} from './types.js'

export interface GatewayOptions {
  provider?: Provider | string
  model?: string
  adapter?: ProviderAdapter
  devMode?: boolean
  dryRun?: boolean
  pricing?: PricingProvider
  /**
   * Gavio Inspector (F-DX-09). Off by default — dev mode does NOT auto-enable
   * it. `true` enables with defaults; pass an {@link InspectorConfig} to tune
   * mode/port/etc. `GAVIO_INSPECT=1` enables it via the environment (with
   * `GAVIO_INSPECT_PORT` / `GAVIO_INSPECT_MODE` as defaults).
   */
  inspect?: boolean | InspectorConfig
  /**
   * Runtime event exporters. Adding one enables metadata-mode Inspector events
   * with no HTTP server unless `inspect` is also configured.
   */
  exporters?: GavioRuntimeExporter[]
  /** Runtime config loaded from the optional self-hosted control plane. */
  controlPlaneConfig?: ControlPlaneRuntimeConfig
}

export interface CompleteOptions {
  messages: Message[]
  model?: string
  agentId?: string | null
  parentTraceId?: string | null
  sessionId?: string | null
  residency?: ResidencyRequirement | string[] | null
  metadata?: Record<string, unknown>
  /** Binary image inputs, scanned for PII before the provider call (F-SEC-09). */
  images?: Uint8Array[]
  /** PDF inputs for provider adapters that support them (F-SEC-11). */
  pdfs?: PdfInput[]
  /** Provider sampling options (temperature, maxTokens, etc.). */
  options?: Record<string, unknown>
  /** Prompt provenance (F-OBS-04): template, variables, and RAG chunk sources. */
  lineage?: PromptLineage | PromptLineageInit | null
  /** Tools the model may call (F-ADP-03) — `ToolDefinition` objects. */
  tools?: ToolDefinition[] | null
  /** `auto`, `none`, `required` or `{ name }`. Ignored when `tools` is empty (F-ADP-03). */
  toolChoice?: ToolChoice | null
  /** Abort before dispatch or best-effort abort an in-flight provider call. */
  signal?: AbortSignal | null
}

export interface EmbedOptions {
  /** Input texts — one embedding vector is returned per text. */
  texts: string[]
  model?: string
  agentId?: string | null
  parentTraceId?: string | null
  sessionId?: string | null
  residency?: ResidencyRequirement | string[] | null
  metadata?: Record<string, unknown>
  /** Provider embedding options (dimensions, encoding format, etc.). */
  options?: Record<string, unknown>
  /** Abort before dispatch or best-effort abort an in-flight provider call. */
  signal?: AbortSignal | null
}

const DEFAULT_MODELS: Record<string, string> = {
  openai: 'gpt-4o',
  anthropic: 'claude-sonnet-4-6',
  openrouter: 'openai/gpt-4o',
  discovery_engine: 'discovery_engine',
  mock: 'mock',
}

/**
 * Routes a request through the interceptor pipeline to a provider.
 *
 * Construct with `new Gateway({ provider, model })` then chain `.use(...)` and
 * `.withAdapter(...)`. A single instance is safe to reuse — per-request state
 * lives in an {@link InterceptorContext} created fresh for every call.
 */
export class Gateway {
  private readonly providerHint: Provider | undefined
  private modelHint: string | undefined
  private adapterOverride: ProviderAdapter | undefined
  private readonly devMode: boolean
  private readonly dryRunMode: boolean
  private readonly pricing: PricingProvider
  private readonly exporters: GavioRuntimeExporter[]
  private readonly interceptors: Interceptor[] = []
  private readonly inspectorInstance: Inspector | null
  private readonly rootRunResolver = new RootRunResolver()
  readonly controlPlaneConfig: ControlPlaneRuntimeConfig | null

  constructor(options: GatewayOptions = {}) {
    this.providerHint = options.provider ? coerceProvider(options.provider) : undefined
    this.modelHint = options.model
    this.adapterOverride = options.adapter
    this.devMode = options.devMode ?? false
    this.dryRunMode = options.dryRun ?? false
    this.pricing = options.pricing ?? new PricingProvider()
    this.exporters = options.exporters ?? []
    this.controlPlaneConfig = options.controlPlaneConfig ?? null
    this.inspectorInstance = this.buildInspector(options.inspect)
    if (this.inspectorInstance !== null) {
      // /api/replay re-fires through this gateway's full pipeline (F-DX-11).
      this.inspectorInstance.replayHandler = (opts) => this.complete(opts)
      for (const exporter of this.exporters) {
        this.inspectorInstance.bus.subscribe((event) => exporter.exportEvent(event))
      }
    }
  }

  /**
   * Resolve the `inspect` option (or GAVIO_INSPECT=1) into an Inspector.
   * Strictly opt-in: with no option and no env var this returns null and the
   * request path is completely untouched.
   */
  private buildInspector(inspect: boolean | InspectorConfig | undefined): Inspector | null {
    const option: boolean | InspectorConfig | undefined =
      inspect ?? (envInspectEnabled() ? true : undefined)
    if ((option === undefined || option === false) && this.exporters.length === 0) return null
    if (option === undefined || option === false) {
      return new Inspector(
        resolveInspectorConfig({ enabled: true, mode: 'metadata', startServer: false }, this.devMode),
        () => this.pipelineInfo(),
        { pricing: this.pricing },
      )
    }
    const overrides: InspectorConfig = typeof option === 'object' ? option : {}
    const resolved = resolveInspectorConfig(
      { ...overrides, enabled: overrides.enabled ?? true },
      this.devMode,
    )
    if (!resolved.enabled) return null
    return new Inspector(resolved, () => this.pipelineInfo(), { pricing: this.pricing })
  }

  /** The Inspector attached to this gateway, or null when disabled. */
  get inspector(): Inspector | null {
    return this.inspectorInstance
  }

  /** Pipeline snapshot for the inspector's /api/pipeline endpoint (F-DX-10). */
  private pipelineInfo(): PipelineInfo {
    let provider: string
    let model: string
    try {
      const adapter = this.resolveAdapter()
      provider = adapter.providerName
      model = this.modelHint ?? this.resolveModel(adapter)
    } catch {
      provider = this.providerHint ?? 'unconfigured'
      model = this.modelHint ?? ''
    }
    const names = this.interceptors.map((i) => i.name)
    return {
      provider,
      model,
      devMode: this.devMode,
      dryRun: this.dryRunMode,
      interceptors: names.map((name) => ({ name })),
      lints: pipelineLints(names),
    }
  }

  /**
   * Build a Gateway from a config object or a JSON file path (F-DX-05).
   * Async so the config module loads lazily (avoids a circular import).
   */
  static async fromConfig(config: string | Record<string, unknown>): Promise<Gateway> {
    const mod = await import('./config.js')
    const data = typeof config === 'string' ? mod.loadConfig(config) : config
    return mod.buildFromConfig(data)
  }

  /** Register an interceptor or executor policy. First-registered = outermost. */
  use(interceptor: Interceptor): this {
    this.interceptors.push(interceptor)
    return this
  }

  /** Supply a provider adapter explicitly (overrides `provider`). */
  withAdapter(adapter: ProviderAdapter): this {
    this.adapterOverride = adapter
    return this
  }

  get model(): string {
    return this.modelHint ?? this.resolveModel(this.resolveAdapter())
  }

  get providerName(): string {
    return this.resolveAdapter().providerName
  }

  async complete(opts: CompleteOptions): Promise<GavioResponse> {
    const adapter = this.resolveAdapter()
    const model = opts.model ?? this.modelHint ?? this.resolveModel(adapter)

    const request = new GavioRequest({
      messages: opts.messages,
      model,
      provider: coerceProvider(adapter.providerName),
      agentId: opts.agentId ?? null,
      parentTraceId: opts.parentTraceId ?? null,
      sessionId: opts.sessionId ?? null,
      residency: opts.residency ?? null,
      options: opts.options ?? {},
      metadata: opts.metadata ?? {},
      images: opts.images ?? [],
      pdfs: opts.pdfs ?? [],
      lineage: opts.lineage ?? null,
      tools: opts.tools ?? null,
      toolChoice: opts.toolChoice ?? null,
      signal: opts.signal ?? null,
    })
    const ctx = this.contextForRequest(request)

    return this.executeTraced(request, ctx, adapter)
  }

  /**
   * Embed texts through the same interceptor pipeline as completions (F-SEC-10).
   *
   * Every input runs the full pre-interceptor chain — PII guard included —
   * before the provider's embedding API is called, and the post chain (audit,
   * metrics) runs on the way out. The response carries one vector per input in
   * {@link GavioResponse.embeddings} and empty `content`.
   */
  async embed(opts: EmbedOptions): Promise<GavioResponse> {
    const adapter = this.resolveAdapter()
    if (adapter.embed === undefined) {
      throw new ProviderError(`${adapter.providerName} does not support embeddings`)
    }
    const model = opts.model ?? this.modelHint ?? this.resolveModel(adapter)

    const request = new GavioRequest({
      messages: opts.texts.map((text) => ({ role: 'user', content: text })),
      model,
      provider: coerceProvider(adapter.providerName),
      agentId: opts.agentId ?? null,
      parentTraceId: opts.parentTraceId ?? null,
      sessionId: opts.sessionId ?? null,
      residency: opts.residency ?? null,
      options: opts.options ?? {},
      metadata: { ...(opts.metadata ?? {}), call_type: 'embedding' },
      signal: opts.signal ?? null,
    })
    const ctx = this.contextForRequest(request)

    return this.executeTraced(request, ctx, adapter, (req) => adapter.embed!(req))
  }

  /** Run the chain, bracketed by trace.start / trace.end when inspecting. */
  private async executeTraced(
    request: GavioRequest,
    ctx: InterceptorContext,
    adapter: ProviderAdapter,
    call?: Executor,
  ): Promise<GavioResponse> {
    if (this.inspectorInstance === null) {
      const { chain, executor } = this.buildPipeline(adapter, ctx, call)
      return chain.execute(request, ctx, executor)
    }

    const emitter = this.inspectorInstance.beginTrace(request)
    const { chain, executor } = this.buildPipeline(adapter, ctx, call, emitter)
    const startedAt = performance.now()
    emitter.traceStart(request, ctx)
    try {
      const response = await chain.execute(request, ctx, executor, emitter)
      emitter.traceEndOk(response, ctx, Math.round(performance.now() - startedAt))
      return response
    } catch (error) {
      // trace.error was already emitted by the chain; close the trace and rethrow.
      emitter.traceEndError(ctx, Math.round(performance.now() - startedAt))
      throw error
    }
  }

  /**
   * Stream a completion, buffering approved output for the full post pipeline.
   * Streaming interceptors inspect provider chunks as they arrive and can stop
   * generation before a hard policy breach reaches the caller (F-REL-10).
   */
  async *stream(opts: CompleteOptions): AsyncGenerator<string> {
    const adapter = this.resolveAdapter()
    if ((opts.pdfs?.length ?? 0) > 0) {
      throw new ConfigurationError('stream() does not support PDF inputs yet; use complete()')
    }
    if (adapter.stream === undefined || adapter.buildStreamResponse === undefined) {
      throw new ConfigurationError(`${adapter.providerName} does not support streaming`)
    }
    if ((opts.tools?.length ?? 0) > 0) {
      // Streamed chunks carry text only, so tools would be silently dropped.
      throw new ConfigurationError(
        'stream() does not support tools yet (streaming tool-call deltas are not implemented); use complete()',
      )
    }
    const model = opts.model ?? this.modelHint ?? this.resolveModel(adapter)

    const request = new GavioRequest({
      messages: opts.messages,
      model,
      provider: coerceProvider(adapter.providerName),
      agentId: opts.agentId ?? null,
      parentTraceId: opts.parentTraceId ?? null,
      sessionId: opts.sessionId ?? null,
      residency: opts.residency ?? null,
      options: opts.options ?? {},
      metadata: { ...(opts.metadata ?? {}), call_type: 'stream' },
    })
    const ctx = this.contextForRequest(request)
    ctx.state['gavio:streaming'] = true

    const startedAt = performance.now()
    const buffer = new StreamBuffer()
    let streamingInterceptors: StreamingInterceptor[] = []
    const streamStop: { value: { error: Error; interceptorName: string } | null } = { value: null }
    let rawText = ''
    let outputText = ''
    let chunkIndex = 0
    const judgeState: Record<string, unknown> = {}

    const applyInterceptors = async (
      input: string,
      startIndex: number,
      final: boolean,
    ): Promise<{ text: string; stop: { error: Error; interceptorName: string } | null }> => {
      let text = input
      for (let i = startIndex; i < streamingInterceptors.length; i++) {
        const interceptor = streamingInterceptors[i]!
        const streamState: StreamJudgeContext = {
          rawText,
          outputText,
          chunkIndex,
          state: judgeState,
          final,
        }
        const decision = await interceptor.onStreamChunk(text, streamState, ctx)
        if (typeof decision.text !== 'string') {
          throw new ConfigurationError(`Stream interceptor ${interceptor.name} returned non-text output`)
        }
        text = decision.text
        if (decision.stop) {
          if (decision.error === undefined) {
            throw new ConfigurationError(`Stream interceptor ${interceptor.name} stopped without an error`)
          }
          return { text, stop: { error: decision.error, interceptorName: interceptor.name } }
        }
      }
      return { text, stop: null }
    }

    const bufferingExecutor: Executor = async (req) => {
      const iterator = adapter.stream!(req)[Symbol.asyncIterator]()
      while (true) {
        const next = await iterator.next()
        if (next.done) break
        const chunk = next.value
        rawText += chunk
        const result = await applyInterceptors(chunk, 0, false)
        buffer.append(result.text)
        outputText += result.text
        chunkIndex++
        if (result.stop !== null) {
          streamStop.value = result.stop
          try {
            await iterator.return?.()
          } catch {
            // Preserve the policy decision if provider cleanup also fails.
          }
          break
        }
      }

      if (streamStop.value === null) {
        // Flush each judge's held suffix through downstream judges before the
        // ordinary post-interceptor pipeline sees the completed response.
        for (let i = 0; i < streamingInterceptors.length; i++) {
          const interceptor = streamingInterceptors[i]!
          const decision = await interceptor.onStreamChunk(
            '',
            { rawText, outputText, chunkIndex, state: judgeState, final: true },
            ctx,
          )
          if (typeof decision.text !== 'string') {
            throw new ConfigurationError(`Stream interceptor ${interceptor.name} returned non-text output`)
          }
          let text = decision.text
          let stopped: { error: Error; interceptorName: string } | null = null
          if (decision.stop) {
            if (decision.error === undefined) {
              throw new ConfigurationError(`Stream interceptor ${interceptor.name} stopped without an error`)
            }
            stopped = { error: decision.error, interceptorName: interceptor.name }
          } else if (i + 1 < streamingInterceptors.length) {
            const result = await applyInterceptors(text, i + 1, false)
            text = result.text
            stopped = result.stop
          }
          buffer.append(text)
          outputText += text
          if (stopped !== null) {
            streamStop.value = stopped
            break
          }
        }
      }
      return adapter.buildStreamResponse!(req, buffer.text(), startedAt)
    }

    if (this.inspectorInstance === null) {
      const { chain, executor } = this.buildPipeline(adapter, ctx, bufferingExecutor, undefined, true)
      streamingInterceptors = chain.streamInterceptors().filter(
        (interceptor) => !ctx.dryRun || interceptor.dryRunSafe !== false,
      )
      const response = await chain.execute(request, ctx, executor)
      // Post-interceptors have run on the fully buffered response; emit it now.
      yield response.content
      if (streamStop.value !== null) throw streamStop.value.error
      return
    }

    // Streaming is buffered (F-REL-06), so the inspector sees the same event
    // shape as complete(): trace.start → provider.call.* → trace.end.
    const emitter = this.inspectorInstance.beginTrace(request)
    const { chain, executor } = this.buildPipeline(adapter, ctx, bufferingExecutor, emitter, true)
    streamingInterceptors = chain.streamInterceptors().filter(
      (interceptor) => !ctx.dryRun || interceptor.dryRunSafe !== false,
    )
    emitter.traceStart(request, ctx)
    let response: GavioResponse
    try {
      response = await chain.execute(request, ctx, executor, emitter)
      if (streamStop.value === null) {
        emitter.traceEndOk(response, ctx, Math.round(performance.now() - startedAt))
      } else {
        emitter.traceError('interceptor', streamStop.value.error, streamStop.value.interceptorName)
        emitter.traceEndError(ctx, Math.round(performance.now() - startedAt))
      }
    } catch (error) {
      emitter.traceEndError(ctx, Math.round(performance.now() - startedAt))
      throw error
    }
    yield response.content
    if (streamStop.value !== null) throw streamStop.value.error
  }

  async healthCheck(): Promise<boolean> {
    return this.resolveAdapter().healthCheck()
  }

  private contextForRequest(request: GavioRequest): InterceptorContext {
    const ctx = InterceptorContext.fromRequest(request, this.dryRunMode)
    ctx.rootRunId = this.rootRunResolver.resolve(request.traceId, request.parentTraceId, request.metadata)
    return ctx
  }

  private buildPipeline(
    adapter: ProviderAdapter,
    ctx: InterceptorContext,
    call?: Executor,
    emitter?: TraceEmitter,
    strictReservationsOnly = false,
  ): { chain: InterceptorChain; executor: Executor } {
    let interceptors = [...this.interceptors]

    // Dev mode auto-wires a stdout audit sink if none was added.
    if (this.devMode && !interceptors.some(isAuditInterceptor)) {
      interceptors = [auditInterceptor(), ...interceptors]
    }

    const registeredPolicies = interceptors.filter(isExecutorPolicy).filter(
      (policy) => !strictReservationsOnly || policy.strictReservationInnermost === true,
    )
    const policies = [
      ...registeredPolicies.filter((policy) => policy.strictReservationInnermost !== true),
      ...registeredPolicies.filter((policy) => policy.strictReservationInnermost === true),
    ]
    const regular = interceptors.filter((i) => !isExecutorPolicy(i))
    const chain = new InterceptorChain(regular)

    let executor: Executor = async (request) => {
      const activeAdapter = (ctx.state[ACTIVE_ADAPTER_KEY] as ProviderAdapter | undefined) ?? adapter
      assertPdfSupport(activeAdapter, request)
      enforceResidency(
        request.residency,
        activeAdapter.endpointRegionsFor?.(request) ?? activeAdapter.endpointRegions ?? [],
        ctx,
      )
      if (request.signal?.aborted) {
        const dispatched = Number(ctx.state['gavio:provider-dispatch-count'] ?? 0) > 0
        throw new ProviderCancelledError(dispatched)
      }
      ctx.state['gavio:provider-dispatch-count'] =
        Number(ctx.state['gavio:provider-dispatch-count'] ?? 0) + 1
      const providerCall = activeAdapter === adapter
        ? call ?? ((req: GavioRequest) => adapter.complete(req))
        : (req: GavioRequest) => activeAdapter.complete(req)
      if (emitter === undefined) return providerCall(request)
      const route = ctx.state[ROUTING_DECISION_KEY] as Record<string, unknown> | undefined
      emitter.providerCallStart(request.provider, request.model, route === undefined ? undefined : {
        routeId: ctx.state['gavio:routing-route'],
        selectedRoute: route['selectedRoute'],
        selectionReason: route['selectionReason'],
        requestKeyHash: route['requestKeyHash'],
      })
      const startedAt = emitter.now()
      try {
        const response = await providerCall(request)
        emitter.providerCallEndOk(startedAt, response)
        return response
      } catch (error) {
        emitter.providerCallEndError(startedAt, error)
        throw error
      }
    }
    // Wrap so the first-registered policy ends up outermost.
    for (let i = policies.length - 1; i >= 0; i--) {
      executor = this.wrapPolicy(policies[i]!, executor, ctx)
    }
    return { chain, executor }
  }

  private wrapPolicy(
    policy: ExecutorPolicy,
    inner: Executor,
    ctx: InterceptorContext,
  ): Executor {
    return async (request: GavioRequest): Promise<GavioResponse> => {
      if (ctx.dryRun && policy.dryRunSafe === false) {
        return inner(request)
      }
      return policy.around(request, ctx, inner)
    }
  }

  private resolveAdapter(): ProviderAdapter {
    if (this.adapterOverride !== undefined) return this.adapterOverride
    if (this.devMode) {
      this.adapterOverride = mockProvider({ pricing: this.pricing })
      return this.adapterOverride
    }
    if (this.providerHint === undefined) {
      throw new ConfigurationError(
        'No provider configured. Pass { provider }, { adapter }, call .withAdapter(...), ' +
          'or set { devMode: true }.',
      )
    }
    this.adapterOverride = buildAdapter(this.providerHint, this.pricing)
    return this.adapterOverride
  }

  private resolveModel(adapter: ProviderAdapter): string {
    if (adapter.providerName === 'bedrock') {
      throw new ConfigurationError('Bedrock requires an explicit model or inference profile ID')
    }
    return DEFAULT_MODELS[adapter.providerName] ?? 'mock'
  }
}
