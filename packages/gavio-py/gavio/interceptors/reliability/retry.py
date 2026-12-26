"""RetryInterceptor (F-REL-01) — exponential backoff with jitter."""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

from ...context import InterceptorContext
from ...exceptions import (
    ProviderUnavailableError,
    RateLimitError,
    ServerError,
)
from ...exceptions import (
    TimeoutError as GavioTimeoutError,
)
from ...interceptors.chain import Executor
from ...request import GavioRequest
from ...response import GavioResponse
from .policy import ExecutorPolicy

logger = logging.getLogger("gavio.retry")

_DEFAULT_RETRY_ON: tuple[type[Exception], ...] = (
    RateLimitError,
    GavioTimeoutError,
    ServerError,
    ProviderUnavailableError,
)


class RetryInterceptor(ExecutorPolicy):
    """Retry the provider call on transient errors with capped exponential backoff."""

    def __init__(
        self,
        max_attempts: int = 3,
        base_delay_ms: int = 500,
        max_delay_ms: int = 10_000,
        jitter: bool = True,
        retry_on: tuple[type[Exception], ...] | None = None,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        self.max_attempts = max_attempts
        self.base_delay_ms = base_delay_ms
        self.max_delay_ms = max_delay_ms
        self.jitter = jitter
        self.retry_on = retry_on or _DEFAULT_RETRY_ON

    @property
    def name(self) -> str:
        return "retry"

    async def around(
        self,
        request: GavioRequest,
        ctx: InterceptorContext,
        call_next: Executor,
    ) -> GavioResponse:
        ctx.mark_fired(self.name)
        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                return await call_next(request)
            except self.retry_on as error:
                last_error = error
                if attempt >= self.max_attempts:
                    ctx.record_retry_cause(_retry_details(error, attempt, retrying=False))
                    break
                delay = self._delay_seconds(attempt)
                delay_ms = round(delay * 1000)
                ctx.retry_count += 1
                ctx.record_retry_cause(
                    _retry_details(error, attempt, retrying=True, delay_ms=delay_ms)
                )
                logger.warning(
                    "retry: attempt %d/%d failed (%s); backing off %.0fms",
                    attempt,
                    self.max_attempts,
                    type(error).__name__,
                    delay_ms,
                )
                await asyncio.sleep(delay)
        assert last_error is not None
        raise last_error

    def _delay_seconds(self, attempt: int) -> float:
        # Exponential: base * 2^(attempt-1), capped, with optional full jitter.
        raw_ms = self.base_delay_ms * (2 ** (attempt - 1))
        capped_ms = min(raw_ms, self.max_delay_ms)
        if self.jitter:
            # full jitter in [0, capped] using os.urandom (no global RNG state)
            frac = int.from_bytes(os.urandom(2), "big") / 0xFFFF
            capped_ms *= frac
        return capped_ms / 1000.0


def _retry_details(
    error: Exception,
    attempt: int,
    *,
    retrying: bool,
    delay_ms: int | None = None,
) -> dict[str, Any]:
    details: dict[str, Any] = {
        "attempt": attempt,
        "errorType": type(error).__name__,
        "retrying": retrying,
    }
    status_code = getattr(error, "status_code", None)
    request_id = getattr(error, "provider_request_id", None)
    if isinstance(status_code, int) and 100 <= status_code <= 599:
        details["statusCode"] = status_code
    if isinstance(request_id, str) and request_id:
        details["providerRequestId"] = request_id.strip()[:512]
    if delay_ms is not None:
        details["delayMs"] = delay_ms
    return details
