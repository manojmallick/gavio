"""AuditInterceptor (F-OBS-01) — captures a full record of every call."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING

from ..._ids import new_trace_id
from ...context import InterceptorContext
from ...request import GavioRequest
from ...response import GavioResponse
from ..base import Interceptor
from .record import AuditRecord
from .sink import AuditSink
from .sinks.stdout import StdoutSink

logger = logging.getLogger("gavio.audit")

if TYPE_CHECKING:
    from ...prompts.judge import ClassifierJudgeAuditEntry

_PROMPT_HASH_KEY = "audit_prompt_hash"
_LINEAGE_KEY = "audit_lineage"
_SUBJECT_ID_KEY = "audit_subject_id"
_STARTED_NS_KEY = "audit_started_ns"
_PROVIDER_KEY = "audit_provider"
_MODEL_KEY = "audit_model"
_WRITTEN_KEY = "audit_written"


class AuditInterceptor(Interceptor):
    """Build an :class:`AuditRecord` per request and write it to a sink.

    Register this as the outermost interceptor so its ``after`` runs last and
    sees the final, fully-processed response. It hashes the (already PII-
    redacted) prompt in ``before`` and the response in ``after`` — content is
    never stored, only digests and metadata.

    With ``hash_chain=True`` (F-OBS-02) each record's ``previous_hash`` is set to
    the SHA-256 of the previous record, forming a tamper-evident chain that
    :func:`gavio.interceptors.audit.verify_chain` can validate.
    """

    def __init__(self, sink: AuditSink | str | None = None, hash_chain: bool = False) -> None:
        self.sink = _resolve_sink(sink)
        self.hash_chain = hash_chain
        self._last_hash = ""
        self._chain_lock = asyncio.Lock()

    @property
    def name(self) -> str:
        return "audit"

    @property
    def dry_run_safe(self) -> bool:
        # Auditing is observation-only, so it always runs.
        return True

    async def before(self, request: GavioRequest, ctx: InterceptorContext) -> GavioRequest:
        ctx.state[_PROMPT_HASH_KEY] = AuditRecord.hash_text(request.prompt_text())
        ctx.state[_STARTED_NS_KEY] = time.perf_counter_ns()
        ctx.state[_PROVIDER_KEY] = request.provider.value
        ctx.state[_MODEL_KEY] = request.model
        if request.lineage is not None:
            ctx.state[_LINEAGE_KEY] = request.lineage
        subject_id = request.metadata.get("subject_id")
        if subject_id is not None:
            ctx.state[_SUBJECT_ID_KEY] = str(subject_id)
        return request

    async def after(self, response: GavioResponse, ctx: InterceptorContext) -> GavioResponse:
        record = AuditRecord(
            trace_id=response.trace_id,
            parent_trace_id=ctx.parent_trace_id,
            agent_id=ctx.agent_id,
            session_id=ctx.session_id,
            subject_id=ctx.state.get(_SUBJECT_ID_KEY),
            timestamp_utc=AuditRecord.now_utc(),
            provider=response.provider,
            model=response.model,
            model_version=response.model_version,
            prompt_hash=ctx.state.get(_PROMPT_HASH_KEY, ""),
            response_hash=AuditRecord.hash_text(response.content),
            token_usage=response.usage,
            cost_usd=response.cost_usd,
            latency_ms=response.latency_ms,
            pii_entity_types=list(ctx.pii_entity_types),
            pii_entity_counts=dict(ctx.pii_entity_counts),
            interceptors_fired=list(ctx.interceptors_fired),
            cache_hit=response.cache_hit,
            cache_type=response.cache_type.value if response.cache_type else None,
            guardrail_outcome=ctx.guardrail_outcome,
            risk_score=ctx.risk_score,
            lineage=ctx.state.get(_LINEAGE_KEY),
            tool_calls=[
                {"name": call.name, "arguments_hash": call.arguments_hash()}
                for call in response.tool_calls
            ],
            mcp_calls=[
                dict(event)
                for event in ctx.state.get("mcp_governance_events", [])
                if isinstance(event, dict)
            ],
            loop_guard=dict(ctx.loop_guard) if ctx.loop_guard is not None else None,
            root_run_id=ctx.root_run_id,
            retry_count=ctx.retry_count,
            status="ok",
            data_residency=[dict(event) for event in ctx.state.get("data_residency_events", [])],
        )
        if self.hash_chain:
            await self._append(record, strict=False)
        else:
            try:
                await self.sink.write(record)
            except Exception:  # noqa: BLE001 - auditing must never break the call
                logger.exception("audit sink write failed for trace %s", record.trace_id)
        response.audit = record
        ctx.state[_WRITTEN_KEY] = True
        return response

    async def on_error(self, error: Exception, ctx: InterceptorContext) -> None:
        """Persist a content-free failure record so task outcomes include failed calls."""
        if ctx.state.get(_WRITTEN_KEY):
            return
        started = ctx.state.get(_STARTED_NS_KEY)
        latency_ms = max(0, (time.perf_counter_ns() - started) // 1_000_000) if started else 0
        blocked = ctx.guardrail_outcome == "FAIL" or (
            ctx.loop_guard is not None and ctx.loop_guard.get("action") == "stop"
        ) or bool(ctx.state.get("data_residency_blocked")) or bool(
            ctx.state.get("mcp_governance_blocked")
        )
        status = "blocked" if blocked else "error"
        record = AuditRecord(
            trace_id=ctx.trace_id,
            parent_trace_id=ctx.parent_trace_id,
            agent_id=ctx.agent_id,
            session_id=ctx.session_id,
            timestamp_utc=AuditRecord.now_utc(),
            provider=str(ctx.state.get(_PROVIDER_KEY, "unknown")),
            model=str(ctx.state.get(_MODEL_KEY, "unknown")),
            prompt_hash=ctx.state.get(_PROMPT_HASH_KEY, AuditRecord.hash_text("")),
            response_hash=AuditRecord.hash_text(""),
            latency_ms=latency_ms,
            interceptors_fired=list(ctx.interceptors_fired),
            guardrail_outcome=ctx.guardrail_outcome,
            loop_guard=dict(ctx.loop_guard) if ctx.loop_guard is not None else None,
            mcp_calls=[
                dict(event)
                for event in ctx.state.get("mcp_governance_events", [])
                if isinstance(event, dict)
            ],
            root_run_id=ctx.root_run_id,
            retry_count=ctx.retry_count,
            status=status,
            error_type=type(error).__name__,
            data_residency=[dict(event) for event in ctx.state.get("data_residency_events", [])],
        )
        if self.hash_chain:
            await self._append(record, strict=False)
        else:
            try:
                await self.sink.write(record)
            except Exception:  # noqa: BLE001 - auditing must never break the call
                logger.exception("audit sink write failed for trace %s", record.trace_id)
        ctx.state[_WRITTEN_KEY] = True

    async def record_judge_verdict(self, entry: ClassifierJudgeAuditEntry) -> None:
        """Append one classifier verdict, failing closed if a hash-chained write fails."""
        if not self.hash_chain:
            raise RuntimeError("classifier judge audit requires hash_chain=True")
        record = AuditRecord(
            trace_id=new_trace_id(),
            provider="classifier_judge",
            model=entry.result.adapter or "unknown",
            timestamp_utc=AuditRecord.now_utc(),
            prompt_hash=entry.prompt_hash,
            response_hash=entry.response_hash,
            classifier_judge=entry.to_dict(),
        )
        await self._append(record, strict=True)

    async def _append(self, record: AuditRecord, *, strict: bool) -> None:
        async with self._chain_lock:
            record.previous_hash = self._last_hash
            try:
                await self.sink.write(record)
            except Exception:  # noqa: BLE001 - strict judge writes propagate
                if strict:
                    raise
                logger.exception("audit sink write failed for trace %s", record.trace_id)
                return
            self._last_hash = record.content_hash()


def _resolve_sink(sink: AuditSink | str | None) -> AuditSink:
    if sink is None:
        return StdoutSink()
    if isinstance(sink, str):
        if sink in ("stdout://", "stdout"):
            return StdoutSink()
        if sink.startswith("jsonl://"):
            from .sinks.jsonl import JsonlSink

            return JsonlSink(sink.removeprefix("jsonl://"))
        raise ValueError(f"Unknown audit sink: {sink!r}")
    return sink
