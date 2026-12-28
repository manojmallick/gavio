"""Offline exact-pricing and task-reconciliation walkthrough."""

import json
from pathlib import Path

from gavio.inspector import build_cost_reconciliation_report
from gavio.pricing import PricingProvider, RateCard, UsageBreakdown


def main() -> None:
    root = Path(__file__).resolve().parents[3]
    fixture = json.loads(
        (root / "test-vectors/cost-governance/task-reconciliation.json").read_text()
    )
    pricing = PricingProvider(
        rate_cards=[
            RateCard(
                card_id="DEV-01",
                model="dev-model",
                input_per_unit="2",
                output_per_unit="8",
                unit_tokens=1_000_000,
                cache_read_per_unit="0.5",
                cache_write_per_unit="4",
                aliases=("dev-cache-model",),
                operations=("chat",),
                source="synthetic-test-fixture",
                verification="synthetic",
            )
        ]
    )
    assessed = pricing.assess(
        "dev-model",
        UsageBreakdown(input_tokens=1000, output_tokens=100),
        provider="mock-a",
        requested_model="dev-model",
    ).to_dict()
    partial = build_cost_reconciliation_report(fixture["partialEvents"], fixture["taskId"])
    final = build_cost_reconciliation_report(
        fixture["partialEvents"] + fixture["lateEvents"], fixture["taskId"]
    )
    replayed = build_cost_reconciliation_report(
        fixture["partialEvents"] + fixture["lateEvents"] + fixture["lateEvents"],
        fixture["taskId"],
    )

    for report, expected in (
        (partial, fixture["expectedPartial"]),
        (final, fixture["expectedFinal"]),
        (replayed, fixture["expectedFinal"]),
    ):
        for key, value in expected.items():
            if report[key] != value:
                raise AssertionError(f"{key}: expected {value!r}, got {report[key]!r}")
    if assessed["amount"] != "0.002800000000":
        raise AssertionError(f"unexpected exact assessment: {assessed['amount']}")

    unresolved = next(attempt for attempt in partial["attempts"] if attempt["attemptId"] == "trace-r6:1")
    if unresolved["status"] != "unknown" or unresolved["amount"] is not None:
        raise AssertionError(f"A5 must remain visibly unresolved before correction: {unresolved}")
    if replayed["knownModeledSubtotalUsd"] != final["knownModeledSubtotalUsd"]:
        raise AssertionError("replaying the late A5 event changed the known subtotal")

    retry_attempts = [attempt for attempt in final["attempts"] if attempt["traceId"] == "trace-r3"]
    print("DEV-01 rates are fictional USD per 1M tokens. Uncached input 2, cache reads 0.5, cache writes 4, output 8.")
    print("These values are invented for this deterministic example.")
    print(
        "Before correction,",
        f"{partial['requestCount']} requests, {partial['providerAttempts']} provider attempts,",
        f"{partial['retries']} retry, {partial['localCacheHits']} local cache hit, and",
        f"{partial['deniedBeforeDispatch']} refusal before dispatch.",
    )
    print(f"Known modeled subtotal is {partial['knownModeledSubtotalUsd']} USD with {partial['coverage'].upper()} coverage.")
    print(f"Unresolved attempt {unresolved['attemptId']} is A5. Reason {unresolved['reason']}.")
    print("R5 was refused because unlisted-model has no rate entry. It caused no provider dispatch or charge. Model price remains unresolved.")
    print(
        f"Retry attempt {retry_attempts[0]['attemptId']} ended with {retry_attempts[0]['providerStatus']} "
        f"at {retry_attempts[0]['amount']} USD. Attempt {retry_attempts[1]['attemptId']} succeeded at "
        f"{retry_attempts[1]['amount']} USD."
    )
    print("Late A5 usage adds 0.000280000000 USD for 100 uncached input tokens and 10 output tokens.")
    print(f"Corrected modeled subtotal is {final['knownModeledSubtotalUsd']} USD with {final['coverage'].upper()} coverage.")
    print(f"Replaying the same late event keeps the total at {replayed['knownModeledSubtotalUsd']} USD.")
    print(
        "Evidence boundaries remain.",
        f"Independent provider bill status is {final['independentBillStatus']}",
        f"and task correctness is {final['taskCorrectness']}.",
    )


if __name__ == "__main__":
    main()
