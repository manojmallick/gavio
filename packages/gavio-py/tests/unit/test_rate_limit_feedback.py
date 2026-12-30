"""Provider rate-limit header normalization and error propagation."""

from __future__ import annotations

import asyncio
import io
import urllib.error
import urllib.request
from datetime import datetime, timezone
from email.message import Message
from email.utils import format_datetime

import pytest

from gavio.cancellation import CancellationToken
from gavio.context import InterceptorContext
from gavio.exceptions import ProviderCancelledError, RateLimitError
from gavio.interceptors.reliability.retry import RetryInterceptor
from gavio.providers._http import post_json
from gavio.providers._rate_limit import provider_retry_after_ms
from gavio.request import GavioRequest
from gavio.response import GavioResponse
from gavio.types import Provider


def test_retry_after_seconds_and_http_date_are_normalized() -> None:
    now_ms = datetime(2026, 12, 30, 17, 0, 0, tzinfo=timezone.utc).timestamp() * 1_000
    assert provider_retry_after_ms({"retry-after": "2"}, now_ms=now_ms) == 2_000
    date = format_datetime(datetime(2026, 12, 30, 17, 0, 10, tzinfo=timezone.utc), usegmt=True)
    assert provider_retry_after_ms({"Retry-After": date}, now_ms=now_ms) == 10_000


def test_provider_reset_formats_use_longest_valid_hint() -> None:
    now_ms = datetime(2026, 12, 30, 17, 0, 0, tzinfo=timezone.utc).timestamp() * 1_000
    assert provider_retry_after_ms(
        {"retry-after-ms": "1250", "x-ratelimit-reset-requests": "1s"}, now_ms=now_ms
    ) == 1_250
    assert provider_retry_after_ms(
        {"x-ratelimit-reset-requests": "1s", "x-ratelimit-reset-tokens": "6m0s"},
        now_ms=now_ms,
    ) == 360_000
    assert provider_retry_after_ms(
        {"anthropic-ratelimit-requests-reset": "2026-12-30T17:00:03Z"}, now_ms=now_ms
    ) == 3_000


def test_malformed_provider_timing_headers_are_ignored() -> None:
    assert provider_retry_after_ms({"retry-after": "tomorrow-ish"}) is None
    assert provider_retry_after_ms({"retry-after-ms": "-1"}) is None


def test_retry_interceptor_preserves_legacy_positional_arguments() -> None:
    retry = RetryInterceptor(4, 10, 100, False, (RateLimitError,))
    assert retry.max_attempts == 4
    assert retry.base_delay_ms == 10
    assert retry.max_delay_ms == 100
    assert retry.jitter is False
    assert retry.retry_on == (RateLimitError,)
    assert retry.max_provider_delay_ms == 60_000


@pytest.mark.asyncio
async def test_http_429_propagates_normalized_retry_after(monkeypatch: pytest.MonkeyPatch) -> None:
    headers = Message()
    headers.add_header("Retry-After", "1.25")
    error = urllib.error.HTTPError(
        "https://provider.invalid", 429, "limited", headers, io.BytesIO(b"limited")
    )

    def raise_rate_limit(*_args: object, **_kwargs: object) -> object:
        raise error

    monkeypatch.setattr(urllib.request, "urlopen", raise_rate_limit)
    with pytest.raises(RateLimitError) as caught:
        await post_json("https://provider.invalid", {}, {})
    assert caught.value.retry_after_ms == 1_250


def _request() -> GavioRequest:
    return GavioRequest(
        messages=[{"role": "user", "content": "hi"}],
        model="mock",
        provider=Provider.MOCK,
    )


def _response() -> GavioResponse:
    return GavioResponse(trace_id="t", content="ok", model="mock", provider="mock")


@pytest.mark.asyncio
async def test_retry_uses_provider_delay_and_records_feedback() -> None:
    current_time = [0.0]
    delays: list[int] = []

    async def sleep(seconds: float) -> None:
        delays.append(round(seconds * 1_000))
        current_time[0] += seconds

    retry = RetryInterceptor(
        max_attempts=2,
        jitter=False,
        max_provider_delay_ms=1_000,
        sleep=sleep,
        clock=lambda: current_time[0],
    )
    request = _request()
    ctx = InterceptorContext(trace_id="t")
    attempts = 0

    async def provider(_request: GavioRequest) -> GavioResponse:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RateLimitError("limited", status_code=429, retry_after_ms=250)
        return _response()

    assert (await retry.around(request, ctx, provider)).content == "ok"
    assert attempts == 2
    assert delays == [250]
    assert ctx.retry_causes[0] == {
        "attempt": 1,
        "errorType": "RateLimitError",
        "retrying": True,
        "statusCode": 429,
        "providerRetryAfterMs": 250,
        "delayMs": 250,
    }


@pytest.mark.asyncio
async def test_retry_shares_cooldown_with_later_calls_in_same_scope() -> None:
    current_time = [0.0]
    pending: list[tuple[int, asyncio.Future[None]]] = []

    async def sleep(seconds: float) -> None:
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        pending.append((round(seconds * 1_000), future))
        await future

    retry = RetryInterceptor(
        max_attempts=2,
        jitter=False,
        max_provider_delay_ms=1_000,
        sleep=sleep,
        clock=lambda: current_time[0],
    )
    first_request = _request()
    first_attempts = 0

    async def first_provider(_request: GavioRequest) -> GavioResponse:
        nonlocal first_attempts
        first_attempts += 1
        if first_attempts == 1:
            raise RateLimitError("limited", retry_after_ms=100)
        return _response()

    first = asyncio.create_task(
        retry.around(first_request, InterceptorContext(trace_id="first"), first_provider)
    )
    for _ in range(100):
        if len(pending) == 1:
            break
        await asyncio.sleep(0)
    assert len(pending) == 1

    second_request = _request()
    second_attempts = 0

    async def second_provider(_request: GavioRequest) -> GavioResponse:
        nonlocal second_attempts
        second_attempts += 1
        return _response()

    second = asyncio.create_task(
        retry.around(second_request, InterceptorContext(trace_id="second"), second_provider)
    )
    for _ in range(100):
        if len(pending) == 2:
            break
        await asyncio.sleep(0)
    assert len(pending) == 2
    assert second_attempts == 0
    assert [delay_ms for delay_ms, _ in pending] == [100, 200]

    current_time[0] = 0.1
    pending[0][1].set_result(None)
    await first
    assert first_attempts == 2
    assert second_attempts == 0
    current_time[0] = 0.2
    pending[1][1].set_result(None)
    await second
    assert second_attempts == 1


@pytest.mark.asyncio
async def test_retry_keeps_provider_and_model_scopes_isolated() -> None:
    current_time = [0.0]
    delays: list[int] = []

    async def sleep(seconds: float) -> None:
        delays.append(round(seconds * 1_000))
        current_time[0] += seconds

    retry = RetryInterceptor(
        max_attempts=2,
        jitter=False,
        sleep=sleep,
        clock=lambda: current_time[0],
    )
    request = _request()
    attempts = 0

    async def limited_provider(_request: GavioRequest) -> GavioResponse:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RateLimitError("limited", retry_after_ms=100)
        return _response()

    await retry.around(request, InterceptorContext(trace_id="t"), limited_provider)
    other_scope = GavioRequest(
        messages=[{"role": "user", "content": "hi"}],
        model="other-model",
        provider=Provider.MOCK,
    )
    await retry.around(
        other_scope,
        InterceptorContext(trace_id="other"),
        lambda _request: asyncio.sleep(0, result=_response()),
    )
    assert delays == [100]


@pytest.mark.asyncio
async def test_retry_does_not_retry_above_provider_delay_cap() -> None:
    retry = RetryInterceptor(max_attempts=3, max_provider_delay_ms=100, jitter=False)
    request = _request()
    ctx = InterceptorContext(trace_id="t")
    attempts = 0

    async def too_long(_request: GavioRequest) -> GavioResponse:
        nonlocal attempts
        attempts += 1
        raise RateLimitError("wait longer", retry_after_ms=101)

    with pytest.raises(RateLimitError):
        await retry.around(request, ctx, too_long)
    assert attempts == 1
    assert ctx.retry_causes[0]["retrying"] is False
    assert ctx.retry_causes[0]["providerRetryAfterMs"] == 101


@pytest.mark.asyncio
async def test_retry_cancellation_interrupts_provider_feedback_wait() -> None:
    token = CancellationToken()
    request = GavioRequest(
        messages=[{"role": "user", "content": "hi"}],
        model="mock",
        provider=Provider.MOCK,
        cancellation_token=token,
    )
    waiting = asyncio.Event()

    async def sleep(_seconds: float) -> None:
        waiting.set()
        await asyncio.Future()

    retry = RetryInterceptor(max_attempts=2, jitter=False, sleep=sleep)

    async def limited_provider(_request: GavioRequest) -> GavioResponse:
        raise RateLimitError("limited", retry_after_ms=10_000)

    running = asyncio.create_task(
        retry.around(request, InterceptorContext(trace_id="t"), limited_provider)
    )
    await waiting.wait()
    token.cancel()
    with pytest.raises(ProviderCancelledError):
        await running
