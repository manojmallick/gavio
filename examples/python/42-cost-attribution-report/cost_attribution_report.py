"""Offline persisted cost attribution and provider-fallback walkthrough."""

import json
from pathlib import Path

from gavio.inspector import build_cost_attribution_report


def main() -> None:
    root = Path(__file__).resolve().parents[3]
    fixture = json.loads(
        (root / "test-vectors/cost-governance/cost-attribution.json").read_text(
            encoding="utf-8"
        )
    )
    report = build_cost_attribution_report(fixture["events"], fixture["groupBy"])
    expected = fixture["expected"]
    for key, value in expected.items():
        if key in ("groups", "attempts"):
            continue
        if report[key] != value:
            raise AssertionError(f"{key}: expected {value!r}, got {report[key]!r}")

    expected_groups = expected["groups"]
    actual_groups = [
        {
            key: group[key]
            for key in (
                "value",
                "requests",
                "providerAttempts",
                "retries",
                "knownModeledSubtotalByCurrency",
            )
        }
        for group in report["groups"]
    ]
    if actual_groups != expected_groups:
        raise AssertionError(f"unexpected provider groups: {actual_groups!r}")
    if report["attempts"] != expected["attempts"]:
        raise AssertionError("attempt-level report did not match the shared vector")

    by_provider = {group["value"]: group for group in report["groups"]}
    primary = by_provider["primary"]["knownModeledSubtotalByCurrency"]["USD"]
    backup = by_provider["backup"]["knownModeledSubtotalByCurrency"]["USD"]
    print("Synthetic persisted runtime events; no LLM provider was called.")
    print(f"Primary attempt: {primary} USD. Backup retry: {backup} USD.")
    print(
        f"Known modeled subtotal: {report['knownModeledSubtotalUsd']} USD; "
        f"{report['coverage'].upper()} coverage."
    )
    print("These modeled values cover this event window, not a provider invoice.")


if __name__ == "__main__":
    main()
