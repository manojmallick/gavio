"""Offline process-local strict reservation example with a synthetic rate card."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from gavio import Gateway
from gavio.interceptors.governance import (
    InMemoryStrictBudgetStore,
    StrictBudgetAdmission,
    StrictBudgetLimit,
    StrictBudgetPolicy,
)
from gavio.pricing import PricingProvider, RateCard, UsageBreakdown
from gavio.providers.mock import MockProvider


def main() -> None:
    limits = (StrictBudgetLimit("tenant:demo", "1.00"),)
    store = InMemoryStrictBudgetStore()
    barrier = Barrier(8)

    def try_reserve(index: int):
        reservation_id = f"race-{index}"
        barrier.wait()
        return reservation_id, store.reserve(reservation_id, limits, "0.30")

    with ThreadPoolExecutor(max_workers=8) as workers:
        accepted = [
            reservation_id
            for reservation_id, result in workers.map(try_reserve, range(8))
            if result.accepted
        ]
    assert len(accepted) == 3
    assert store.totals("tenant:demo").reserved_usd == "0.900000000000"
    for reservation_id in accepted:
        store.settle(reservation_id, "0.20")
    assert store.totals("tenant:demo").settled_usd == "0.600000000000"
    assert store.reserve("race-after-settlement", limits, "0.30").accepted

    pricing = PricingProvider(
        rate_cards=[
            RateCard(
                card_id="DEV-STRICT-01",
                model="bounded-chat",
                input_per_unit="1",
                output_per_unit="1",
                unit_tokens=1_000_000,
                source="synthetic-test-fixture",
                verification="synthetic",
            )
        ]
    )

    def resolve_admission(request, _context):
        fixed_prompt = request.messages == [
            {"role": "user", "content": "bounded offline request"}
        ]
        if (
            request.model != "bounded-chat"
            or not fixed_prompt
            or request.images
            or request.max_tokens > 1024
            or request.tools
        ):
            raise ValueError("request falls outside the demonstrated bounded operation")
        return StrictBudgetAdmission(
            (StrictBudgetLimit("tenant:demo-gateway", "0.50"),), "0.01"
        )

    def resolve_actual_usd(request, response):
        # A fixed synthetic provider-usage fixture keeps results identical
        # across tokenizers in the three SDKs.
        assessment = pricing.assess(
            response.model,
            UsageBreakdown(input_tokens=10, output_tokens=5),
            provider=response.provider,
            requested_model=request.model,
        )
        return assessment.amount_usd if assessment.status in ("priced", "free") else None

    gateway_store = InMemoryStrictBudgetStore()
    strict = StrictBudgetPolicy(
        "strict-dev-01",
        resolve_admission=resolve_admission,
        resolve_actual_usd=resolve_actual_usd,
        store=gateway_store,
    )
    gateway = (
        Gateway.builder()
        .adapter(MockProvider(pricing=pricing))
        .model("bounded-chat")
        .use(strict)
        .build()
    )
    response = await_complete(gateway)
    totals = gateway_store.totals("tenant:demo-gateway")
    assert totals.reserved_usd == "0.000000000000"
    print(f"Concurrent admission: {len(accepted)} of 8 attempts at USD 0.30")
    print(f"After settlement: USD {store.totals('tenant:demo').settled_usd} settled")
    print(f"Gateway mock response: {response.content}")
    print(f"Modeled settlement: USD {totals.settled_usd} from DEV-STRICT-01")
    print("Guarantee scope: one in-memory store instance, synthetic card, no provider bill")


def await_complete(gateway: Gateway):
    return gateway.complete_sync(
        [{"role": "user", "content": "bounded offline request"}],
        max_tokens=1024,
    )


if __name__ == "__main__":
    main()
