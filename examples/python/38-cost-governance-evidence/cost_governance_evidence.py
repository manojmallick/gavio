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

    for report, expected in ((partial, fixture["expectedPartial"]), (final, fixture["expectedFinal"])):
        for key, value in expected.items():
            if report[key] != value:
                raise AssertionError(f"{key}: expected {value!r}, got {report[key]!r}")
    if assessed["amount"] != "0.002800000000":
        raise AssertionError(f"unexpected exact assessment: {assessed['amount']}")

    retry_attempts = [attempt for attempt in final["attempts"] if attempt["traceId"] == "trace-r3"]
    print("Exact modeled usage:", assessed["amount"], assessed["currency"], "(synthetic card)")
    print(
        "Pricing evidence:",
        f"requested {assessed['requestedModel']} -> resolved {assessed['model']},",
        f"{assessed['resolutionSource']}, {assessed['rateCardDigest']}",
    )
    print(
        "Rate components:",
        ", ".join(
            f"{part['component']}={part['tokens']} @ {part['ratePerUnit']}/{part['unitTokens']}"
            for part in assessed["rateComponents"]
        ),
    )
    print(
        "Policy evidence:",
        f"{final['deniedBeforeDispatch']} request blocked before dispatch,",
        "therefore no provider attempt is charged for it",
    )
    print(
        "Routing evidence:",
        f"{retry_attempts[0]['provider']} {retry_attempts[0]['providerStatus']} ->",
        f"{retry_attempts[1]['provider']} {retry_attempts[1]['providerStatus']}",
    )
    print(
        "Observability:",
        f"{partial['coverage']} at {partial['knownModeledSubtotalUsd']} USD ->",
        f"{final['coverage']} at {final['knownModeledSubtotalUsd']} USD after late usage",
    )
    print(
        "Evidence limits:",
        f"independent bill {final['independentBillStatus']},",
        f"task correctness {final['taskCorrectness']}",
    )


if __name__ == "__main__":
    main()
