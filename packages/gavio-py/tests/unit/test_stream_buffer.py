"""Tests for streaming reliability / StreamBuffer (F-REL-06)."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from gavio import Gateway
from gavio.context import InterceptorContext
from gavio.exceptions import PiiBlockedError
from gavio.inspector import InspectorConfig
from gavio.interceptors.audit import AuditInterceptor, AuditRecord
from gavio.interceptors.audit.sink import AuditSink
from gavio.interceptors.base import (
    Interceptor,
    StreamDecision,
    StreamingInterceptor,
    StreamJudgeContext,
)
from gavio.interceptors.executor import ExecutorPolicy
from gavio.interceptors.governance import (
    InMemoryStrictBudgetStore,
    StrictBudgetAdmission,
    StrictBudgetLimit,
    StrictBudgetPolicy,
)
from gavio.interceptors.pii import PiiStreamJudge
from gavio.interceptors.reliability import StreamBuffer
from gavio.providers.base import ProviderAdapter
from gavio.request import GavioRequest
from gavio.response import GavioResponse


class CollectingSink(AuditSink):
    def __init__(self) -> None:
        self.records: list[AuditRecord] = []

    async def write(self, record: AuditRecord) -> None:
        self.records.append(record)


class ShoutInterceptor(Interceptor):
    """A post-interceptor that rewrites the response content."""

    @property
    def name(self) -> str:
        return "shout"

    async def after(self, response: GavioResponse, ctx: InterceptorContext) -> GavioResponse:
        response.content = response.content.upper()
        return response


class InjectIbanInterceptor(Interceptor):
    @property
    def name(self) -> str:
        return "inject-iban"

    async def after(self, response: GavioResponse, ctx: InterceptorContext) -> GavioResponse:
        response.content += " GB82 WEST 1234 5698 7654 32"
        return response


class CountingExecutorPolicy(ExecutorPolicy):
    def __init__(self) -> None:
        self.calls = 0

    @property
    def name(self) -> str:
        return "stream-retry-policy"

    async def around(self, request, ctx, call_next):
        self.calls += 1
        return await call_next(request)


class ScriptedAdapter(ProviderAdapter):
    def __init__(self, chunks: list[str]) -> None:
        super().__init__()
        self.chunks = chunks
        self.consumed_chunks = 0

    @property
    def provider_name(self) -> str:
        return "mock"

    async def complete(self, request: GavioRequest) -> GavioResponse:
        return self.build_stream_response(request, "".join(self.chunks), time.monotonic())

    async def stream(self, request: GavioRequest):
        for chunk in self.chunks:
            self.consumed_chunks += 1
            yield chunk

    async def health_check(self) -> bool:
        return True


def test_stream_buffer_accumulates():
    buf = StreamBuffer()
    assert buf.text() == "" and len(buf) == 0
    buf.append("ab")
    buf.append("cd")
    assert buf.text() == "abcd"
    assert len(buf) == 4


async def test_stream_emits_buffered_content():
    gw = Gateway.builder().dev_mode(True).build()
    chunks = [c async for c in gw.stream(messages=[{"role": "user", "content": "hi there"}])]
    full = "".join(chunks)
    assert full.strip() == "[mock reply] hi there"


async def test_stream_reserves_and_settles_without_running_other_executor_policies():
    store = InMemoryStrictBudgetStore()
    unrelated_policy = CountingExecutorPolicy()
    strict = StrictBudgetPolicy(
        "stream-test",
        resolve_admission=lambda _request, _ctx: StrictBudgetAdmission(
            (StrictBudgetLimit("stream-tenant", "1.00"),), "0.30"
        ),
        resolve_actual_usd=lambda _request, _response: "0.20",
        store=store,
    )
    gw = Gateway.builder().dev_mode(True).use(unrelated_policy).use(strict).build()
    full = "".join(
        [c async for c in gw.stream(messages=[{"role": "user", "content": "stream once"}])]
    )
    assert "stream once" in full
    assert unrelated_policy.calls == 0
    assert store.totals("stream-tenant").settled_usd == "0.200000000000"
    assert store.totals("stream-tenant").reserved_usd == "0.000000000000"


async def test_post_interceptor_runs_on_full_buffered_response():
    sink = CollectingSink()
    gw = Gateway.builder().dev_mode(True).use(AuditInterceptor(sink=sink)).build()
    full = "".join(
        [c async for c in gw.stream(messages=[{"role": "user", "content": "hello world"}])]
    )

    # Audit (a post-interceptor) saw the complete response, not a partial chunk.
    assert len(sink.records) == 1
    assert sink.records[0].response_hash == hashlib.sha256(full.encode()).hexdigest()
    assert "audit" in sink.records[0].interceptors_fired


async def test_post_interceptor_can_rewrite_before_emit():
    # A rewrite in `after` must be visible to the caller — proof the stream is
    # buffered before post-interceptors run, not emitted raw.
    gw = Gateway.builder().dev_mode(True).use(ShoutInterceptor()).build()
    full = "".join([c async for c in gw.stream(messages=[{"role": "user", "content": "quiet"}])])
    assert full == full.upper()
    assert "[MOCK REPLY] QUIET" in full


async def test_stream_judge_stops_on_iban_split_across_chunks_and_emits_safe_prefix():
    vector_path = (
        Path(__file__).parents[4] / "test-vectors" / "stream-judge" / "iban-hard-stop.json"
    )
    vector = json.loads(vector_path.read_text(encoding="utf-8"))
    adapter = ScriptedAdapter(vector["chunks"])
    gw = (
        Gateway.builder()
        .adapter(adapter)
        .inspect(InspectorConfig(start_server=False))
        .use(PiiStreamJudge())
        .build()
    )
    output: list[str] = []
    caught: PiiBlockedError | None = None

    try:
        async for chunk in gw.stream(messages=[{"role": "user", "content": "check output"}]):
            output.append(chunk)
    except PiiBlockedError as error:
        caught = error

    assert "".join(output) == vector["expectedSafePrefix"]
    assert "GB82" not in "".join(output)
    assert adapter.consumed_chunks == vector["consumedChunks"]
    assert caught is not None
    assert vector["blockedEntityType"] in caught.entity_types
    assert gw.inspector is not None
    summary = gw.inspector.buffer.summaries()[-1]
    assert summary["status"] == "blocked"
    trace = gw.inspector.buffer.get(summary["traceId"])
    assert trace is not None
    judge_event = next(
        event
        for event in trace["events"]
        if event["type"] == "interceptor.after.end"
        and event["data"].get("name") == "pii_stream_judge"
    )
    assert judge_event["data"]["decision"]["pii_stream_judge"]["stream"]["entityTypes"] == ["IBAN"]


async def test_stream_judge_rechecks_final_post_interceptor_output_before_emit():
    adapter = ScriptedAdapter(["safe provider output"])
    gw = (
        Gateway.builder()
        .adapter(adapter)
        .use(PiiStreamJudge())
        .use(InjectIbanInterceptor())
        .build()
    )
    output: list[str] = []
    caught: PiiBlockedError | None = None

    try:
        async for chunk in gw.stream(messages=[{"role": "user", "content": "check output"}]):
            output.append(chunk)
    except PiiBlockedError as error:
        caught = error

    assert output == []
    assert caught is not None


async def test_stream_judge_dry_run_records_split_match_once_and_defers_inspector_decision():
    judge = PiiStreamJudge()
    ctx = InterceptorContext(trace_id="stream-dry-run", dry_run=True)
    ctx.state["gavio:streaming"] = True
    state: dict[str, object] = {}
    chunks = ["Account GB82 WEST 1234 ", "5698 7654 32. ", "More safe text."]
    output = ""
    raw_text = ""
    for chunk_index, chunk in enumerate(chunks):
        raw_text += chunk
        decision = await judge.on_stream_chunk(
            chunk,
            StreamJudgeContext(
                raw_text=raw_text,
                output_text=output,
                chunk_index=chunk_index,
                state=state,
            ),
            ctx,
        )
        output += decision.text
    final = await judge.on_stream_chunk(
        "",
        StreamJudgeContext(
            raw_text=raw_text,
            output_text=output,
            chunk_index=len(chunks),
            final=True,
            state=state,
        ),
        ctx,
    )
    output += final.text
    assert "GB82 WEST 1234 5698 7654 32" in output
    assert ctx.pii_entity_counts["IBAN"] == 1
    assert ctx.drain_inspect() == {}
    response = GavioResponse(
        trace_id="stream-dry-run", content=raw_text, model="mock", provider="mock"
    )
    await judge.after(response, ctx)
    assert ctx.pii_entity_counts["IBAN"] == 1
    decision = ctx.drain_inspect()["pii_stream_judge"]
    assert decision["stream"]["action"] == "would_block"
    assert decision["stream"]["entityTypes"] == ["IBAN"]


async def test_stream_skips_interceptors_marked_unsafe_for_dry_run():
    class UnsafeStreamingInterceptor(StreamingInterceptor):
        def __init__(self) -> None:
            self.calls = 0

        @property
        def name(self) -> str:
            return "unsafe-stream-hook"

        @property
        def dry_run_safe(self) -> bool:
            return False

        async def on_stream_chunk(self, chunk, stream, ctx):
            self.calls += 1
            return StreamDecision(chunk)

    adapter = ScriptedAdapter(["safe text"])
    unsafe = UnsafeStreamingInterceptor()
    gateway = Gateway.builder().adapter(adapter).dry_run().use(unsafe).build()
    output = "".join(
        [chunk async for chunk in gateway.stream(messages=[{"role": "user", "content": "check"}])]
    )
    assert output == "safe text"
    assert unsafe.calls == 0
