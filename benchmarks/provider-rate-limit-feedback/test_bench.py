from __future__ import annotations

import asyncio

from bench import run_scenario


def test_provider_feedback_reduces_scripted_rate_limit_responses() -> None:
    fixed = asyncio.run(run_scenario(include_hint=False))
    adaptive = asyncio.run(run_scenario(include_hint=True))

    assert fixed["successfulResponses"] == adaptive["successfulResponses"] == 100
    assert fixed["rateLimitResponses"] == 297
    assert adaptive["rateLimitResponses"] == 1
    assert adaptive["simulatedElapsedMs"] < fixed["simulatedElapsedMs"]
