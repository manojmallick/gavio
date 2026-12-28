"""Dependency-free AWS Bedrock Converse adapter using bearer API keys."""

from __future__ import annotations

import os
import time
from typing import Any
from urllib.parse import quote

from ..exceptions import ConfigurationError, ProviderUnavailableError
from ..pricing import PricingProvider
from ..request import GavioRequest
from ..residency import EndpointRegion
from ..response import GavioResponse
from ..tool_calling import (
    ProviderCompletion,
    active_tool_choice,
    message_is_error,
    message_text,
    message_tool_call_id,
    message_tool_calls,
    parse_arguments,
    tool_specs,
)
from ..types import FinishReason, TokenUsage, ToolCall
from ._http import cancellation_kwargs, post_json
from .base import ProviderAdapter

_REGION_PREFIXES = {
    "eu": "eu",
    "us": "us",
    "ap": "apac",
    "ca": "ca",
    "sa": "sa",
    "me": "me",
    "af": "af",
}


class BedrockAdapter(ProviderAdapter):
    """AWS Bedrock Converse with explicit Region and bearer-token configuration.

    This adapter accepts Bedrock API keys via ``AWS_BEARER_TOKEN_BEDROCK``. AWS
    IAM credential-chain and SigV4 authentication are outside this adapter.
    """

    def __init__(
        self,
        bearer_token: str | None = None,
        region: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float = 30.0,
        pricing: PricingProvider | None = None,
    ) -> None:
        super().__init__(pricing)
        self._bearer_token = bearer_token or os.environ.get("AWS_BEARER_TOKEN_BEDROCK")
        self.region = region or os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
        self._base_url = base_url.rstrip("/") if base_url else None
        self.timeout_seconds = timeout_seconds

    @property
    def provider_name(self) -> str:
        return "bedrock"

    @property
    def endpoint_regions(self) -> tuple[EndpointRegion, ...]:
        # A profile can route across Regions, so resolve residency per request.
        return ()

    def endpoint_regions_for(self, request: GavioRequest) -> tuple[EndpointRegion, ...]:
        # A custom proxy/endpoint override does not prove where the request is
        # processed, even when an AWS Region option is present.
        if self._base_url is not None:
            return ()
        profile = _profile_id(request.model)
        if profile is not None:
            prefix = profile.split(".", 1)[0].lower()
            if prefix == "global":
                return ()
            if prefix in {"us", "eu", "apac", "ca", "sa", "me", "af"}:
                return (EndpointRegion(f"bedrock-profile:{prefix}", prefix),)
            return ()
        model_region = _model_arn_region(request.model)
        if model_region and self.region and model_region != self.region.strip():
            return ()
        model_region = model_region or (self.region.strip() if self.region else None)
        if not model_region:
            return ()
        return (EndpointRegion(model_region, _region_jurisdiction(model_region)),)

    def url(self, model: str) -> str:
        region = self._require_region()
        base = self._base_url or f"https://bedrock-runtime.{region}.amazonaws.com"
        return f"{base}/model/{quote(model, safe='')}/converse"

    def headers(self) -> dict[str, str]:
        if not self._bearer_token:
            raise ConfigurationError(
                "AWS_BEARER_TOKEN_BEDROCK not set (pass bearer_token= or set the env var)"
            )
        self._require_region()
        return {"Authorization": f"Bearer {self._bearer_token}", "Accept": "application/json"}

    def _require_region(self) -> str:
        if not self.region:
            raise ConfigurationError("AWS region not set (pass region= or set AWS_REGION)")
        if not self.region.strip():
            raise ConfigurationError("AWS region must not be empty")
        return self.region.strip()

    async def complete(self, request: GavioRequest) -> GavioResponse:
        if request.images:
            raise ConfigurationError("Bedrock Converse adapter does not support image inputs")
        if not request.model or request.model == "mock":
            raise ConfigurationError("Bedrock requires an explicit model or inference profile ID")
        if ":prompt/" in request.model:
            raise ConfigurationError(
                "Bedrock Prompt Management ARNs are not supported by this adapter"
            )
        model_region = _model_arn_region(request.model)
        is_profile_arn = any(
            marker in request.model
            for marker in (":inference-profile/", ":application-inference-profile/")
        )
        if model_region and not is_profile_arn and model_region != self._require_region():
            raise ConfigurationError(
                "Bedrock model ARN Region does not match the configured AWS Region"
            )
        headers = self.headers()
        payload = to_provider_payload(request)
        started = time.monotonic()
        data = await post_json(
            self.url(request.model),
            payload,
            headers,
            timeout=self.timeout_seconds,
            include_error_body=False,
            **cancellation_kwargs(request.cancellation_token),
        )
        return self._build_completion_response(request, from_provider_response(data), started)

    async def health_check(self) -> bool:
        return bool(self._bearer_token and self.region and self.region.strip())


def to_provider_payload(request: GavioRequest) -> dict[str, Any]:
    """Translate a Gavio request to the AWS Converse JSON shape without I/O."""
    if request.images:
        raise ConfigurationError("Bedrock Converse adapter does not support image inputs")
    if ":prompt/" in request.model:
        raise ConfigurationError("Bedrock Prompt Management ARNs are not supported by this adapter")
    system: list[dict[str, str]] = []
    messages: list[dict[str, Any]] = []
    for message in request.messages:
        role = str(message.get("role", ""))
        content = message_text(message)
        if not isinstance(content, str):
            raise ConfigurationError("Bedrock Converse adapter supports text message content only")
        if role == "system":
            if content:
                system.append({"text": content})
            continue
        if role == "tool":
            call_id = message_tool_call_id(message)
            if not call_id:
                raise ConfigurationError("Bedrock tool result requires a tool_call_id")
            result: dict[str, Any] = {
                "toolUseId": call_id,
                "content": [{"text": content}],
            }
            if message_is_error(message):
                result["status"] = "error"
            messages.append({"role": "user", "content": [{"toolResult": result}]})
            continue
        if role not in {"user", "assistant"}:
            raise ConfigurationError(f"Bedrock Converse does not support message role {role!r}")
        blocks: list[dict[str, Any]] = []
        if content:
            blocks.append({"text": content})
        if role == "assistant":
            for call in message_tool_calls(message):
                blocks.append(
                    {
                        "toolUse": {
                            "toolUseId": call.id,
                            "name": call.name,
                            "input": call.arguments,
                        }
                    }
                )
        if not blocks:
            blocks.append({"text": ""})
        messages.append({"role": role, "content": blocks})

    inference: dict[str, Any] = {
        "maxTokens": request.max_tokens,
        "temperature": request.temperature,
    }
    top_p = request.options.get("top_p", request.options.get("topP"))
    if top_p is not None:
        inference["topP"] = float(top_p)
    stop_sequences = request.options.get("stop_sequences", request.options.get("stopSequences"))
    if stop_sequences is not None:
        inference["stopSequences"] = list(stop_sequences)
    payload: dict[str, Any] = {"messages": messages, "inferenceConfig": inference}
    if system:
        payload["system"] = system

    specs = tool_specs(request.tools)
    choice = active_tool_choice(request.tools, request.tool_choice)
    if specs and (choice is None or choice.mode != "none"):
        tools: list[dict[str, Any]] = []
        for spec in specs:
            tool_spec: dict[str, Any] = {
                "name": spec.name,
                "inputSchema": {"json": spec.input_schema or {"type": "object", "properties": {}}},
            }
            if spec.description:
                tool_spec["description"] = spec.description
            tools.append({"toolSpec": tool_spec})
        tool_config: dict[str, Any] = {"tools": tools}
        if choice is not None:
            if choice.mode == "auto":
                tool_config["toolChoice"] = {"auto": {}}
            elif choice.mode == "required":
                tool_config["toolChoice"] = {"any": {}}
            elif choice.mode == "tool":
                tool_config["toolChoice"] = {"tool": {"name": choice.name}}
        payload["toolConfig"] = tool_config
    return payload


def from_provider_response(data: dict[str, Any]) -> ProviderCompletion:
    """Normalize an AWS Converse response. Missing usage remains explicitly unknown."""
    output = data.get("output")
    message = output.get("message") if isinstance(output, dict) else None
    if not isinstance(message, dict) or not isinstance(message.get("content", []), list):
        raise ProviderUnavailableError(
            "Bedrock Converse response is missing output.message.content"
        )
    content: list[str] = []
    calls: list[ToolCall] = []
    for index, block in enumerate(message.get("content", [])):
        if not isinstance(block, dict):
            continue
        if isinstance(block.get("text"), str):
            content.append(block["text"])
        tool_use = block.get("toolUse")
        if isinstance(tool_use, dict):
            name = tool_use.get("name")
            if not isinstance(name, str) or not name:
                raise ProviderUnavailableError("Bedrock returned a tool call without a name")
            call_id = tool_use.get("toolUseId") or f"call_{index}_{name}"
            calls.append(ToolCall(str(call_id), name, parse_arguments(tool_use.get("input"), name)))
    usage_data = data.get("usage")
    if (
        isinstance(usage_data, dict)
        and isinstance(usage_data.get("inputTokens"), int)
        and isinstance(usage_data.get("outputTokens"), int)
    ):
        usage = TokenUsage(usage_data["inputTokens"], usage_data["outputTokens"])
        usage_basis = "provider-reported"
    else:
        usage = TokenUsage()
        usage_basis = "unknown"
    native_reason = data.get("stopReason")
    finish = {
        "end_turn": FinishReason.STOP,
        "stop_sequence": FinishReason.STOP,
        "tool_use": FinishReason.TOOL_CALLS,
        "max_tokens": FinishReason.LENGTH,
        "guardrail_intervened": FinishReason.CONTENT_FILTER,
        "content_filtered": FinishReason.CONTENT_FILTER,
    }.get(native_reason, FinishReason.OTHER if isinstance(native_reason, str) else None)
    if calls and finish in (None, FinishReason.STOP):
        finish = FinishReason.TOOL_CALLS
    request_id = data.get("__gavioProviderRequestId")
    status_code = data.get("__gavioProviderStatusCode")
    return ProviderCompletion(
        content="".join(content),
        tool_calls=calls,
        finish_reason=finish,
        usage=usage,
        model_version=None,
        provider_request_id=request_id if isinstance(request_id, str) else None,
        provider_status_code=status_code if isinstance(status_code, int) else None,
        usage_basis=usage_basis,
    )


def _profile_id(model: str) -> str | None:
    if ":inference-profile/" in model:
        return model.split(":inference-profile/", 1)[1]
    if ":application-inference-profile/" in model:
        return model.split(":application-inference-profile/", 1)[1]
    if model.startswith(("us.", "eu.", "apac.", "ca.", "sa.", "me.", "af.", "global.")):
        return model
    return None


def _model_arn_region(model: str) -> str | None:
    if not model.startswith("arn:"):
        return None
    parts = model.split(":", 5)
    return parts[3] if len(parts) == 6 and parts[3] else None


def _region_jurisdiction(region: str) -> str:
    prefix = region.split("-", 1)[0].lower()
    return _REGION_PREFIXES.get(prefix, "unknown")


__all__ = ["BedrockAdapter", "from_provider_response", "to_provider_payload"]
