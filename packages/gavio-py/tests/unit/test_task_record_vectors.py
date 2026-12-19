"""F-AGT-01 task aggregation parity against the shared SDK vectors."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gavio import Gateway
from gavio.inspector.analytics import build_cost_report, build_task_records
from gavio.inspector.store import summary_from_record
from gavio.interceptors.audit import AuditInterceptor
from gavio.interceptors.reliability import RetryInterceptor
from gavio.providers.mock import MockProvider
from gavio.request import GavioRequest

_VECTOR = Path(__file__).resolve().parents[4] / "test-vectors/task-record/task-record.json"
_CASES = json.loads(_VECTOR.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", _CASES, ids=lambda case: case["id"])
def test_task_record_vectors(case: dict) -> None:
    assert build_task_records(case["summaries"]) == [case["expected"]]


def test_task_records_do_not_copy_content_fields() -> None:
    result = build_task_records(
        [
            {
                "traceId": "trace-privacy",
                "status": "ok",
                "prompt": "sensitive prompt",
                "content": "sensitive response",
                "toolCalls": [{"name": "lookup", "arguments": {"secret": "sensitive-value"}}],
            }
        ]
    )
    encoded = json.dumps(result)
    assert "sensitive" not in encoded
    assert "arguments" not in encoded


async def test_failed_calls_are_written_as_content_free_audit_records() -> None:
    class FailingProvider(MockProvider):
        async def complete(self, request: GavioRequest):
            raise RuntimeError("sensitive provider error text")

    class Sink:
        def __init__(self) -> None:
            self.records = []

        async def write(self, record):
            self.records.append(record)

    sink = Sink()
    gateway = (
        Gateway.builder()
        .adapter(FailingProvider())
        .model("mock")
        .use(AuditInterceptor(sink))
        .build()
    )
    with pytest.raises(RuntimeError):
        await gateway.complete(
            [{"role": "user", "content": "sensitive prompt"}],
            metadata={"runId": "failed-task"},
        )
    assert len(sink.records) == 1
    record = sink.records[0]
    assert record.root_run_id == "failed-task"
    assert record.status == "error"
    assert record.error_type == "RuntimeError"
    serialized = record.to_json()
    assert "sensitive prompt" not in serialized
    assert "sensitive provider error text" not in serialized


def test_cost_report_groups_new_jsonl_and_legacy_records_by_task() -> None:
    new_record = {
        "trace_id": "jsonl-root",
        "root_run_id": "jsonl-task",
        "provider": "mock",
        "model": "mock",
        "timestamp_utc": "2026-10-01T00:00:00Z",
        "status": "error",
        "latency_ms": 12,
        "retry_count": 2,
        "cost_usd": 0.01,
        "token_usage": {"prompt_tokens": 3, "completion_tokens": 1},
        "tool_calls": [{"name": "search", "arguments_hash": "hash"}],
    }
    legacy_record = {
        "trace_id": "jsonl-child",
        "parent_trace_id": "jsonl-root",
        "provider": "mock",
        "model": "mock",
        "timestamp_utc": "2026-10-01T00:00:01Z",
        "status": "ok",
        "latency_ms": 8,
        "cost_usd": 0.02,
        "token_usage": {"prompt_tokens": 5, "completion_tokens": 2},
    }
    report = build_cost_report(
        [summary_from_record(new_record), summary_from_record(legacy_record)]
    )
    task = report["tasks"][0]
    live_task = build_task_records(
        [summary_from_record(new_record), summary_from_record(legacy_record)]
    )[0]
    assert task == live_task
    assert task["rootRunId"] == "jsonl-task"
    assert task["outcome"] == "partial_error"
    assert task["totalCostUsd"] == pytest.approx(0.03)
    assert task["tokens"] == {"prompt": 8, "completion": 3, "total": 11}
    assert task["retryCount"] == 2
    assert task["toolCallsByName"] == {"search": 1}


async def test_retry_policy_count_is_persisted_on_audit_record() -> None:
    class FlakyProvider(MockProvider):
        attempts = 0

        async def complete(self, request: GavioRequest):
            self.attempts += 1
            if self.attempts == 1:
                raise RuntimeError("transient")
            return await super().complete(request)

    class Sink:
        def __init__(self) -> None:
            self.records = []

        async def write(self, record):
            self.records.append(record)

    sink = Sink()
    gateway = (
        Gateway.builder()
        .adapter(FlakyProvider())
        .model("mock")
        .use(AuditInterceptor(sink))
        .use(
            RetryInterceptor(
                max_attempts=2, base_delay_ms=0, jitter=False, retry_on=(RuntimeError,)
            )
        )
        .build()
    )
    await gateway.complete(
        [{"role": "user", "content": "retry me"}], metadata={"runId": "retry-task"}
    )
    assert sink.records[0].retry_count == 1
