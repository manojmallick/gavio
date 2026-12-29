from __future__ import annotations

import asyncio

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from gavio import Gateway, GavioRequest, GavioResponse, TokenUsage, ToolCall
from gavio.frameworks.langchain import GavioChatModel
from gavio.interceptors.audit import AuditInterceptor
from gavio.providers.base import ProviderAdapter


class RecordingAdapter(ProviderAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.requests: list[GavioRequest] = []
        self.response_tool_calls = [ToolCall("call-1", "lookup", {"query": "gavio"})]

    @property
    def provider_name(self) -> str:
        return "mock"

    async def complete(self, request: GavioRequest) -> GavioResponse:
        self.requests.append(request)
        return GavioResponse(
            trace_id=f"trace-{len(self.requests)}",
            content="governed response",
            model=request.model,
            provider=self.provider_name,
            usage=TokenUsage(3, 5),
            tool_calls=self.response_tool_calls if request.tools else [],
        )

    async def health_check(self) -> bool:
        return True


def build_model(adapter: RecordingAdapter) -> GavioChatModel:
    gateway = (
        Gateway.builder()
        .model("gavio-test-model")
        .adapter(adapter)
        .use(AuditInterceptor())
        .build()
    )
    return GavioChatModel(
        gateway=gateway,
        model_name="gavio-test-model",
        agent_id="support-agent",
        metadata={"tenant": "acme", "feature": "support"},
    )


def test_langchain_messages_use_gateway_and_return_gavio_evidence() -> None:
    adapter = RecordingAdapter()
    model = build_model(adapter)

    result = model.invoke([HumanMessage(content="hello")])

    assert isinstance(result, AIMessage)
    assert result.content == "governed response"
    assert result.usage_metadata == {"input_tokens": 3, "output_tokens": 5, "total_tokens": 8}
    assert result.response_metadata["gavio"]["provider"] == "mock"
    assert result.response_metadata["gavio"]["trace_id"].startswith("trace-")
    assert len(adapter.requests) == 1
    assert adapter.requests[0].messages == [{"role": "user", "content": "hello"}]
    assert adapter.requests[0].metadata["tenant"] == "acme"


def test_bind_tools_maps_messages_and_tool_choice_into_gavio() -> None:
    adapter = RecordingAdapter()
    model = build_model(adapter)
    tool = {
        "name": "lookup",
        "description": "Look up a Gavio fact",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    }

    result = model.bind_tools([tool], tool_choice="any").invoke(
        [HumanMessage(content="find it")]
    )

    assert isinstance(result, AIMessage)
    assert result.tool_calls == [
        {
            "name": "lookup",
            "args": {"query": "gavio"},
            "id": "call-1",
            "type": "tool_call",
        }
    ]
    request = adapter.requests[0]
    assert request.tools == [
        {
            "name": "lookup",
            "description": "Look up a Gavio fact",
            "inputSchema": tool["parameters"],
        }
    ]
    assert request.tool_choice == "required"


def test_provider_failures_propagate_from_the_gavio_gateway() -> None:
    class FailingAdapter(RecordingAdapter):
        async def complete(self, request: GavioRequest) -> GavioResponse:
            raise RuntimeError("mock provider failed")

    model = build_model(FailingAdapter())

    with pytest.raises(RuntimeError, match="mock provider failed"):
        model.invoke("fail this request")


@pytest.mark.asyncio
async def test_async_calls_preserve_tool_results_in_the_conversation() -> None:
    adapter = RecordingAdapter()
    model = build_model(adapter)

    result = await model.ainvoke(
        [
            HumanMessage(content="find it"),
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "lookup", "args": {"query": "gavio"}, "id": "call-1"}
                ],
            ),
            ToolMessage(content="found", tool_call_id="call-1", name="lookup"),
        ]
    )

    assert isinstance(result, AIMessage)
    assert adapter.requests[0].messages == [
        {"role": "user", "content": "find it"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call-1", "name": "lookup", "arguments": {"query": "gavio"}}
            ],
        },
        {"role": "tool", "content": "found", "name": "lookup", "tool_call_id": "call-1"},
    ]


@pytest.mark.asyncio
async def test_async_cancellation_sets_the_gavio_cancellation_token() -> None:
    class BlockingAdapter(RecordingAdapter):
        async def complete(self, request: GavioRequest) -> GavioResponse:
            self.requests.append(request)
            await asyncio.sleep(10)
            return GavioResponse("trace-late", "late", request.model, self.provider_name)

    adapter = BlockingAdapter()
    model = build_model(adapter)
    task = asyncio.create_task(model.ainvoke("cancel this"))
    while not adapter.requests:
        await asyncio.sleep(0)
    token = adapter.requests[0].cancellation_token

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert token is not None and token.cancelled
