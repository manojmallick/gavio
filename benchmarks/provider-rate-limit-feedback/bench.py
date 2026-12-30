"""Deterministic load scenario for provider-directed retry pacing (F-GOV-09)."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "packages" / "gavio-py"))

from gavio.context import InterceptorContext  # noqa: E402
from gavio.exceptions import RateLimitError  # noqa: E402
from gavio.interceptors.reliability.retry import RetryInterceptor  # noqa: E402
from gavio.request import GavioRequest  # noqa: E402
from gavio.response import GavioResponse  # noqa: E402
from gavio.types import Provider  # noqa: E402

REQUESTS = 100
WINDOW_MS = 100
logging.getLogger("gavio.retry").setLevel(logging.ERROR)


@dataclass
class VirtualClock:
    now_ms: float = 0

    async def sleep(self, seconds: float) -> None:
        self.now_ms += seconds * 1_000


class WindowProvider:
    """One accepted request per reset window, returning a hint when available."""

    def __init__(self, clock: VirtualClock, *, include_hint: bool) -> None:
        self.clock = clock
        self.include_hint = include_hint
        self.next_ready_ms = 0.0
        self.attempts = 0
        self.rate_limits = 0
        self.successes = 0

    async def complete(self, request: GavioRequest) -> GavioResponse:
        self.attempts += 1
        if self.clock.now_ms < self.next_ready_ms:
            self.rate_limits += 1
            hint = round(self.next_ready_ms - self.clock.now_ms) if self.include_hint else None
            raise RateLimitError("scripted 429", status_code=429, retry_after_ms=hint)
        self.successes += 1
        self.next_ready_ms = self.clock.now_ms + WINDOW_MS
        return GavioResponse(
            trace_id=request.trace_id,
            content="ok",
            model=request.model,
            provider="mock",
        )


async def run_scenario(*, include_hint: bool) -> dict[str, Any]:
    clock = VirtualClock()
    provider = WindowProvider(clock, include_hint=include_hint)
    retry = RetryInterceptor(
        max_attempts=4,
        base_delay_ms=20,
        max_delay_ms=1_000,
        max_provider_delay_ms=1_000,
        jitter=False,
        sleep=clock.sleep,
        clock=lambda: clock.now_ms / 1_000,
    )
    total_retries = 0
    for index in range(REQUESTS):
        request = GavioRequest(
            messages=[{"role": "user", "content": f"request {index}"}],
            model="scripted-window",
            provider=Provider.MOCK,
        )
        context = InterceptorContext(trace_id=request.trace_id)
        await retry.around(request, context, provider.complete)
        total_retries += context.retry_count
    return {
        "requests": REQUESTS,
        "providerAttempts": provider.attempts,
        "rateLimitResponses": provider.rate_limits,
        "successfulResponses": provider.successes,
        "retryAttempts": total_retries,
        "simulatedElapsedMs": round(clock.now_ms),
    }


async def main() -> None:
    fixed = await run_scenario(include_hint=False)
    adaptive = await run_scenario(include_hint=True)
    reduction = 100 * (fixed["rateLimitResponses"] - adaptive["rateLimitResponses"]) / fixed[
        "rateLimitResponses"
    ]
    elapsed_reduction = 100 * (fixed["simulatedElapsedMs"] - adaptive["simulatedElapsedMs"]) / fixed[
        "simulatedElapsedMs"
    ]
    print(
        json.dumps(
            {
                "scenario": "100 sequential calls, one accepted call per 100 ms window",
                "fixedBackoff": fixed,
                "providerFeedback": adaptive,
                "rateLimitResponseReductionPct": round(reduction, 2),
                "simulatedElapsedReductionPct": round(elapsed_reduction, 2),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
