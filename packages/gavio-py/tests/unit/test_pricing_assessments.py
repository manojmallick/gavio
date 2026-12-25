"""Typed pricing and cache normalization across the shared DEV vectors."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gavio.pricing import PricingProvider, RateCard, UsageBreakdown
from gavio.providers.anthropic import from_provider_response
from gavio.types import TokenUsage

_VECTOR = (
    Path(__file__).resolve().parents[4] / "test-vectors/cost-governance/pricing-assessments.json"
)
_CASES = json.loads(_VECTOR.read_text(encoding="utf-8"))["cases"]


def _rate_cards(case: dict) -> list[RateCard]:
    return [
        RateCard(
            card_id=card["cardId"],
            model=card["model"],
            input_per_unit=card["inputPerUnit"],
            output_per_unit=card["outputPerUnit"],
            unit_tokens=card.get("unitTokens", 1000),
            currency=card.get("currency", "USD"),
            cache_read_per_unit=card.get("cacheReadPerUnit"),
            cache_write_per_unit=card.get("cacheWritePerUnit"),
            effective_from=card.get("effectiveFrom"),
            effective_to=card.get("effectiveTo"),
            source=card.get("source", "caller-supplied"),
            verification=card.get("verification", "unverified"),
            explicitly_free=card.get("explicitlyFree", False),
            aliases=tuple(card.get("aliases", [])),
            operations=tuple(card.get("operations", [])),
        )
        for card in case.get("rateCards", [])
    ]


@pytest.mark.parametrize("case", _CASES, ids=lambda case: case["id"])
def test_pricing_assessment_vectors(case: dict) -> None:
    provider = PricingProvider(rate_cards=_rate_cards(case))
    raw = case["usage"]
    usage = UsageBreakdown(
        input_tokens=raw["inputTokens"],
        output_tokens=raw["outputTokens"],
        cache_read_tokens=raw.get("cacheReadTokens", 0),
        cache_write_tokens=raw.get("cacheWriteTokens", 0),
        input_basis=raw.get("inputBasis", "exclusive"),
    )
    result = provider.assess(case["model"], usage)
    expected = case["expected"]
    assert result.status == expected["status"]
    assert result.amount_usd == expected["amountUsd"]
    assert result.amount == expected.get("amount", expected["amountUsd"])
    assert result.matched_model == expected["matchedModel"]
    result_data = result.to_dict()
    if "rateCardDigest" in expected:
        assert result_data["rateCardDigest"] == expected["rateCardDigest"]
    if "resolutionSource" in expected:
        assert result_data["resolutionSource"] == expected["resolutionSource"]
    if "requestedModel" in expected:
        assert result_data["requestedModel"] == expected["requestedModel"]
    if "provider" in expected:
        assert result_data["provider"] == expected["provider"]
    if "rateComponents" in expected:
        assert result_data["rateComponents"] == expected["rateComponents"]


def test_unknown_is_structured_unknown_while_legacy_numeric_api_is_preserved() -> None:
    provider = PricingProvider()
    result = provider.assess("unlisted-model", TokenUsage(1000, 1000))
    assert result.status == "unknown"
    assert result.amount_usd is None
    assert provider.estimate("unlisted-model", TokenUsage(1000, 1000)) == 0.0


def test_explicit_override_wins_over_the_default_card() -> None:
    provider = PricingProvider({"mock": (1000.0, 1000.0)})
    result = provider.assess("mock", TokenUsage(1, 1))
    assert result.status == "priced"
    assert result.amount_usd == "2.000000000000"
    assert result.source == "caller-override"
    reported_model = provider.assess("mock-1", TokenUsage(1, 1))
    assert reported_model.amount_usd == "2.000000000000"
    assert reported_model.matched_model == "mock"
    assert reported_model.to_dict()["resolutionSource"] == "caller-override"


def test_assessment_retains_requested_deployment_and_valuation_metadata() -> None:
    provider = PricingProvider(
        rate_cards=[
            RateCard(
                card_id="scoped-card",
                model="actual-model-v2",
                input_per_unit="0.0025",
                output_per_unit="0.010",
                unit_tokens=1000,
                currency="USD",
                provider="azure_openai",
                effective_from="2026-07-01",
                effective_to="2027-01-01",
                source="synthetic",
                verification="synthetic",
                operations=("chat",),
            )
        ]
    )
    result = provider.assess(
        "actual-model-v2",
        TokenUsage(1000, 100),
        provider="azure_openai",
        operation="chat",
        at="2026-08-01T00:00:00Z",
        requested_model="deployment-prod",
    ).to_dict()
    assert result["amount"] == "0.003500000000"
    assert result["requestedModel"] == "deployment-prod"
    assert result["provider"] == "azure_openai"
    assert result["resolutionSource"] == "rate-card"
    assert result["valuationTime"] == "2026-08-01T00:00:00Z"
    assert result["effectiveFrom"] == "2026-07-01"
    assert result["effectiveTo"] == "2027-01-01"
    assert result["rateCardDigest"].startswith("sha256:")
    assert result["rateComponents"] == [
        {
            "component": "uncached-input",
            "tokens": 1000,
            "ratePerUnit": "0.0025",
            "unitTokens": 1000,
        },
        {"component": "cache-read", "tokens": 0, "ratePerUnit": None, "unitTokens": 1000},
        {"component": "cache-write", "tokens": 0, "ratePerUnit": None, "unitTokens": 1000},
        {"component": "output", "tokens": 100, "ratePerUnit": "0.01", "unitTokens": 1000},
    ]


def test_negative_rate_is_rejected() -> None:
    with pytest.raises(ValueError, match="finite non-negative"):
        PricingProvider({"bad": (-1.0, 1.0)})


def test_scientific_notation_rate_is_normalized_to_exact_decimal() -> None:
    provider = PricingProvider(rate_cards=[RateCard("tiny", "tiny-model", "1e-7", "0")])
    assert provider.assess("tiny-model", TokenUsage(1000, 0)).amount == "0.000000100000"


def test_anthropic_cache_usage_survives_provider_normalization() -> None:
    completion = from_provider_response(
        {
            "content": [{"type": "text", "text": "ok"}],
            "model": "dev-cache-model",
            "usage": {
                "input_tokens": 10,
                "output_tokens": 5,
                "cache_creation_input_tokens": 1000,
                "cache_read_input_tokens": 2000,
            },
        }
    )
    assert completion.usage_breakdown == {
        "inputTokens": 10,
        "outputTokens": 5,
        "cacheReadTokens": 2000,
        "cacheWriteTokens": 1000,
        "inputBasis": "exclusive",
    }
