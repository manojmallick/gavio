"""Self-hosted OpenAI Chat Completions adapters for vLLM and TGI."""

from __future__ import annotations

import asyncio
import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import AsyncIterator, Iterable, Iterator, Mapping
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
from ..residency import EndpointRegion, normalize_endpoint_regions
from ..response import GavioResponse
from ._http import cancellation_kwargs, post_json
from ._rate_limit import provider_retry_after_ms
from .base import ProviderAdapter
from .openai import from_provider_response as _from_chat_completion
from .openai import to_provider_payload as _to_chat_completion

SelfHostedEngine = Literal["vllm", "tgi"]
_DEFAULT_BASE_URLS: dict[str, str] = {
    "vllm": "http://localhost:8000",
    "tgi": "http://localhost:8080",
}


def to_provider_payload(request: GavioRequest) -> dict[str, Any]:
    """Build the OpenAI Chat Completions request shared by vLLM and TGI."""
    return _to_chat_completion(request)


def from_provider_response(payload: dict[str, Any]):
    """Parse an OpenAI Chat Completions response into normalized parts."""
    return _from_chat_completion(payload)


def _base_url(value: str, engine: str) -> str:
    if not value.strip():
        raise ConfigurationError(f"{engine} base_url must not be empty")
    normalized = value.strip().rstrip("/")
    try:
        parsed = urllib.parse.urlsplit(normalized)
    except ValueError as error:
        raise ConfigurationError(f"invalid {engine} base_url") from error
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ConfigurationError(
            f"{engine} base_url must be an http(s) URL without user info, query, or fragment"
        )
    if parsed.path.rstrip("/").endswith("/v1"):
        normalized = normalized[: -len("/v1")]
    return normalized


def _iter_sse_events(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
    engine: str,
) -> Iterator[dict[str, Any]]:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "text/event-stream")
    for key, value in headers.items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data_lines: list[str] = []
            for raw_line in response:
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line:
                    if data_lines:
                        event = _parse_sse_data("\n".join(data_lines), engine)
                        data_lines = []
                        if event is None:
                            return
                        yield event
                elif line.startswith("data:"):
                    data_lines.append(line[5:].lstrip(" "))
            if data_lines:
                event = _parse_sse_data("\n".join(data_lines), engine)
                if event is not None:
                    yield event
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:200]
        if error.code == 429:
            raise RateLimitError(
                f"429 from {engine}: {detail}",
                status_code=error.code,
                provider_request_id=None,
                retry_after_ms=provider_retry_after_ms(error.headers),
            ) from error
        if error.code >= 500:
            raise ServerError(
                f"{error.code} from {engine}: {detail}", status_code=error.code
            ) from error
        raise ProviderUnavailableError(
            f"{error.code} from {engine}: {detail}", status_code=error.code
        ) from error
    except urllib.error.URLError as error:
        raise ProviderUnavailableError(f"{engine} stream network error: {error.reason}") from error
    except TimeoutError as error:
        raise ProviderUnavailableError(f"{engine} request timed out") from error


def _parse_sse_data(data: str, engine: str) -> dict[str, Any] | None:
    if data == "[DONE]":
        return None
    try:
        event = json.loads(data)
    except json.JSONDecodeError as error:
        raise ProviderUnavailableError(f"{engine} sent malformed streaming JSON") from error
    if not isinstance(event, dict):
        raise ProviderUnavailableError(f"{engine} streaming event must be a JSON object")
    if event.get("error"):
        error = event["error"]
        detail = (
            error.get("message", "provider error") if isinstance(error, dict) else "provider error"
        )
        raise ProviderError(f"{engine} stream error: {detail}")
    return event


def _next_event(iterator: Iterator[dict[str, Any]]) -> tuple[bool, dict[str, Any] | None]:
    try:
        return True, next(iterator)
    except StopIteration:
        return False, None


def _health_check(url: str, headers: dict[str, str], timeout: float) -> bool:
    request = urllib.request.Request(url, method="GET")
    for key, value in headers.items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return 200 <= response.status < 300
    except (OSError, TimeoutError, urllib.error.URLError, ValueError):
        return False


class _SelfHostedAdapter(ProviderAdapter):
    def __init__(
        self,
        engine: SelfHostedEngine,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float = 30.0,
        pricing: PricingProvider | None = None,
        endpoint_regions: Iterable[EndpointRegion | Mapping[str, Any]] | None = None,
    ) -> None:
        super().__init__(pricing)
        if engine not in _DEFAULT_BASE_URLS:
            raise ConfigurationError(f"unsupported self-hosted engine {engine!r}")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ConfigurationError("timeout_seconds must be a positive finite number")
        env_prefix = engine.upper()
        selected_url = (
            base_url or os.environ.get(f"{env_prefix}_BASE_URL") or _DEFAULT_BASE_URLS[engine]
        )
        self.engine = engine
        self.base_url = _base_url(selected_url, engine)
        self.api_key = api_key if api_key is not None else os.environ.get(f"{env_prefix}_API_KEY")
        self.timeout_seconds = timeout_seconds
        self._endpoint_regions = normalize_endpoint_regions(endpoint_regions or ())

    @property
    def provider_name(self) -> str:
        return self.engine

    @property
    def endpoint_regions(self) -> tuple[EndpointRegion, ...]:
        """Return only operator-declared endpoint locations."""
        return self._endpoint_regions

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def _chat_url(self) -> str:
        return f"{self.base_url}/v1/chat/completions"

    def _health_url(self) -> str:
        return f"{self.base_url}/health"

    async def complete(self, request: GavioRequest) -> GavioResponse:
        started = time.monotonic()
        data = await post_json(
            self._chat_url(),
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
            self._chat_url(), payload, self._headers(), self.timeout_seconds, self.engine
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
            if event is None:
                continue
            choices = event.get("choices")
            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                delta = choices[0].get("delta")
                if isinstance(delta, dict) and isinstance(delta.get("content"), str):
                    content = delta["content"]
                    if content:
                        yield content

    async def health_check(self) -> bool:
        return await asyncio.to_thread(
            _health_check, self._health_url(), self._headers(), self.timeout_seconds
        )


class VLLMAdapter(_SelfHostedAdapter):
    """OpenAI-compatible adapter for a local or self-hosted vLLM server."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float = 30.0,
        pricing: PricingProvider | None = None,
        endpoint_regions: Iterable[EndpointRegion | Mapping[str, Any]] | None = None,
    ) -> None:
        super().__init__("vllm", api_key, base_url, timeout_seconds, pricing, endpoint_regions)


class TGIAdapter(_SelfHostedAdapter):
    """OpenAI-compatible adapter for a local or self-hosted TGI server."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float = 30.0,
        pricing: PricingProvider | None = None,
        endpoint_regions: Iterable[EndpointRegion | Mapping[str, Any]] | None = None,
    ) -> None:
        super().__init__("tgi", api_key, base_url, timeout_seconds, pricing, endpoint_regions)
