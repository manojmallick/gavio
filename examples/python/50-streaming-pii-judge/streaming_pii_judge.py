"""Offline F-REL-10 example with a scripted provider stream."""

from __future__ import annotations

import asyncio
import json
import time

from gavio import Gateway
from gavio.exceptions import PiiBlockedError
from gavio.interceptors.pii import PiiStreamJudge
from gavio.providers.base import ProviderAdapter
from gavio.request import GavioRequest

CHUNKS = [
    "Safe text before any sensitive data. This sentence is intentionally longer than the 64-character lookbehind buffer so the example can emit safe text before the breach. ",
    "The account is GB82 WEST 1234 5698",
    " 7654 32 and this chunk must never be consumed.",
    "A provider tail after the breach must never arrive.",
]


class ScriptedAdapter(ProviderAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.consumed_chunks = 0

    @property
    def provider_name(self) -> str:
        return "mock"

    async def complete(self, request: GavioRequest):
        return self.build_stream_response(request, "", time.monotonic())

    async def stream(self, request: GavioRequest):
        for chunk in CHUNKS:
            self.consumed_chunks += 1
            yield chunk

    async def health_check(self) -> bool:
        return True


async def main() -> None:
    adapter = ScriptedAdapter()
    gateway = Gateway.builder().adapter(adapter).use(PiiStreamJudge()).build()
    safe_prefix = ""
    blocked = False
    error_message: str | None = None

    try:
        async for chunk in gateway.stream(
            messages=[{"role": "user", "content": "Check the generated account details."}]
        ):
            safe_prefix += chunk
    except PiiBlockedError as error:
        blocked = True
        error_message = str(error)

    print(
        json.dumps(
            {
                "blocked": blocked,
                "safePrefix": safe_prefix,
                "safePrefixContainsIban": "GB82" in safe_prefix,
                "providerChunksConsumed": adapter.consumed_chunks,
                "providerChunksAvailable": len(CHUNKS),
                "errorMessage": error_message,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
