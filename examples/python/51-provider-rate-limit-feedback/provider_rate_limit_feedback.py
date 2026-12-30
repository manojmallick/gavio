"""Offline example of honoring a provider 429 retry hint."""

from __future__ import annotations

import asyncio
import json
import time

from gavio import Gateway
from gavio.exceptions import RateLimitError
from gavio.interceptors.reliability import RetryInterceptor
from gavio.providers.base import ProviderAdapter
from gavio.request import GavioRequest

RETRY_AFTER_MS = 25


class ScriptedAdapter(ProviderAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.provider_calls = 0

    @property
    def provider_name(self) -> str:
        return "mock"

    async def complete(self, request: GavioRequest):
        self.provider_calls += 1
        if self.provider_calls == 1:
            raise RateLimitError(
                "scripted provider 429",
                status_code=429,
                provider_request_id="rate-limit-demo",
                retry_after_ms=RETRY_AFTER_MS,
            )
        return self.build_stream_response(
            request, "completed after provider feedback", time.monotonic()
        )

    async def stream(self, request: GavioRequest):
        response = await self.complete(request)
        yield response.content

    async def health_check(self) -> bool:
        return True


async def main() -> None:
    waits: list[int] = []

    async def record_wait(seconds: float) -> None:
        waits.append(round(seconds * 1_000))
        await asyncio.sleep(seconds)

    adapter = ScriptedAdapter()
    gateway = (
        Gateway.builder()
        .model("mock")
        .adapter(adapter)
        .use(
            RetryInterceptor(
                max_attempts=2,
                jitter=False,
                max_provider_delay_ms=1_000,
                sleep=record_wait,
            )
        )
        .build()
    )
    response = await gateway.complete(
        messages=[{"role": "user", "content": "Return a short success message."}]
    )
    if adapter.provider_calls != 2 or waits[0] != RETRY_AFTER_MS:
        raise RuntimeError("provider retry feedback was not honored")

    print(
        json.dumps(
            {
                "providerCalls": adapter.provider_calls,
                "retryAfterMs": RETRY_AFTER_MS,
                "actualWaitMs": waits[0],
                "content": response.content,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
