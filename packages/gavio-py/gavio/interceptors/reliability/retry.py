"""RetryInterceptor (F-REL-01) — exponential backoff with jitter."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Awaitable, Callable
from typing import Any

from ...context import InterceptorContext
from ...exceptions import (
    ProviderCancelledError,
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
        max_provider_delay_ms: int = 60_000,
        scope_key: Callable[[GavioRequest], str] | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if not 0 <= max_provider_delay_ms <= 86_400_000:
            raise ValueError("max_provider_delay_ms must be between 0 and 86400000")
        self.max_attempts = max_attempts
        self.base_delay_ms = base_delay_ms
        self.max_delay_ms = max_delay_ms
        self.max_provider_delay_ms = max_provider_delay_ms
        self.jitter = jitter
        self.retry_on = retry_on or _DEFAULT_RETRY_ON
        self.scope_key = scope_key or (lambda request: f"{request.provider}:{request.model}")
        self._sleep = sleep or asyncio.sleep
        self._clock = clock or time.monotonic
        self._cooldowns: dict[str, dict[str, float]] = {}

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
        scope = self.scope_key(request)
        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            cooldown_ms = self._reserve_cooldown_ms(scope)
            if cooldown_ms > 0:
                await self._wait(cooldown_ms, request)
            try:
                return await call_next(request)
            except Exception as error:
                provider_delay_ms = (
                    error.retry_after_ms if isinstance(error, RateLimitError) else None
                )
                if provider_delay_ms is not None:
                    self._extend_cooldown(scope, provider_delay_ms)
                if not isinstance(error, self.retry_on):
                    raise
                last_error = error
                if attempt >= self.max_attempts:
                    ctx.record_retry_cause(_retry_details(error, attempt, retrying=False))
                    break
                if (
                    provider_delay_ms is not None
                    and provider_delay_ms > self.max_provider_delay_ms
                ):
                    ctx.record_retry_cause(_retry_details(error, attempt, retrying=False))
                    raise
                delay_ms = (
                    provider_delay_ms
                    if provider_delay_ms is not None
                    else round(self._delay_seconds(attempt) * 1000)
                )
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
                if provider_delay_ms is None:
                    await self._wait(delay_ms, request)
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

    def _reserve_cooldown_ms(self, scope: str) -> int:
        state = self._cooldowns.get(scope)
        if state is None:
            return 0
        now = self._clock()
        if now >= state["expires_at"]:
            self._cooldowns.pop(scope, None)
            return 0
        permit_at = max(now, state["cooldown_until"], state["next_permit_at"])
        state["next_permit_at"] = permit_at + state["spacing_seconds"]
        return max(0, round((permit_at - now) * 1_000))

    def _extend_cooldown(self, scope: str, provider_delay_ms: int) -> None:
        bounded_delay_ms = min(provider_delay_ms, self.max_provider_delay_ms)
        now = self._clock()
        current = self._cooldowns.get(scope, {})
        cooldown_until = max(current.get("cooldown_until", 0), now + bounded_delay_ms / 1_000)
        spacing_seconds = max(current.get("spacing_seconds", 0), bounded_delay_ms / 1_000)
        ttl_seconds = max(60.0, min(300.0, bounded_delay_ms / 100))
        self._cooldowns[scope] = {
            "cooldown_until": cooldown_until,
            "next_permit_at": current.get("next_permit_at", now),
            "spacing_seconds": spacing_seconds,
            "expires_at": max(current.get("expires_at", 0), cooldown_until + ttl_seconds),
        }

    async def _wait(self, delay_ms: int, request: GavioRequest) -> None:
        if delay_ms <= 0:
            return
        token = request.cancellation_token
        if token is None:
            await self._sleep(delay_ms / 1_000)
            return
        if token.cancelled:
            raise ProviderCancelledError(False)

        sleep_task = asyncio.create_task(self._sleep(delay_ms / 1_000))
        cancel_task = asyncio.create_task(token.wait())
        try:
            done, pending = await asyncio.wait(
                {sleep_task, cancel_task}, return_when=asyncio.FIRST_COMPLETED
            )
            if cancel_task in done:
                raise ProviderCancelledError(False)
            await sleep_task
        finally:
            for task in (sleep_task, cancel_task):
                if not task.done():
                    task.cancel()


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
    retry_after_ms = getattr(error, "retry_after_ms", None)
    if isinstance(retry_after_ms, int) and not isinstance(retry_after_ms, bool):
        details["providerRetryAfterMs"] = retry_after_ms
    if delay_ms is not None:
        details["delayMs"] = delay_ms
    return details
