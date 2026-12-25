"""Offline loop-progress demonstration with caller-declared synthetic signals."""

from __future__ import annotations

import asyncio

from gavio import Gateway, GavioRequest, GavioResponse, LoopGuardError
from gavio.interceptors.reliability import LoopGuard, LoopGuardPolicy, LoopGuardStore
from gavio.providers.mock import MockProvider
from gavio.types import ToolCall

MESSAGES = [{"role": "user", "content": "check the synthetic job status"}]
POLL_CALL = ToolCall(id="poll-1", name="check_status", arguments={"job": "synthetic-job"})


class PollingMock(MockProvider):
    def __init__(self) -> None:
        super().__init__(response="status checked")
        self.dispatches = 0

    async def complete(self, request: GavioRequest) -> GavioResponse:
        self.dispatches += 1
        response = await super().complete(request)
        response.tool_calls = [POLL_CALL]
        return response


async def main() -> None:
    provider = PollingMock()
    store = LoopGuardStore()
    gateway = (
        Gateway.builder()
        .adapter(provider)
        .model("mock")
        .use(LoopGuard(LoopGuardPolicy(id="loop-progress-demo", max_steps=12, max_repeated_tool_calls=3), store=store))
        .build()
    )

    for counter in range(5):
        await gateway.complete(
            MESSAGES,
            metadata={
                "runId": "progress-demo",
                "loopGuardProgressCounter": counter,
                "loopGuardPriorAttemptRef": f"progress-attempt-{counter - 1}",
            },
        )
    print(f"Progressing repeated polls admitted: 5 of 5, dispatches {provider.dispatches}")

    for attempt in range(3):
        await gateway.complete(
            MESSAGES,
            metadata={
                "runId": "stalled-demo",
                "loopGuardProgressCounter": 0,
                "loopGuardPriorAttemptRef": f"stalled-attempt-{attempt - 1}",
            },
        )
    try:
        await gateway.complete(
            MESSAGES,
            metadata={
                "runId": "stalled-demo",
                "loopGuardProgressCounter": 0,
                "loopGuardPriorAttemptRef": "stalled-attempt-2",
            },
        )
    except LoopGuardError as stopped:
        decision = stopped.decision
        print(
            "Stalled repeat blocked before attempt 4: "
            f"blocked={decision['blocked']}, reason={decision['reason']}, "
            f"prior={decision['priorAttemptRef']}"
        )
    else:
        raise AssertionError("the stalled repeated action was not stopped")

    await gateway.complete(
        MESSAGES,
        metadata={
            "runId": "stalled-demo",
            "loopGuardProgressCounter": 1,
            "loopGuardPriorAttemptRef": "stalled-attempt-3-after-state-change",
        },
    )
    print(f"Recovery after a declared state change admitted, dispatches {provider.dispatches}")
    print("The progress counter is caller-declared and is not independently verified")
    assert provider.dispatches == 9


if __name__ == "__main__":
    asyncio.run(main())
