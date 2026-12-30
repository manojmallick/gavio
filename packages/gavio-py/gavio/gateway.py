"""Gateway — the entry point. Wires interceptors around a provider adapter."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

from .cancellation import CancellationToken
from .context import InterceptorContext
from .exceptions import ConfigurationError, ProviderCancelledError
from .exporters.base import GavioRuntimeExporter
from .inspector import Inspector, InspectorConfig
from .inspector.emitter import TraceEmitter
from .inspector.inspector import compute_lints
from .interceptors.audit import AuditInterceptor
from .interceptors.base import (
    Interceptor,
    StreamDecision,
    StreamJudgeContext,
)
from .interceptors.chain import Executor, InterceptorChain
from .interceptors.reliability.policy import ExecutorPolicy
from .interceptors.reliability.routing import ACTIVE_ADAPTER_KEY
from .interceptors.reliability.stream_buffer import StreamBuffer
from .pricing import PricingProvider
from .providers import ProviderAdapter, build_adapter
from .providers.base import assert_pdf_support
from .providers.mock import MockProvider
from .request import GavioRequest, PdfInput
from .residency import enforce_residency
from .response import GavioResponse
from .root_run import RootRunResolver
from .types import Message, PromptLineage, Provider

logger = logging.getLogger("gavio.gateway")


class Gateway:
    """Routes a request through the interceptor pipeline to a provider.

    Build via :meth:`Gateway.builder`. A single instance is safe to share
    across threads and async tasks — per-request state lives in an
    :class:`InterceptorContext` created fresh for every call.
    """

    def __init__(
        self,
        adapter: ProviderAdapter,
        model: str,
        interceptors: list[Interceptor],
        *,
        dry_run: bool = False,
        inspector: Inspector | None = None,
        control_plane_config: dict[str, Any] | None = None,
    ) -> None:
        self._adapter = adapter
        self._model = model
        self._dry_run = dry_run
        self._inspector = inspector
        self._root_run_resolver = RootRunResolver()
        self._control_plane_config = control_plane_config
        if inspector is not None:
            # /api/replay re-fires through this gateway — full chain, never bypassed.
            inspector.replay_handler = self.complete
        # Separate plain pre/post interceptors from executor-wrapping policies.
        registered_policies: list[ExecutorPolicy] = [
            i for i in interceptors if isinstance(i, ExecutorPolicy)
        ]
        # A strict reservation observes the request after outer retry/fallback
        # policies have made their final model choice, once per actual attempt.
        self._policies = [
            *[
                p
                for p in registered_policies
                if not getattr(p, "strict_reservation_innermost", False)
            ],
            *[p for p in registered_policies if getattr(p, "strict_reservation_innermost", False)],
        ]
        regular = [i for i in interceptors if not isinstance(i, ExecutorPolicy)]
        self._chain = InterceptorChain(regular)

    @staticmethod
    def builder() -> GatewayBuilder:
        return GatewayBuilder()

    @classmethod
    def from_config(cls, config: str | dict) -> Gateway:
        """Build a Gateway from a config dict or a JSON/YAML file path (F-DX-05)."""
        from .config import build_from_config, load_config

        data = config if isinstance(config, dict) else load_config(config)
        return build_from_config(data)

    @property
    def model(self) -> str:
        return self._model

    @property
    def provider_name(self) -> str:
        return self._adapter.provider_name

    @property
    def inspector(self) -> Inspector | None:
        """The Gavio Inspector, or None when inspection is disabled (default)."""
        return self._inspector

    @property
    def control_plane_config(self) -> dict[str, Any] | None:
        """Runtime config loaded from the optional self-hosted control plane."""
        return self._control_plane_config

    async def complete(
        self,
        messages: list[Message],
        *,
        model: str | None = None,
        agent_id: str | None = None,
        parent_trace_id: str | None = None,
        session_id: str | None = None,
        residency: str | list[str] | None = None,
        cancellation_token: CancellationToken | None = None,
        metadata: dict[str, Any] | None = None,
        images: list[bytes] | None = None,
        pdfs: list[PdfInput] | None = None,
        lineage: PromptLineage | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        **options: Any,
    ) -> GavioResponse:
        request = GavioRequest(
            messages=messages,
            model=model or self._model,
            provider=Provider.coerce(self._adapter.provider_name),
            agent_id=agent_id,
            parent_trace_id=parent_trace_id,
            session_id=session_id,
            residency=residency,
            cancellation_token=cancellation_token,
            options=options,
            metadata=metadata or {},
            images=images or [],
            pdfs=pdfs or [],
            lineage=lineage,
            tools=tools,
            tool_choice=tool_choice,
        )
        ctx = self._context_for_request(request)
        emitter = self._inspector.emitter(request) if self._inspector else None
        executor = self._build_executor(ctx, emitter)
        if emitter is None:
            return await self._chain.execute(request, ctx, executor)
        return await self._execute_traced(request, ctx, executor, emitter)

    async def stream(
        self,
        messages: list[Message],
        *,
        model: str | None = None,
        agent_id: str | None = None,
        parent_trace_id: str | None = None,
        session_id: str | None = None,
        residency: str | list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        pdfs: list[PdfInput] | None = None,
        **options: Any,
    ) -> AsyncIterator[str]:
        """Stream approved output after full post-processing.

        Streaming interceptors inspect provider chunks as they arrive and may
        stop generation before a hard policy breach reaches the caller (F-REL-10).
        """
        if pdfs:
            raise ConfigurationError("stream() does not support PDF inputs yet; use complete()")
        request = GavioRequest(
            messages=messages,
            model=model or self._model,
            provider=Provider.coerce(self._adapter.provider_name),
            agent_id=agent_id,
            parent_trace_id=parent_trace_id,
            session_id=session_id,
            residency=residency,
            options=options,
            metadata=metadata or {},
        )
        ctx = self._context_for_request(request)
        ctx.state["gavio:streaming"] = True
        started = time.monotonic()
        buffer = StreamBuffer()
        streaming_interceptors = [
            interceptor
            for interceptor in self._chain.streaming_interceptors()
            if not ctx.dry_run or interceptor.dry_run_safe
        ]
        stream_stop: dict[str, Any] | None = None
        stream_data: dict[str, Any] = {
            "raw_text": "",
            "output_text": "",
            "chunk_index": 0,
            "state": {},
        }

        async def apply_interceptors(
            text: str,
            start_index: int = 0,
            *,
            final: bool = False,
        ) -> tuple[str, dict[str, Any] | None]:
            for interceptor in streaming_interceptors[start_index:]:
                stream_context = StreamJudgeContext(
                    raw_text=stream_data["raw_text"],
                    output_text=stream_data["output_text"],
                    chunk_index=stream_data["chunk_index"],
                    final=final,
                    state=stream_data["state"],
                )
                decision = await interceptor.on_stream_chunk(text, stream_context, ctx)
                if not isinstance(decision, StreamDecision):
                    raise ConfigurationError(
                        f"stream interceptor {interceptor.name} returned an invalid decision"
                    )
                text = decision.text
                if decision.stop:
                    if decision.error is None:
                        raise ConfigurationError(
                            f"stream interceptor {interceptor.name} stopped without an error"
                        )
                    return text, {"error": decision.error, "interceptor_name": interceptor.name}
            return text, None

        async def provider_call(req: GavioRequest) -> GavioResponse:
            nonlocal stream_stop
            iterator = self._adapter.stream(req).__aiter__()
            while True:
                try:
                    chunk = await iterator.__anext__()
                except StopAsyncIteration:
                    break
                stream_data["raw_text"] += chunk
                approved, stopped = await apply_interceptors(chunk)
                buffer.append(approved)
                stream_data["output_text"] += approved
                stream_data["chunk_index"] += 1
                if stopped is not None:
                    stream_stop = stopped
                    ctx.state["gavio:stream-stop"] = stopped
                    close = getattr(iterator, "aclose", None)
                    if close is not None:
                        try:
                            await close()
                        except Exception:  # noqa: BLE001 - policy stop remains authoritative
                            pass
                    break

            if stream_stop is None:
                for index, interceptor in enumerate(streaming_interceptors):
                    stream_context = StreamJudgeContext(
                        raw_text=stream_data["raw_text"],
                        output_text=stream_data["output_text"],
                        chunk_index=stream_data["chunk_index"],
                        final=True,
                        state=stream_data["state"],
                    )
                    decision = await interceptor.on_stream_chunk("", stream_context, ctx)
                    if not isinstance(decision, StreamDecision):
                        raise ConfigurationError(
                            f"stream interceptor {interceptor.name} returned an invalid decision"
                        )
                    approved = decision.text
                    stopped: dict[str, Any] | None = None
                    if decision.stop:
                        if decision.error is None:
                            raise ConfigurationError(
                                f"stream interceptor {interceptor.name} stopped without an error"
                            )
                        stopped = {"error": decision.error, "interceptor_name": interceptor.name}
                    elif index + 1 < len(streaming_interceptors):
                        approved, stopped = await apply_interceptors(approved, index + 1)
                    buffer.append(approved)
                    stream_data["output_text"] += approved
                    if stopped is not None:
                        stream_stop = stopped
                        ctx.state["gavio:stream-stop"] = stopped
                        break
            return self._adapter.build_stream_response(req, buffer.text(), started)

        emitter = self._inspector.emitter(request) if self._inspector else None

        provider_executor = (
            emitter.wrap_provider_call(self._adapter.provider_name, provider_call, ctx)
            if emitter is not None
            else provider_call
        )

        async def buffering_executor(req: GavioRequest) -> GavioResponse:
            enforce_residency(req.residency, self._adapter.endpoint_regions_for(req), ctx)
            ctx.state["gavio:provider-dispatch-count"] = (
                int(ctx.state.get("gavio:provider-dispatch-count", 0)) + 1
            )
            return await provider_executor(req)

        strict_policies = [
            policy
            for policy in self._policies
            if getattr(policy, "strict_reservation_innermost", False)
        ]
        stream_executor: Executor = buffering_executor
        for policy in reversed(strict_policies):
            stream_executor = self._wrap_policy(policy, stream_executor, ctx)
        if emitter is None:
            response = await self._chain.execute(request, ctx, stream_executor)
        else:
            response = await self._execute_traced(request, ctx, stream_executor, emitter)
        # Post-interceptors have run on the fully buffered response; emit it now.
        yield response.content
        if stream_stop is not None:
            raise stream_stop["error"]

    async def embed(
        self,
        texts: list[str],
        *,
        model: str | None = None,
        agent_id: str | None = None,
        parent_trace_id: str | None = None,
        session_id: str | None = None,
        residency: str | list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        **options: Any,
    ) -> GavioResponse:
        """Embed texts through the same interceptor pipeline as completions (F-SEC-10).

        Every input runs the full pre-interceptor chain — PII guard included —
        before the provider's embedding API is called, and the post chain
        (audit, metrics) runs on the way out. The response carries one vector
        per input in :attr:`GavioResponse.embeddings` and empty ``content``.
        """
        request = GavioRequest(
            messages=[{"role": "user", "content": text} for text in texts],
            model=model or self._model,
            provider=Provider.coerce(self._adapter.provider_name),
            agent_id=agent_id,
            parent_trace_id=parent_trace_id,
            session_id=session_id,
            residency=residency,
            options=options,
            metadata={**(metadata or {}), "call_type": "embedding"},
        )
        ctx = self._context_for_request(request)
        emitter = self._inspector.emitter(request) if self._inspector else None
        executor = self._build_executor(ctx, emitter, call=self._adapter.embed)
        if emitter is None:
            return await self._chain.execute(request, ctx, executor)
        return await self._execute_traced(request, ctx, executor, emitter)

    def complete_sync(self, messages: list[Message], **kwargs: Any) -> GavioResponse:
        """Synchronous wrapper for non-async callers (scripts, Django views)."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.complete(messages, **kwargs))
        raise RuntimeError(
            "complete_sync() cannot be called from within a running event loop; "
            "use 'await gateway.complete(...)' instead"
        )

    async def health_check(self) -> bool:
        return await self._adapter.health_check()

    def _build_executor(
        self,
        ctx: InterceptorContext,
        emitter: TraceEmitter | None = None,
        call: Executor | None = None,
    ) -> Executor:
        async def base(request: GavioRequest) -> GavioResponse:
            active_adapter = ctx.state.get(ACTIVE_ADAPTER_KEY, self._adapter)
            assert_pdf_support(active_adapter, request)
            enforce_residency(request.residency, active_adapter.endpoint_regions_for(request), ctx)
            if request.cancellation_token is not None and request.cancellation_token.cancelled:
                dispatched = int(ctx.state.get("gavio:provider-dispatch-count", 0)) > 0
                raise ProviderCancelledError(dispatched)
            ctx.state["gavio:provider-dispatch-count"] = (
                int(ctx.state.get("gavio:provider-dispatch-count", 0)) + 1
            )
            if call is None:
                provider_call = active_adapter.complete
            elif active_adapter is self._adapter:
                provider_call = call
            elif request.metadata.get("call_type") == "embedding":
                provider_call = active_adapter.embed
            else:
                provider_call = active_adapter.complete
            if emitter is not None:
                return await emitter.wrap_provider_call(
                    active_adapter.provider_name, provider_call, ctx
                )(request)
            return await provider_call(request)

        executor: Executor = base
        # Wrap so the first-registered policy ends up outermost.
        for policy in reversed(self._policies):
            executor = self._wrap_policy(policy, executor, ctx)
        return executor

    def _context_for_request(self, request: GavioRequest) -> InterceptorContext:
        ctx = InterceptorContext.from_request(request, dry_run=self._dry_run)
        ctx.root_run_id = self._root_run_resolver.resolve(
            request.trace_id, request.parent_trace_id, request.metadata
        )
        return ctx

    async def _execute_traced(
        self,
        request: GavioRequest,
        ctx: InterceptorContext,
        executor: Executor,
        emitter: TraceEmitter,
    ) -> GavioResponse:
        """Run the chain bracketed by trace.start / trace.error / trace.end."""
        emitter.trace_start(request, ctx)
        try:
            response = await self._chain.execute(request, ctx, executor, emitter=emitter)
        except Exception as error:  # noqa: BLE001 - re-raised unchanged
            emitter.trace_error(error)
            emitter.trace_end_error(ctx)
            raise
        stream_stop = ctx.state.get("gavio:stream-stop")
        if isinstance(stream_stop, dict) and isinstance(stream_stop.get("error"), Exception):
            emitter.note_error("interceptor", str(stream_stop.get("interceptor_name", "stream")))
            emitter.trace_error(stream_stop["error"])
            emitter.trace_end_error(ctx)
        else:
            emitter.trace_end(response, ctx)
        return response

    @staticmethod
    def _wrap_policy(policy: ExecutorPolicy, inner: Executor, ctx: InterceptorContext) -> Executor:
        async def wrapped(request: GavioRequest) -> GavioResponse:
            if ctx.dry_run and not policy.dry_run_safe:
                return await inner(request)
            return await policy.around(request, ctx, inner)

        return wrapped


class GatewayBuilder:
    """Fluent builder for :class:`Gateway`."""

    def __init__(self) -> None:
        self._provider: Provider | None = None
        self._model: str | None = None
        self._adapter: ProviderAdapter | None = None
        self._interceptors: list[Interceptor] = []
        self._dev_mode = False
        self._dry_run = False
        self._pricing = PricingProvider()
        self._inspect: InspectorConfig | None = None
        self._exporters: list[GavioRuntimeExporter] = []
        self._control_plane_client: Any | None = None

    def provider(self, provider: Provider | str) -> GatewayBuilder:
        self._provider = Provider.coerce(provider)
        return self

    def model(self, model: str) -> GatewayBuilder:
        self._model = model
        return self

    def adapter(self, adapter: ProviderAdapter) -> GatewayBuilder:
        self._adapter = adapter
        return self

    def use(self, interceptor: Interceptor) -> GatewayBuilder:
        self._interceptors.append(interceptor)
        return self

    def pricing(self, pricing: PricingProvider) -> GatewayBuilder:
        self._pricing = pricing
        return self

    def dev_mode(self, enabled: bool = True) -> GatewayBuilder:
        self._dev_mode = enabled
        return self

    def dry_run(self, enabled: bool = True) -> GatewayBuilder:
        self._dry_run = enabled
        return self

    def inspect(self, value: bool | InspectorConfig = True) -> GatewayBuilder:
        """Enable the Gavio Inspector (F-DX-09) — off by default.

        Pass True for defaults or an :class:`~gavio.inspector.InspectorConfig`
        for explicit settings. Dev mode never enables this implicitly.
        """
        if isinstance(value, InspectorConfig):
            self._inspect = replace(value, enabled=True)
        else:
            self._inspect = InspectorConfig(enabled=True) if value else None
        return self

    def exporter(self, exporter: GavioRuntimeExporter) -> GatewayBuilder:
        """Subscribe a runtime event exporter.

        Exporters use the Inspector event stream but do not start the web UI by
        default. If inspection was otherwise disabled, adding an exporter enables
        metadata-mode events with ``start_server=False``.
        """
        self._exporters.append(exporter)
        return self

    def control_plane(
        self,
        url: str,
        runtime_key: str,
        policy_source: str,
        *,
        cache_path: str | None = None,
        fail_mode: str = "open",
        timeout_seconds: float = 2.0,
    ) -> GatewayBuilder:
        """Load runtime config from an optional self-hosted control plane."""
        from .control_plane import ControlPlaneClient

        self._control_plane_client = ControlPlaneClient(
            url,
            runtime_key,
            policy_source,
            cache_path=cache_path,
            fail_mode=fail_mode,  # type: ignore[arg-type]
            timeout_seconds=timeout_seconds,
        )
        return self

    def build(self) -> Gateway:
        adapter = self._resolve_adapter()
        model = self._model or _default_model(adapter)
        interceptors = list(self._interceptors)
        control_plane_config = (
            self._control_plane_client.load_config() if self._control_plane_client else None
        )

        # Dev mode auto-wires a stdout audit sink if none was added.
        if self._dev_mode and not any(isinstance(i, AuditInterceptor) for i in interceptors):
            interceptors.insert(0, AuditInterceptor())

        inspector = self._build_inspector(adapter, model, interceptors)
        if inspector is not None:
            for exporter in self._exporters:
                inspector.bus.subscribe(exporter.export_event)
        return Gateway(
            adapter,
            model,
            interceptors,
            dry_run=self._dry_run,
            inspector=inspector,
            control_plane_config=control_plane_config,
        )

    def _build_inspector(
        self,
        adapter: ProviderAdapter,
        model: str,
        interceptors: list[Interceptor],
    ) -> Inspector | None:
        config = self._resolve_inspector_config()
        if config is None and self._exporters:
            config = InspectorConfig(enabled=True, mode="metadata", start_server=False)
        if config is None or not config.enabled:
            return None
        config.validate(dev_mode=self._dev_mode)
        names = [i.name for i in interceptors]
        pipeline = {
            "provider": adapter.provider_name,
            "model": model,
            "devMode": self._dev_mode,
            "dryRun": self._dry_run,
            "interceptors": [{"name": name} for name in names],
            "lints": compute_lints(names),
        }
        inspector = Inspector(config, pipeline, dev_mode=self._dev_mode)
        inspector.pricing = self._pricing
        if config.start_server:
            inspector.start_server()
        return inspector

    def _resolve_inspector_config(self) -> InspectorConfig | None:
        """Merge the builder setting with GAVIO_INSPECT* environment variables."""
        config = self._inspect
        if config is None and os.environ.get("GAVIO_INSPECT", "").lower() in ("1", "true"):
            config = InspectorConfig(enabled=True)
        if config is None:
            return None
        if port := os.environ.get("GAVIO_INSPECT_PORT"):
            config = replace(config, port=int(port))
        if mode := os.environ.get("GAVIO_INSPECT_MODE"):
            config = replace(config, mode=mode)
        return config

    def _resolve_adapter(self) -> ProviderAdapter:
        if self._adapter is not None:
            return self._adapter
        if self._dev_mode:
            return MockProvider(pricing=self._pricing)
        if self._provider is None:
            raise ConfigurationError(
                "No provider configured. Call .provider(...), .adapter(...), or .dev_mode(True)."
            )
        return build_adapter(self._provider, pricing=self._pricing)


def _default_model(adapter: ProviderAdapter) -> str:
    if adapter.provider_name == "bedrock":
        raise ConfigurationError("Bedrock requires an explicit model or inference profile ID")
    return {
        "openai": "gpt-4o",
        "anthropic": "claude-sonnet-4-6",
        "openrouter": "openai/gpt-4o",
        "discovery_engine": "discovery_engine",
        "mock": "mock",
    }.get(adapter.provider_name, "mock")
