"""Exact, explainable cost assessment with a backward-compatible estimate API.

The legacy ``rates`` and ``estimate`` methods remain available. New callers
should use :meth:`PricingProvider.assess` so an unknown price is represented as
unknown instead of being mistaken for a free call.
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from hashlib import sha256
from typing import Any, Literal

from .types import TokenUsage

logger = logging.getLogger("gavio.pricing")

PricingStatus = Literal["priced", "free", "unknown", "ambiguous", "invalid"]
_AMOUNT_QUANTUM = Decimal("0.000000000001")
_DATED_SUFFIX = re.compile(r"^(\d{4}-\d{2}-\d{2})$")


@dataclass(frozen=True)
class RateCard:
    """One operation-scoped rate card. Prices are decimal strings per unit."""

    card_id: str
    model: str
    input_per_unit: str
    output_per_unit: str
    unit_tokens: int = 1000
    currency: str = "USD"
    provider: str | None = None
    cache_read_per_unit: str | None = None
    cache_write_per_unit: str | None = None
    effective_from: str | None = None
    effective_to: str | None = None
    source: str = "caller-supplied"
    verification: str = "unverified"
    explicitly_free: bool = False
    aliases: tuple[str, ...] = ()
    operations: tuple[str, ...] = ()


@dataclass(frozen=True)
class UsageBreakdown:
    """Normalized token counts with explicit cache inclusion semantics.

    ``input_tokens`` means uncached input when ``input_basis`` is ``exclusive``
    and total input including cache tokens when it is ``inclusive``.
    """

    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    input_basis: Literal["exclusive", "inclusive"] = "exclusive"


@dataclass(frozen=True)
class PricingAssessment:
    status: PricingStatus
    model: str
    currency: str
    amount: str | None
    matched_model: str | None
    rate_card_id: str | None
    source: str | None
    verification: str | None
    usage: dict[str, int] | None = None
    reason: str | None = None
    operation: str = "chat"
    provider: str | None = None
    requested_model: str | None = None
    rate_card_digest: str | None = None
    valuation_time: str | None = None
    effective_from: str | None = None
    effective_to: str | None = None
    resolution_source: Literal["caller-override", "rate-card", "bundled-catalog"] | None = None
    rate_components: tuple[dict[str, Any], ...] = ()

    @property
    def amount_usd(self) -> str | None:
        """USD-compatible convenience value. Non-USD amounts remain unconverted."""
        return self.amount if self.currency == "USD" else None

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "schemaVersion": "1.0",
            "status": self.status,
            "model": self.model,
            "currency": self.currency,
            "amount": self.amount,
            "amountUsd": self.amount_usd,
            "matchedModel": self.matched_model,
            "rateCardId": self.rate_card_id,
            "rateCardDigest": self.rate_card_digest,
            "source": self.source,
            "verification": self.verification,
            "operation": self.operation,
            "provider": self.provider,
            "requestedModel": self.requested_model or self.model,
            "valuationTime": self.valuation_time,
            "effectiveFrom": self.effective_from,
            "effectiveTo": self.effective_to,
            "resolutionSource": self.resolution_source,
            "rateComponents": [dict(component) for component in self.rate_components],
        }
        if self.usage is not None:
            result["usage"] = dict(self.usage)
        if self.reason is not None:
            result["reason"] = self.reason
        return result


# These values preserve the SDK's former static estimates. Their historical
# source metadata was absent, so the new API labels them as unverified. No price
# has been refreshed or presented as a provider invoice rate here.
_DEFAULT_PRICES: dict[str, tuple[str, str]] = {
    "gpt-4o": ("0.0025", "0.010"),
    "gpt-4o-mini": ("0.00015", "0.0006"),
    "openai/gpt-4o": ("0.0025", "0.010"),
    "openai/gpt-4o-mini": ("0.00015", "0.0006"),
    "o1": ("0.015", "0.060"),
    "o1-mini": ("0.0011", "0.0044"),
    "claude-sonnet-4-6": ("0.003", "0.015"),
    "claude-sonnet-4-20250514": ("0.003", "0.015"),
    "claude-haiku-4-5": ("0.0008", "0.004"),
    "claude-opus-4-1": ("0.015", "0.075"),
    "gemini-2.0-flash": ("0.0001", "0.0004"),
    "gemini-1.5-flash": ("0.000075", "0.0003"),
    "gemini-1.5-pro": ("0.00125", "0.005"),
    "mock": ("0", "0"),
}


class PricingProvider:
    """Resolve deterministic prices and return structured cost assessments."""

    def __init__(
        self,
        prices: dict[str, tuple[float | str, float | str]] | None = None,
        *,
        rate_cards: list[RateCard] | tuple[RateCard, ...] = (),
    ) -> None:
        self._legacy_prices = dict(_DEFAULT_PRICES)
        self._overrides: dict[str, tuple[str, str]] = {}
        self._rate_cards = tuple(rate_cards)
        self._warned: set[str] = set()
        if prices:
            for model, rates in prices.items():
                self.set_price(model, rates[0], rates[1])

    def set_price(self, model: str, input_per_1k: float | str, output_per_1k: float | str) -> None:
        """Set an explicit legacy-compatible override after validating it."""
        if not isinstance(model, str) or not model.strip():
            raise ValueError("model must be a non-empty string")
        self._overrides[model.strip()] = (
            _decimal_rate(input_per_1k),
            _decimal_rate(output_per_1k),
        )

    def assess(
        self,
        model: str,
        usage: TokenUsage | UsageBreakdown,
        *,
        provider: str | None = None,
        operation: str = "chat",
        at: str | None = None,
        requested_model: str | None = None,
    ) -> PricingAssessment:
        """Return a typed assessment. Unknown prices have a null amount."""
        requested_model = (
            requested_model or model.strip() if isinstance(model, str) else requested_model
        )
        if not isinstance(model, str) or not model.strip():
            return _invalid_assessment(
                str(model), "invalid-model", operation, provider, requested_model, at
            )
        if not isinstance(operation, str) or not operation.strip():
            return _invalid_assessment(
                model, "invalid-operation", operation, provider, requested_model, at
            )

        breakdown = (
            UsageBreakdown(usage.prompt_tokens, usage.completion_tokens)
            if isinstance(usage, TokenUsage)
            else usage
        )
        if not isinstance(breakdown, UsageBreakdown):
            return _invalid_assessment(
                model, "invalid-usage-type", operation, provider, requested_model, at
            )
        counts = (
            breakdown.input_tokens,
            breakdown.output_tokens,
            breakdown.cache_read_tokens,
            breakdown.cache_write_tokens,
        )
        if any(type(value) is not int or value < 0 for value in counts):
            return _invalid_assessment(
                model, "invalid-usage", operation, provider, requested_model, at
            )
        if breakdown.input_basis not in ("exclusive", "inclusive"):
            return _invalid_assessment(
                model, "invalid-input-basis", operation, provider, requested_model, at
            )

        card, matched_model, resolution_status, resolution_source = self._resolve(
            model.strip(), provider=provider, operation=operation, at=at
        )
        if resolution_status != "resolved" or card is None:
            status: PricingStatus = "ambiguous" if resolution_status == "ambiguous" else "unknown"
            return PricingAssessment(
                status,
                model.strip(),
                "USD",
                None,
                matched_model,
                None,
                None,
                None,
                _usage_dict(breakdown),
                "ambiguous-rate-card" if status == "ambiguous" else "no-matching-rate-card",
                operation,
                provider=provider,
                requested_model=requested_model,
                valuation_time=at,
            )

        uncached_input = (
            breakdown.input_tokens - breakdown.cache_read_tokens - breakdown.cache_write_tokens
            if breakdown.input_basis == "inclusive"
            else breakdown.input_tokens
        )
        if uncached_input < 0:
            return _invalid_assessment(
                model.strip(), "cache-counts-exceed-input", operation, provider, requested_model, at
            )

        if card.effective_from or card.effective_to:
            if at is None:
                return PricingAssessment(
                    "unknown",
                    model.strip(),
                    card.currency,
                    None,
                    matched_model,
                    card.card_id,
                    card.source,
                    card.verification,
                    _usage_dict(breakdown),
                    "valuation-time-required",
                    operation,
                    provider=provider or card.provider,
                    requested_model=requested_model,
                    rate_card_digest=_rate_card_digest(card),
                    valuation_time=at,
                    effective_from=card.effective_from,
                    effective_to=card.effective_to,
                    resolution_source=resolution_source,
                    rate_components=_rate_components(card, breakdown, uncached_input),
                )
            try:
                valuation_date = date.fromisoformat(at[:10])
                valid_from = (
                    date.fromisoformat(card.effective_from) if card.effective_from else None
                )
                valid_to = date.fromisoformat(card.effective_to) if card.effective_to else None
            except ValueError:
                return _invalid_assessment(
                    model.strip(),
                    "invalid-valuation-time",
                    operation,
                    provider,
                    requested_model,
                    at,
                )
            if (
                valid_from
                and valuation_date < valid_from
                or valid_to
                and valuation_date >= valid_to
            ):
                return PricingAssessment(
                    "unknown",
                    model.strip(),
                    card.currency,
                    None,
                    matched_model,
                    card.card_id,
                    card.source,
                    card.verification,
                    _usage_dict(breakdown),
                    "rate-card-outside-effective-period",
                    operation,
                    provider=provider or card.provider,
                    requested_model=requested_model,
                    rate_card_digest=_rate_card_digest(card),
                    valuation_time=at,
                    effective_from=card.effective_from,
                    effective_to=card.effective_to,
                    resolution_source=resolution_source,
                    rate_components=_rate_components(card, breakdown, uncached_input),
                )

        if card.unit_tokens <= 0:
            return _invalid_assessment(
                model.strip(), "invalid-rate-unit", operation, provider, requested_model, at
            )
        if breakdown.cache_read_tokens and card.cache_read_per_unit is None:
            return PricingAssessment(
                "unknown",
                model.strip(),
                card.currency,
                None,
                matched_model,
                card.card_id,
                card.source,
                card.verification,
                _usage_dict(breakdown, uncached_input),
                "cache-read-rate-missing",
                operation,
                provider=provider or card.provider,
                requested_model=requested_model,
                rate_card_digest=_rate_card_digest(card),
                valuation_time=at,
                effective_from=card.effective_from,
                effective_to=card.effective_to,
                resolution_source=resolution_source,
                rate_components=_rate_components(card, breakdown, uncached_input),
            )
        if breakdown.cache_write_tokens and card.cache_write_per_unit is None:
            return PricingAssessment(
                "unknown",
                model.strip(),
                card.currency,
                None,
                matched_model,
                card.card_id,
                card.source,
                card.verification,
                _usage_dict(breakdown, uncached_input),
                "cache-write-rate-missing",
                operation,
                provider=provider or card.provider,
                requested_model=requested_model,
                rate_card_digest=_rate_card_digest(card),
                valuation_time=at,
                effective_from=card.effective_from,
                effective_to=card.effective_to,
                resolution_source=resolution_source,
                rate_components=_rate_components(card, breakdown, uncached_input),
            )

        component_rates = (
            (uncached_input, card.input_per_unit),
            (breakdown.cache_read_tokens, card.cache_read_per_unit or "0"),
            (breakdown.cache_write_tokens, card.cache_write_per_unit or "0"),
            (breakdown.output_tokens, card.output_per_unit),
        )
        try:
            amount = sum(
                (
                    Decimal(count) * Decimal(rate) / Decimal(card.unit_tokens)
                    for count, rate in component_rates
                ),
                Decimal(0),
            ).quantize(_AMOUNT_QUANTUM, rounding=ROUND_HALF_EVEN)
        except (InvalidOperation, ValueError):
            return _invalid_assessment(
                model.strip(), "invalid-rate", operation, provider, requested_model, at
            )
        if not amount.is_finite() or amount < 0:
            return _invalid_assessment(
                model.strip(), "invalid-rate", operation, provider, requested_model, at
            )
        if card.explicitly_free and amount != 0:
            return _invalid_assessment(
                model.strip(),
                "free-card-has-nonzero-rate",
                operation,
                provider,
                requested_model,
                at,
            )
        return PricingAssessment(
            "free" if card.explicitly_free else "priced",
            model.strip(),
            card.currency,
            format(amount, ".12f"),
            matched_model,
            card.card_id,
            card.source,
            card.verification,
            _usage_dict(breakdown, uncached_input),
            None,
            operation,
            provider=provider or card.provider,
            requested_model=requested_model,
            rate_card_digest=_rate_card_digest(card),
            valuation_time=at,
            effective_from=card.effective_from,
            effective_to=card.effective_to,
            resolution_source=resolution_source,
            rate_components=_rate_components(card, breakdown, uncached_input),
        )

    def rates(self, model: str) -> tuple[float, float]:
        """Legacy rate lookup. Unknown models retain the historical zero tuple."""
        card, _, status, _ = self._resolve(model, allow_dated_variants=True)
        if status != "resolved" or card is None:
            if model not in self._warned:
                logger.warning("no verified pricing for model %r; legacy rates return zero", model)
                self._warned.add(model)
            return (0.0, 0.0)
        multiplier = Decimal(1000) / Decimal(card.unit_tokens)
        return (
            float(Decimal(card.input_per_unit) * multiplier),
            float(Decimal(card.output_per_unit) * multiplier),
        )

    def estimate(self, model: str, usage: TokenUsage) -> float:
        """Backward-compatible numeric estimate; prefer :meth:`assess`."""
        input_rate, output_rate = self.rates(model)
        amount = (usage.prompt_tokens / 1000.0) * input_rate
        amount += (usage.completion_tokens / 1000.0) * output_rate
        if not math.isfinite(amount) or amount < 0:
            if model not in self._warned:
                logger.warning("invalid usage for model %r; legacy estimate returns zero", model)
                self._warned.add(model)
            return 0.0
        return round(amount, 8)

    def _resolve(
        self,
        model: str,
        *,
        provider: str | None = None,
        operation: str | None = None,
        at: str | None = None,
        allow_dated_variants: bool = False,
    ) -> tuple[RateCard | None, str | None, str, str | None]:
        cards: list[tuple[int, RateCard, str]] = [
            (2, card, "rate-card") for card in self._rate_cards
        ]
        for key, rates in self._legacy_prices.items():
            is_mock = key == "mock"
            cards.append(
                (
                    1,
                    RateCard(
                        card_id="explicit-free:mock" if is_mock else f"legacy:{key}",
                        model=key,
                        input_per_unit=rates[0],
                        output_per_unit=rates[1],
                        source="explicit-mock-card" if is_mock else "legacy-static-table",
                        verification="explicit-free" if is_mock else "unverified",
                        explicitly_free=is_mock,
                        aliases=("mock-1",) if is_mock else (),
                    ),
                    "bundled-catalog",
                )
            )
        for key, rates in self._overrides.items():
            cards.append(
                (
                    3,
                    RateCard(
                        card_id=f"override:{key}",
                        model=key,
                        input_per_unit=rates[0],
                        output_per_unit=rates[1],
                        source="caller-override",
                        verification="caller-supplied",
                        explicitly_free=(Decimal(rates[0]) == 0 and Decimal(rates[1]) == 0),
                        aliases=("mock-1",) if key == "mock" else (),
                    ),
                    "caller-override",
                )
            )

        candidates: list[tuple[int, int, RateCard, str, str]] = []
        for priority, card, resolution_source in cards:
            if provider is not None and card.provider not in (None, provider):
                continue
            if operation is not None and card.operations and operation not in card.operations:
                continue
            if at is not None and (card.effective_from or card.effective_to):
                try:
                    when = date.fromisoformat(at[:10])
                    start = date.fromisoformat(card.effective_from) if card.effective_from else None
                    end = date.fromisoformat(card.effective_to) if card.effective_to else None
                except ValueError:
                    continue
                if start and when < start or end and when >= end:
                    continue
            if model == card.model:
                candidates.append((priority, len(card.model), card, card.model, resolution_source))
            elif model in card.aliases:
                candidates.append(
                    (priority, len(card.model) + 1, card, card.model, resolution_source)
                )
            elif allow_dated_variants:
                prefix = card.model + "-"
                if not model.startswith(prefix):
                    continue
                suffix = model[len(prefix) :]
                if not _is_valid_dated_suffix(suffix):
                    continue
                candidates.append((priority, len(card.model), card, card.model, resolution_source))
        if not candidates:
            return None, None, "unknown", None
        best_specificity = max((entry[0], entry[1]) for entry in candidates)
        best = [entry for entry in candidates if entry[:2] == best_specificity]
        identities = {(entry[2].card_id, entry[2].currency) for entry in best}
        if len(identities) > 1:
            return None, best[0][2].model, "ambiguous", None
        selected = best[0]
        return selected[2], selected[3], "resolved", selected[4]


def _decimal_rate(value: float | str) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError("rate must be a finite non-negative number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("rate must be a finite non-negative number")
    try:
        rate = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError("rate must be a finite non-negative number") from error
    if not rate.is_finite() or rate < 0:
        raise ValueError("rate must be a finite non-negative number")
    return format(rate, "f")


def _is_valid_dated_suffix(value: str) -> bool:
    match = _DATED_SUFFIX.fullmatch(value)
    if match is None:
        return False
    try:
        date.fromisoformat(match.group(1))
    except ValueError:
        return False
    return True


def _usage_dict(usage: UsageBreakdown, uncached_input: int | None = None) -> dict[str, int]:
    return {
        "inputTokens": usage.input_tokens,
        "uncachedInputTokens": usage.input_tokens if uncached_input is None else uncached_input,
        "cacheReadTokens": usage.cache_read_tokens,
        "cacheWriteTokens": usage.cache_write_tokens,
        "outputTokens": usage.output_tokens,
    }


def _rate_components(
    card: RateCard, usage: UsageBreakdown, uncached_input: int
) -> tuple[dict[str, Any], ...]:
    return (
        {
            "component": "uncached-input",
            "tokens": uncached_input,
            "ratePerUnit": _canonical_rate(card.input_per_unit),
            "unitTokens": card.unit_tokens,
        },
        {
            "component": "cache-read",
            "tokens": usage.cache_read_tokens,
            "ratePerUnit": _canonical_rate(card.cache_read_per_unit)
            if card.cache_read_per_unit is not None
            else None,
            "unitTokens": card.unit_tokens,
        },
        {
            "component": "cache-write",
            "tokens": usage.cache_write_tokens,
            "ratePerUnit": _canonical_rate(card.cache_write_per_unit)
            if card.cache_write_per_unit is not None
            else None,
            "unitTokens": card.unit_tokens,
        },
        {
            "component": "output",
            "tokens": usage.output_tokens,
            "ratePerUnit": _canonical_rate(card.output_per_unit),
            "unitTokens": card.unit_tokens,
        },
    )


def _rate_card_digest(card: RateCard) -> str:
    def field(value: str | None) -> str:
        if value is None:
            return "-1:"
        return f"{len(value.encode('utf-8'))}:{value}"

    def array(values: tuple[str, ...]) -> str:
        return "".join((field(str(len(values))), *(field(value) for value in sorted(values))))

    values = (
        "gavio.rate-card.v1",
        card.card_id,
        card.model,
        _canonical_rate(card.input_per_unit),
        _canonical_rate(card.output_per_unit),
        str(card.unit_tokens),
        card.currency,
        card.provider,
        _canonical_rate(card.cache_read_per_unit) if card.cache_read_per_unit is not None else None,
        _canonical_rate(card.cache_write_per_unit)
        if card.cache_write_per_unit is not None
        else None,
        card.effective_from,
        card.effective_to,
        card.source,
        card.verification,
        "true" if card.explicitly_free else "false",
    )
    payload = (
        "".join(field(value) for value in values) + array(card.aliases) + array(card.operations)
    )
    return f"sha256:{sha256(payload.encode('utf-8')).hexdigest()}"


def _canonical_rate(value: str) -> str:
    normalized = format(Decimal(value), "f")
    if "." in normalized:
        normalized = normalized.rstrip("0").rstrip(".")
    return normalized or "0"


def _invalid_assessment(
    model: str,
    reason: str,
    operation: str = "chat",
    provider: str | None = None,
    requested_model: str | None = None,
    valuation_time: str | None = None,
) -> PricingAssessment:
    return PricingAssessment(
        status="invalid",
        model=model,
        currency="USD",
        amount=None,
        matched_model=None,
        rate_card_id=None,
        source=None,
        verification=None,
        usage=None,
        reason=reason,
        operation=operation,
        provider=provider,
        requested_model=requested_model or model,
        valuation_time=valuation_time,
    )


def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 chars/token) for providers without a tokenizer."""
    if not text:
        return 0
    return max(1, len(text) // 4)
