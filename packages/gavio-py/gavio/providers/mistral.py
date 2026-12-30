"""Mistral La Plateforme native Chat Completions adapter."""

from __future__ import annotations

import asyncio
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import AsyncIterator, Iterator
from typing import Any, Literal

from ..exceptions import (
    ConfigurationError,
    ProviderCancelledError,
    ProviderError,
    ProviderUnavailableError,
    RateLimitError,
    ServerError,
)
from ..pricing import PricingProvider
from ..request import GavioRequest
from ..residency import EndpointRegion
from ..response import GavioResponse
from ..types import Provider
from ._http import _response_request_id, cancellation_kwargs, post_json
from ._rate_limit import provider_retry_after_ms
from .base import ProviderAdapter
from .openai import from_provider_response as _from_chat_completion
from .openai import to_provider_payload as _to_chat_completion

MistralRegion = Literal["global", "eu", "us"]
_BASE_URLS: dict[str, str] = {
    "global": "https://api.mistral.ai/v1",
    "eu": "https://api.eu.mistral.ai/v1",
    "us": "https://api.us.mistral.ai/v1",
}


def _official_region(base_url: str) -> str | None:
    try:
        parsed = urllib.parse.urlsplit(base_url)
        if (
            parsed.scheme != "https"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port is not None
            or parsed.query
            or parsed.fragment
            or parsed.path.rstrip("/") != "/v1"
        ):
            return None
    except ValueError:
        return None
    return {
        "api.mistral.ai": "global",
        "api.eu.mistral.ai": "eu",
        "api.us.mistral.ai": "us",
    }.get((parsed.hostname or "").lower())


def to_provider_payload(request: GavioRequest) -> dict[str, Any]:
    """Build the native Mistral Chat Completions request body."""
    return _to_chat_completion(request)


def from_provider_response(payload: dict[str, Any]):
    """Parse native Mistral Chat Completions into normalized completion parts."""
    return _from_chat_completion(payload)


def _iter_sse_events(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
) -> Iterator[dict[str, Any]]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "text/event-stream")
    for key, value in headers.items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            data_lines: list[str] = []
            for raw_line in response:
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line:
                    if data_lines:
                        data = "\n".join(data_lines)
                        data_lines = []
                        if data == "[DONE]":
                            return
                        try:
                            event = json.loads(data)
                        except json.JSONDecodeError as error:
                            raise ProviderUnavailableError(
                                "Mistral sent malformed streaming JSON"
                            ) from error
                        if isinstance(event, dict):
                            if event.get("error"):
                                detail = (
                                    event["error"].get("message", "provider error")
                                    if isinstance(event["error"], dict)
                                    else "provider error"
                                )
                                raise ProviderError(f"Mistral stream error: {detail}")
                            yield event
                    continue
                if line.startswith("data:"):
                    data_lines.append(line[5:].lstrip(" "))
            if data_lines:
                data = "\n".join(data_lines)
                if data != "[DONE]":
                    try:
                        event = json.loads(data)
                    except json.JSONDecodeError as error:
                        raise ProviderUnavailableError(
                            "Mistral sent malformed streaming JSON"
                        ) from error
                    if isinstance(event, dict):
                        if event.get("error"):
                            raise ProviderError("Mistral stream returned a provider error")
                        yield event
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:200]
        request_id = _response_request_id(error.headers)
        if error.code == 429:
            raise RateLimitError(
                f"429 from Mistral: {detail}",
                status_code=error.code,
                provider_request_id=request_id,
                retry_after_ms=provider_retry_after_ms(error.headers),
            ) from error
        if error.code >= 500:
            raise ServerError(
                f"{error.code} from Mistral: {detail}",
                status_code=error.code,
                provider_request_id=request_id,
            ) from error
        raise ProviderUnavailableError(
            f"{error.code} from Mistral: {detail}",
            status_code=error.code,
            provider_request_id=request_id,
        ) from error
    except urllib.error.URLError as error:
        raise ProviderUnavailableError(f"Mistral stream network error: {error.reason}") from error
    except TimeoutError as error:
        raise ProviderUnavailableError("Mistral request timed out") from error


def _next_event(iterator: Iterator[dict[str, Any]]) -> tuple[bool, dict[str, Any] | None]:
    try:
        return True, next(iterator)
    except StopIteration:
        return False, None


class MistralAdapter(ProviderAdapter):
    """Adapter for Mistral's native `/v1/chat/completions` endpoint."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        region: MistralRegion | None = None,
        timeout_seconds: float = 30.0,
        pricing: PricingProvider | None = None,
    ) -> None:
        super().__init__(pricing)
        selected = region or "global"
        if selected not in _BASE_URLS:
            raise ConfigurationError(f"unsupported Mistral region {selected!r}")
        if base_url is not None and not base_url.strip():
            raise ConfigurationError("Mistral base_url must not be empty")
        self.base_url = (base_url.strip() if base_url is not None else _BASE_URLS[selected]).rstrip(
            "/"
        )
        detected = selected if base_url is None else _official_region(self.base_url)
        if (
            base_url is not None
            and detected is not None
            and region is not None
            and detected != region
        ):
            raise ConfigurationError("Mistral region does not match the official base_url host")
        self._region = detected
        self._endpoint_regions = (
            (EndpointRegion(f"mistral:{detected}", detected),) if detected in {"eu", "us"} else ()
        )
        self._api_key = api_key if api_key is not None else os.environ.get("MISTRAL_API_KEY")
        self.timeout_seconds = timeout_seconds

    @property
    def provider_name(self) -> str:
        return Provider.MISTRAL.value

    @property
    def endpoint_regions(self) -> tuple[EndpointRegion, ...]:
        return self._endpoint_regions

    def _headers(self) -> dict[str, str]:
        if not self._api_key:
            raise ConfigurationError("MISTRAL_API_KEY not set (pass api_key= or set the env var)")
        return {"Authorization": f"Bearer {self._api_key}"}

    async def complete(self, request: GavioRequest) -> GavioResponse:
        started = time.monotonic()
        data = await post_json(
            f"{self.base_url}/chat/completions",
            to_provider_payload(request),
            self._headers(),
            timeout=self.timeout_seconds,
            **cancellation_kwargs(request.cancellation_token),
        )
        return self._build_completion_response(request, from_provider_response(data), started)

    async def stream(self, request: GavioRequest) -> AsyncIterator[str]:
        if request.tools:
            raise ConfigurationError(
                "stream() does not support tools yet "
                "(streaming tool-call deltas are not implemented); use complete()"
            )
        payload = {**to_provider_payload(request), "stream": True}
        iterator = _iter_sse_events(
            f"{self.base_url}/chat/completions", payload, self._headers(), self.timeout_seconds
        )
        token = request.cancellation_token
        dispatched = False
        while True:
            if token is not None and token.cancelled:
                raise ProviderCancelledError(dispatched)
            task = asyncio.create_task(asyncio.to_thread(_next_event, iterator))
            if token is None:
                has_event, event = await task
            else:
                cancellation = asyncio.create_task(token.wait())
                done, _ = await asyncio.wait(
                    {task, cancellation}, return_when=asyncio.FIRST_COMPLETED
                )
                if cancellation in done:
                    task.cancel()
                    raise ProviderCancelledError(True)
                cancellation.cancel()
                has_event, event = await task
            dispatched = True
            if not has_event:
                return
            assert event is not None
            choices = event.get("choices")
            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                delta = choices[0].get("delta")
                if isinstance(delta, dict) and isinstance(delta.get("content"), str):
                    content = delta["content"]
                    if content:
                        yield content

    async def health_check(self) -> bool:
        try:
            self._headers()
            return True
        except ConfigurationError:
            return False


__all__ = ["MistralAdapter", "MistralRegion", "from_provider_response", "to_provider_payload"]
