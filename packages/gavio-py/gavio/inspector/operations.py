"""Bounded, content-free records for application-side agent operations."""

from __future__ import annotations

from collections import OrderedDict
from threading import RLock
from time import perf_counter_ns
from typing import Any, Literal

from .._ids import uuid7

OperationKind = Literal["tool", "memory", "approval"]
OperationStatus = Literal["running", "ok", "error", "blocked", "skipped"]


class AgentOperationBuffer:
    """Store recent app-side operations, bounded by runs and records per run."""

    def __init__(self, max_runs: int = 1000, max_per_run: int = 100) -> None:
        if max_runs < 1 or max_per_run < 1:
            raise ValueError("operation buffer limits must be positive")
        self._max_runs = max_runs
        self._max_per_run = max_per_run
        self._records: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
        self._lock = RLock()

    def begin(self, record: dict[str, Any]) -> None:
        root_run_id = record["rootRunId"]
        with self._lock:
            records = self._records.pop(root_run_id, [])
            self._records[root_run_id] = (records + [dict(record)])[-self._max_per_run :]
            while len(self._records) > self._max_runs:
                self._records.popitem(last=False)

    def finish(self, record: dict[str, Any]) -> None:
        root_run_id = record["rootRunId"]
        with self._lock:
            records = self._records.get(root_run_id, [])
            for index, current in enumerate(records):
                if current["operationId"] == record["operationId"]:
                    records[index] = dict(record)
                    return
            self.begin(record)

    def get(self, root_run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(record) for record in self._records.get(root_run_id, [])]

    def root_run_ids(self) -> list[str]:
        with self._lock:
            return list(reversed(self._records.keys()))


class InspectorOperationSpan:
    """One app-side operation span; only typed diagnostic metadata is stored."""

    def __init__(self, start: dict[str, Any], buffer: AgentOperationBuffer) -> None:
        root_run_id = start.get("root_run_id")
        kind = start.get("kind")
        name = start.get("name")
        if not isinstance(root_run_id, str) or not root_run_id.strip():
            raise ValueError("root_run_id must not be empty")
        if kind not in {"tool", "memory", "approval"}:
            raise ValueError("kind must be tool, memory, or approval")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("operation name must not be empty")
        self._buffer = buffer
        self._started_ns = perf_counter_ns()
        self._finished = False
        self._record: dict[str, Any] = {
            "schemaVersion": "1.0",
            "operationId": str(uuid7()),
            "rootRunId": root_run_id,
            "kind": kind,
            "name": name,
            "status": "running",
            "startedAtUtc": _utc_now(),
        }
        for source, target in (
            ("trace_id", "traceId"),
            ("agent_id", "agentId"),
            ("session_id", "sessionId"),
            ("tool_call_id", "toolCallId"),
            ("store", "store"),
        ):
            value = start.get(source)
            if value is not None:
                if not isinstance(value, str) or not value.strip():
                    raise TypeError(f"{source} must be a non-empty string")
                self._record[target] = value
        self._buffer.begin(self._record)

    def finish(
        self,
        status: Literal["ok", "error", "blocked", "skipped"],
        *,
        error_type: str | None = None,
        result_count: int | None = None,
        query_tokens: int | None = None,
        cache_hit: bool | None = None,
        cost_usd: float | None = None,
    ) -> dict[str, Any]:
        if self._finished:
            raise RuntimeError("Inspector operation has already finished")
        if status not in {"ok", "error", "blocked", "skipped"}:
            raise ValueError("status must be ok, error, blocked, or skipped")
        numeric_fields = (("result_count", result_count), ("query_tokens", query_tokens))
        for field_name, numeric_value in numeric_fields:
            invalid = (
                not isinstance(numeric_value, int)
                or isinstance(numeric_value, bool)
                or numeric_value < 0
            )
            if numeric_value is not None and invalid:
                raise ValueError(f"{field_name} must be a non-negative integer")
        if cache_hit is not None and not isinstance(cache_hit, bool):
            raise TypeError("cache_hit must be a boolean")
        if error_type is not None and (not isinstance(error_type, str) or not error_type):
            raise ValueError("error_type must be a non-empty string")
        invalid_cost = (
            cost_usd is not None
            and (
                isinstance(cost_usd, bool)
                or cost_usd < 0
                or cost_usd != cost_usd
                or cost_usd == float("inf")
            )
        )
        if invalid_cost:
            raise ValueError("cost_usd must be a finite non-negative number")
        record = {
            **self._record,
            "status": status,
            "finishedAtUtc": _utc_now(),
            "durationUs": max(0, (perf_counter_ns() - self._started_ns) // 1000),
        }
        for record_key, metadata_value in (
            ("errorType", error_type),
            ("resultCount", result_count),
            ("queryTokens", query_tokens),
            ("cacheHit", cache_hit),
            ("costUsd", cost_usd),
        ):
            if metadata_value is not None:
                record[record_key] = metadata_value
        self._finished = True
        self._buffer.finish(record)
        return dict(record)


def _utc_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
