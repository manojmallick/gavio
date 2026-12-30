"""Metadata-only LlamaIndex instrumentation handler for Gavio."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from copy import deepcopy
from typing import Any

try:
    from llama_index.core.instrumentation.event_handlers import BaseEventHandler
    from llama_index.core.instrumentation.events.agent import AgentToolCallEvent
    from llama_index.core.instrumentation.events.llm import (
        LLMChatEndEvent,
        LLMChatStartEvent,
        LLMCompletionEndEvent,
        LLMCompletionStartEvent,
    )
    from pydantic import PrivateAttr
except ImportError as exc:  # pragma: no cover - covered by dependency-free import test
    raise ImportError(
        "LlamaIndex instrumentation requires the optional 'llama-index-core' dependency. "
        "Install it with: pip install 'gavio[llamaindex]'"
    ) from exc

__all__ = ["GavioLlamaIndexEventHandler"]

SafeEventCallback = Callable[[dict[str, Any]], None]


class GavioLlamaIndexEventHandler(BaseEventHandler):
    """Collect safe LLM call facts from LlamaIndex's instrumentation API.

    The handler stores event IDs, span IDs, model names, duration, and token
    usage when the event supplies it. Prompt and response values are never
    copied into records. Callback failures are counted and do not propagate
    into LlamaIndex model calls.
    """

    _records: list[dict[str, Any]] = PrivateAttr(default_factory=list)
    _started: dict[tuple[str, str], tuple[float, str | None]] = PrivateAttr(default_factory=dict)
    _on_event: SafeEventCallback | None = PrivateAttr(default=None)
    _lock: threading.Lock = PrivateAttr(default_factory=threading.Lock)
    _callback_errors: int = PrivateAttr(default=0)
    _max_records: int = PrivateAttr(default=500)

    def __init__(
        self,
        on_event: SafeEventCallback | None = None,
        max_records: int = 500,
    ) -> None:
        if max_records < 1:
            raise ValueError("max_records must be at least one")
        super().__init__()
        self._on_event = on_event
        self._max_records = max_records

    @classmethod
    def class_name(cls) -> str:
        """Return the LlamaIndex event-handler name."""

        return "GavioLlamaIndexEventHandler"

    @property
    def records(self) -> list[dict[str, Any]]:
        """Return a snapshot of metadata-only completed call records."""

        with self._lock:
            return deepcopy(self._records)

    @property
    def callback_errors(self) -> int:
        """Return how many optional observation callbacks raised."""

        with self._lock:
            return self._callback_errors

    def handle(self, event: Any, **kwargs: Any) -> None:
        """Record safe LLM and framework lifecycle facts without their text."""

        if isinstance(event, (LLMChatStartEvent, LLMCompletionStartEvent)):
            family = "llm.chat" if isinstance(event, LLMChatStartEvent) else "llm.completion"
            self._remember_start(event, family, _model_name(event.model_dict))
        elif isinstance(event, (LLMChatEndEvent, LLMCompletionEndEvent)):
            family = "llm.chat" if isinstance(event, LLMChatEndEvent) else "llm.completion"
            self._remember_llm_end(event, family)
        elif isinstance(event, AgentToolCallEvent):
            self._publish(
                self._base_record(event, "agent.tool_call")
                | {"toolName": getattr(event.tool, "name", None)}
            )
        else:
            event_name = type(event).__name__
            if event_name.endswith("StartEvent"):
                family = event_name.removesuffix("StartEvent").lower()
                self._remember_start(event, family, None)
            elif event_name.endswith("EndEvent"):
                family = event_name.removesuffix("EndEvent").lower()
                self._remember_framework_end(event, family)

    def _remember_start(
        self,
        event: Any,
        family: str,
        model: str | None,
    ) -> None:
        key = (family, event.span_id or event.id_)
        with self._lock:
            # Repeated starts refresh recency. Keep unmatched starts bounded too,
            # since a framework exception may prevent the corresponding end event.
            self._started.pop(key, None)
            self._started[key] = (time.monotonic(), model)
            while len(self._started) > self._max_records:
                self._started.pop(next(iter(self._started)))

    def _remember_llm_end(
        self,
        event: LLMChatEndEvent | LLMCompletionEndEvent,
        family: str,
    ) -> None:
        key = (family, event.span_id or event.id_)
        with self._lock:
            started = self._started.pop(key, None)
        response = event.response
        prompt_tokens, completion_tokens = _usage_counts(response)
        record = self._base_record(
            event,
            "llm.chat.end" if isinstance(event, LLMChatEndEvent) else "llm.completion.end",
        ) | {
            "model": started[1] if started else None,
            "latencyMs": round((time.monotonic() - started[0]) * 1000) if started else None,
            "promptTokens": prompt_tokens,
            "completionTokens": completion_tokens,
            "totalTokens": (
                prompt_tokens + completion_tokens
                if prompt_tokens is not None and completion_tokens is not None
                else None
            ),
        }
        self._publish(record)

    def _remember_framework_end(self, event: Any, family: str) -> None:
        key = (family, event.span_id or event.id_)
        with self._lock:
            started = self._started.pop(key, None)
        record = self._base_record(event, f"{family}.end")
        record["latencyMs"] = round((time.monotonic() - started[0]) * 1000) if started else None
        self._publish(record)

    @staticmethod
    def _base_record(event: Any, event_type: str) -> dict[str, Any]:
        timestamp = getattr(event, "timestamp", None)
        return {
            "schemaVersion": "gavio.llamaindex.event.v1",
            "eventId": event.id_,
            "spanId": event.span_id,
            "eventType": event_type,
            "timestamp": timestamp.isoformat() if timestamp is not None else None,
        }

    def _publish(self, record: dict[str, Any]) -> None:
        with self._lock:
            self._records.append(deepcopy(record))
            if len(self._records) > self._max_records:
                del self._records[: len(self._records) - self._max_records]
        if self._on_event is None:
            return
        try:
            self._on_event(deepcopy(record))
        except Exception:  # noqa: BLE001 - optional observation must not break model calls
            with self._lock:
                self._callback_errors += 1


def _model_name(model_dict: dict[str, Any]) -> str | None:
    value = model_dict.get("model_name") or model_dict.get("model")
    return value if isinstance(value, str) and value else None


def _usage_counts(response: Any) -> tuple[int | None, int | None]:
    if response is None:
        return None, None
    raw = getattr(response, "raw", None)
    additional = getattr(response, "additional_kwargs", None)
    usage = _read(raw, "usage") or _read(additional, "usage") or raw
    prompt = _first_int(
        usage,
        "prompt_tokens",
        "input_tokens",
        "promptTokenCount",
        "inputTokenCount",
    )
    completion = _first_int(
        usage,
        "completion_tokens",
        "output_tokens",
        "candidatesTokenCount",
        "outputTokenCount",
    )
    return prompt, completion


def _read(value: Any, key: str) -> Any:
    if isinstance(value, dict):
        return value.get(key)
    return getattr(value, key, None)


def _first_int(value: Any, *keys: str) -> int | None:
    for key in keys:
        item = _read(value, key)
        if isinstance(item, int) and not isinstance(item, bool) and item >= 0:
            return item
    return None
