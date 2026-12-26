"""Tiny async JSON-over-HTTP helper built on stdlib (keeps core dependency-free)."""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from typing import Any

from ..exceptions import (
    ProviderUnavailableError,
    RateLimitError,
    ServerError,
)


async def post_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float = 30.0,
) -> dict[str, Any]:
    """POST ``payload`` as JSON and return the parsed response.

    Runs the blocking request in a worker thread so callers stay async.
    Maps HTTP status families onto Gavio's transient error types so the
    retry/fallback policies can react.
    """

    def _do() -> dict[str, Any]:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        for key, value in headers.items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                if not isinstance(result, dict):
                    raise ProviderUnavailableError("provider response must be a JSON object")
                request_id = _response_request_id(resp.headers)
                if request_id:
                    result["__gavioProviderRequestId"] = request_id
                result["__gavioProviderStatusCode"] = resp.status
                return result
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace")
            request_id = _response_request_id(error.headers)
            if error.code == 429:
                raise RateLimitError(
                    f"429 from provider: {body[:200]}",
                    status_code=error.code,
                    provider_request_id=request_id,
                ) from error
            if error.code >= 500:
                raise ServerError(
                    f"{error.code} from provider: {body[:200]}",
                    status_code=error.code,
                    provider_request_id=request_id,
                ) from error
            raise ProviderUnavailableError(
                f"{error.code} from provider: {body[:200]}",
                status_code=error.code,
                provider_request_id=request_id,
            ) from error
        except urllib.error.URLError as error:
            raise ProviderUnavailableError(f"network error: {error.reason}") from error

    return await asyncio.to_thread(_do)


def _response_request_id(headers: Any) -> str | None:
    if headers is None:
        return None
    for name in (
        "x-request-id",
        "request-id",
        "anthropic-request-id",
        "x-goog-request-id",
        "x-ms-request-id",
    ):
        value = headers.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()[:512]
    return None
