"""LangChain chat-model bridge that routes calls through a Gavio Gateway.

Install the optional framework dependencies with ``pip install 'gavio[langchain]'``.
The adapter passes message content only to the Gateway call. Gavio's registered
interceptors, provider routing, residency checks, and runtime exporters remain
the enforcement and evidence path.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

try:
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage, BaseMessage
    from langchain_core.outputs import ChatGeneration, ChatResult
    from langchain_core.utils.function_calling import convert_to_openai_tool
except ImportError as exc:  # pragma: no cover - exercised in dependency-free import test
    raise ImportError(
        "LangChain integration requires the optional 'langchain-core' dependency. "
        "Install it with: pip install 'gavio[langchain]'"
    ) from exc

from pydantic import ConfigDict, Field

from ..cancellation import CancellationToken
from ..gateway import Gateway
from ..response import GavioResponse
from ..types import Message

__all__ = ["GavioChatModel"]


class GavioChatModel(BaseChatModel):
    """Use a Gavio Gateway as a LangChain chat model.

    ``gateway`` must be configured with the provider adapter and the desired
    Gavio interceptors. LangChain and LangGraph model calls then pass through
    that Gateway. Gavio's current streaming contract buffers the complete
    answer before it returns text, so this adapter does not promise token-time
    streaming.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    gateway: Gateway = Field(exclude=True, repr=False)
    model_name: str | None = None
    agent_id: str | None = None
    parent_trace_id: str | None = None
    session_id: str | None = None
    residency: str | list[str] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    model_kwargs: dict[str, Any] = Field(default_factory=dict)

    @property
    def _llm_type(self) -> str:
        return "gavio"

    @property
    def _identifying_params(self) -> dict[str, Any]:
        return {
            "model_name": self.model_name or self.gateway.model,
            "provider": self.gateway.provider_name,
            "agent_id": self.agent_id,
        }

    def bind_tools(
        self,
        tools: Sequence[Any],
        *,
        tool_choice: str | dict[str, Any] | bool | None = None,
        **kwargs: Any,
    ) -> Any:
        """Bind LangChain tools using Gavio's normalized tool schema."""

        normalized = [_to_gavio_tool(tool) for tool in tools]
        return self.bind(
            tools=normalized,
            tool_choice=_normalize_tool_choice(tool_choice),
            **kwargs,
        )

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        response = self.gateway.complete_sync(
            messages=_to_gavio_messages(messages),
            model=self.model_name,
            agent_id=self.agent_id,
            parent_trace_id=self.parent_trace_id,
            session_id=self.session_id,
            residency=self.residency,
            metadata=self._metadata_for_run(run_manager),
            tools=kwargs.pop("tools", None),
            tool_choice=kwargs.pop("tool_choice", None),
            **self._provider_options(stop, kwargs),
        )
        return _to_chat_result(response)

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        cancellation_token = CancellationToken()
        try:
            response = await self.gateway.complete(
                messages=_to_gavio_messages(messages),
                model=self.model_name,
                agent_id=self.agent_id,
                parent_trace_id=self.parent_trace_id,
                session_id=self.session_id,
                residency=self.residency,
                cancellation_token=cancellation_token,
                metadata=self._metadata_for_run(run_manager),
                tools=kwargs.pop("tools", None),
                tool_choice=kwargs.pop("tool_choice", None),
                **self._provider_options(stop, kwargs),
            )
        except asyncio.CancelledError:
            cancellation_token.cancel()
            raise
        return _to_chat_result(response)

    def _metadata_for_run(self, run_manager: Any) -> dict[str, Any]:
        metadata = dict(self.metadata)
        run_metadata = getattr(run_manager, "metadata", None)
        if isinstance(run_metadata, dict):
            metadata.update(run_metadata)
        return metadata

    def _provider_options(
        self, stop: list[str] | None, call_options: dict[str, Any]
    ) -> dict[str, Any]:
        options = dict(self.model_kwargs)
        options.update(call_options)
        if stop:
            options["stop"] = list(stop)
        return options


def _to_gavio_messages(messages: Sequence[BaseMessage]) -> list[Message]:
    output: list[Message] = []
    for message in messages:
        if not isinstance(message.content, str):
            raise TypeError(
                "GavioChatModel currently supports text message content only; "
                "multimodal LangChain content blocks are not supported"
            )
        role = {"human": "user", "ai": "assistant"}.get(message.type, message.type)
        if role == "chat":
            role = str(getattr(message, "role", "user"))
        item: Message = {"role": role, "content": message.content}
        name = getattr(message, "name", None)
        if name:
            item["name"] = str(name)
        tool_call_id = getattr(message, "tool_call_id", None)
        if tool_call_id:
            item["tool_call_id"] = str(tool_call_id)
        if message.type == "ai":
            calls = getattr(message, "tool_calls", None) or []
            if calls:
                item["tool_calls"] = [
                    {
                        "id": str(call.get("id") or f"call_{index}"),
                        "name": str(call["name"]),
                        "arguments": dict(call.get("args") or {}),
                    }
                    for index, call in enumerate(calls)
                ]
        output.append(item)
    return output


def _to_gavio_tool(tool: Any) -> dict[str, Any]:
    definition = convert_to_openai_tool(tool)
    function = definition.get("function", definition)
    if not isinstance(function, dict) or not function.get("name"):
        raise ValueError("LangChain tool must have a function name")
    parameters = function.get("parameters") or {"type": "object", "properties": {}}
    if not isinstance(parameters, dict):
        raise TypeError("LangChain tool parameters must be a JSON schema object")
    normalized: dict[str, Any] = {"name": str(function["name"]), "inputSchema": parameters}
    description = function.get("description")
    if description:
        normalized["description"] = str(description)
    return normalized


def _normalize_tool_choice(choice: str | dict[str, Any] | bool | None) -> Any:
    if choice is True:
        return "required"
    if choice is False:
        return "none"
    if choice in (None, "auto", "none", "required"):
        return choice
    if choice == "any":
        return "required"
    if isinstance(choice, str):
        return {"name": choice}
    if isinstance(choice, dict):
        function = choice.get("function")
        if isinstance(function, dict) and function.get("name"):
            return {"name": str(function["name"])}
        if choice.get("name"):
            return {"name": str(choice["name"])}
    raise ValueError(f"unsupported LangChain tool choice {choice!r}")


def _to_chat_result(response: GavioResponse) -> ChatResult:
    tool_calls = [
        {"id": call.id, "name": call.name, "args": dict(call.arguments)}
        for call in response.tool_calls
    ]
    usage = {
        "input_tokens": response.usage.prompt_tokens,
        "output_tokens": response.usage.completion_tokens,
        "total_tokens": response.usage.total_tokens,
    }
    gavio_metadata = {
        "trace_id": response.trace_id,
        "provider": response.provider,
        "model": response.model_version or response.model,
        "cost_usd": response.cost_usd,
        "latency_ms": response.latency_ms,
        "cache_hit": response.cache_hit,
        "interceptors_fired": list(response.interceptors_fired),
    }
    finish_reason = (
        response.finish_reason.value if response.finish_reason is not None else None
    )
    message = AIMessage(
        content=response.content,
        tool_calls=tool_calls,
        usage_metadata=usage,
        response_metadata={"gavio": gavio_metadata, "finish_reason": finish_reason},
    )
    generation = ChatGeneration(
        message=message,
        generation_info={"finish_reason": finish_reason, "gavio": gavio_metadata},
    )
    return ChatResult(
        generations=[generation],
        llm_output={
            "token_usage": usage,
            "model_name": gavio_metadata["model"],
            "gavio": gavio_metadata,
        },
    )
