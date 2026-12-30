from __future__ import annotations

import json

import pytest


def test_llm_events_capture_usage_and_model_without_prompt_or_response() -> None:
    (
        ChatMessage,
        ChatResponse,
        LLMChatEndEvent,
        LLMChatStartEvent,
        MessageRole,
        _,
        Handler,
    ) = _llama_types()
    delivered: list[dict] = []
    handler = Handler(on_event=delivered.append)
    raw_prompt = "private prompt text must never be copied"
    raw_answer = "private model answer must never be copied"
    messages = [ChatMessage(role=MessageRole.USER, content=raw_prompt)]

    handler.handle(
        LLMChatStartEvent(
            span_id="llm-span",
            messages=messages,
            additional_kwargs={},
            model_dict={"model_name": "mock-llm"},
        )
    )
    handler.handle(
        LLMChatEndEvent(
            span_id="llm-span",
            messages=messages,
            response=ChatResponse(
                message=ChatMessage(role=MessageRole.ASSISTANT, content=raw_answer),
                raw={
                    "usage": {"prompt_tokens": 9, "completion_tokens": 4},
                    "private_response": raw_answer,
                },
            ),
        )
    )

    assert len(handler.records) == 1
    record = handler.records[0]
    assert record["eventType"] == "llm.chat.end"
    assert record["spanId"] == "llm-span"
    assert record["model"] == "mock-llm"
    assert record["promptTokens"] == 9
    assert record["completionTokens"] == 4
    assert record["totalTokens"] == 13
    assert isinstance(record["latencyMs"], int)
    assert delivered == handler.records

    serialized = json.dumps(handler.records)
    assert raw_prompt not in serialized
    assert raw_answer not in serialized


def test_agent_tool_call_records_tool_name_without_arguments() -> None:
    _, _, _, _, _, AgentToolCallEvent, Handler = _llama_types()
    ToolMetadata = _tool_metadata_type()
    handler = Handler()
    raw_arguments = "secret tool arguments must not be copied"
    handler.handle(
        AgentToolCallEvent(
            span_id="tool-span",
            arguments=raw_arguments,
            tool=ToolMetadata(name="search_docs", description="Search internal docs"),
        )
    )

    record = handler.records[0]
    assert record["eventType"] == "agent.tool_call"
    assert record["spanId"] == "tool-span"
    assert record["toolName"] == "search_docs"
    assert raw_arguments not in json.dumps(record)


def test_query_lifecycle_records_only_event_facts() -> None:
    pytest.importorskip("llama_index.core")
    from llama_index.core.base.response.schema import Response
    from llama_index.core.instrumentation.events.query import QueryEndEvent, QueryStartEvent

    from gavio.frameworks.llamaindex import GavioLlamaIndexEventHandler

    handler = GavioLlamaIndexEventHandler()
    raw_query = "private query text must never be copied"
    raw_response = "private query response must never be copied"
    handler.handle(QueryStartEvent(span_id="query-span", query=raw_query))
    handler.handle(
        QueryEndEvent(
            span_id="query-span",
            query=raw_query,
            response=Response(response=raw_response, source_nodes=[]),
        )
    )

    record = handler.records[0]
    assert record["eventType"] == "query.end"
    assert record["spanId"] == "query-span"
    assert isinstance(record["latencyMs"], int)
    serialized = json.dumps(record)
    assert raw_query not in serialized
    assert raw_response not in serialized


def test_record_buffer_is_bounded_and_callback_errors_are_isolated() -> None:
    _, _, _, _, _, AgentToolCallEvent, Handler = _llama_types()
    ToolMetadata = _tool_metadata_type()

    def broken_callback(_event: dict) -> None:
        raise RuntimeError("collector is unavailable")

    handler = Handler(on_event=broken_callback, max_records=1)
    for index in range(2):
        handler.handle(
            AgentToolCallEvent(
                span_id=f"tool-span-{index}",
                arguments="{}",
                tool=ToolMetadata(name=f"tool-{index}", description="test tool"),
            )
        )

    assert len(handler.records) == 1
    assert handler.records[0]["toolName"] == "tool-1"
    assert handler.callback_errors == 2


def test_unmatched_lifecycle_starts_are_bounded() -> None:
    pytest.importorskip("llama_index.core")
    from llama_index.core.base.response.schema import Response
    from llama_index.core.instrumentation.events.query import QueryEndEvent, QueryStartEvent

    from gavio.frameworks.llamaindex import GavioLlamaIndexEventHandler

    handler = GavioLlamaIndexEventHandler(max_records=1)
    handler.handle(QueryStartEvent(span_id="old-span", query="old private query"))
    handler.handle(QueryStartEvent(span_id="current-span", query="current private query"))
    handler.handle(
        QueryEndEvent(
            span_id="old-span",
            query="old private query",
            response=Response(response="private response", source_nodes=[]),
        )
    )

    record = handler.records[0]
    assert record["spanId"] == "old-span"
    assert record["latencyMs"] is None
    assert "old private query" not in json.dumps(record)
    assert "private response" not in json.dumps(record)


def _llama_types():
    pytest.importorskip("llama_index.core")
    from llama_index.core.base.llms.types import ChatMessage, ChatResponse, MessageRole
    from llama_index.core.instrumentation.events.agent import AgentToolCallEvent
    from llama_index.core.instrumentation.events.llm import LLMChatEndEvent, LLMChatStartEvent

    from gavio.frameworks.llamaindex import GavioLlamaIndexEventHandler

    return (
        ChatMessage,
        ChatResponse,
        LLMChatEndEvent,
        LLMChatStartEvent,
        MessageRole,
        AgentToolCallEvent,
        GavioLlamaIndexEventHandler,
    )


def _tool_metadata_type():
    pytest.importorskip("llama_index.core")
    from llama_index.core.tools.types import ToolMetadata

    return ToolMetadata
