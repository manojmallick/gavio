"""Tiny async JSON-over-HTTP helper built on stdlib (keeps core dependency-free)."""

from __future__ import annotations

import asyncio
import json
import threading
import urllib.error
import urllib.request
from typing import Any

from ..cancellation import CancellationToken
from ..exceptions import (
    ProviderCancelledError,
    ProviderUnavailableError,
    RateLimitError,
    ServerError,
)
from ._rate_limit import provider_retry_after_ms


async def post_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float = 30.0,
    cancellation_token: CancellationToken | None = None,
    include_error_body: bool = True,
) -> dict[str, Any]:
    """POST ``payload`` as JSON and return the parsed response.

    Runs the blocking request in a worker thread so callers stay async.
    Maps HTTP status families onto Gavio's transient error types so the
    retry/fallback policies can react. Cancelling the await stops waiting for
    the worker, although urllib cannot guarantee an in-flight socket closes
    before the configured timeout.
    """

    dispatch_started = threading.Event()

    def _do() -> dict[str, Any]:
        if cancellation_token is not None and cancellation_token.cancelled:
            raise ProviderCancelledError(False)
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        for key, value in headers.items():
            req.add_header(key, value)
        dispatch_started.set()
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
            detail = body[:200] if include_error_body else "provider rejected the request"
            request_id = _response_request_id(error.headers)
            if error.code == 429:
                raise RateLimitError(
                    f"429 from provider: {detail}",
                    status_code=error.code,
                    provider_request_id=request_id,
                    retry_after_ms=provider_retry_after_ms(error.headers),
                ) from error
            if error.code >= 500:
                raise ServerError(
                    f"{error.code} from provider: {detail}",
                    status_code=error.code,
                    provider_request_id=request_id,
                ) from error
            raise ProviderUnavailableError(
                f"{error.code} from provider: {detail}",
                status_code=error.code,
                provider_request_id=request_id,
            ) from error
        except urllib.error.URLError as error:
            raise ProviderUnavailableError(f"network error: {error.reason}") from error
        except TimeoutError as error:
            raise ProviderUnavailableError("provider request timed out") from error

    if cancellation_token is None:
        return await asyncio.to_thread(_do)
    if cancellation_token.cancelled:
        raise ProviderCancelledError(False)

    request_task = asyncio.create_task(asyncio.to_thread(_do))
    cancellation_task = asyncio.create_task(cancellation_token.wait())
    done, _ = await asyncio.wait(
        {request_task, cancellation_task}, return_when=asyncio.FIRST_COMPLETED
    )
    if request_task in done:
        cancellation_task.cancel()
        return await request_task

    request_task.cancel()
    request_task.add_done_callback(_consume_cancelled_task)
    raise ProviderCancelledError(dispatch_started.is_set())


def _consume_cancelled_task(task: asyncio.Task[Any]) -> None:
    """Retrieve a cancelled worker task's outcome without surfacing it as unhandled."""
    try:
        task.result()
    except BaseException:
        pass


def cancellation_kwargs(
    cancellation_token: CancellationToken | None,
) -> dict[str, CancellationToken]:
    """Keep the optional cancellation parameter out of legacy adapter test doubles."""
    return {"cancellation_token": cancellation_token} if cancellation_token is not None else {}


def _response_request_id(headers: Any) -> str | None:
    if headers is None:
        return None
    for name in (
        "x-request-id",
        "request-id",
        "anthropic-request-id",
        "x-goog-request-id",
        "x-ms-request-id",
        "x-amzn-requestid",
    ):
        value = headers.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()[:512]
    return None
