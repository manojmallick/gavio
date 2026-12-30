"""Normalize common provider rate-limit timing headers to milliseconds."""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

_RESET_HEADERS = (
    "x-ratelimit-reset-requests",
    "x-ratelimit-reset-tokens",
    "x-ratelimit-reset",
    "ratelimit-reset",
    "anthropic-ratelimit-requests-reset",
    "anthropic-ratelimit-tokens-reset",
)
_DURATION_TOKEN = re.compile(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h|d)", re.IGNORECASE)
_DURATION_MULTIPLIERS = {"ms": 1, "s": 1_000, "m": 60_000, "h": 3_600_000, "d": 86_400_000}


def _header(headers: Any, name: str) -> str | None:
    if headers is None:
        return None
    try:
        value = headers.get(name)
    except (AttributeError, TypeError):
        return None
    if not isinstance(value, str):
        try:
            value = next(
                candidate for key, candidate in headers.items()
                if isinstance(key, str) and key.casefold() == name.casefold()
            )
        except (AttributeError, StopIteration, TypeError):
            return None
    return value.strip() if isinstance(value, str) and value.strip() else None


def _delay_from_date(value: str, now_ms: float) -> int | None:
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (TypeError, ValueError, OverflowError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return max(0, int((parsed.timestamp() * 1_000) - now_ms + 0.999999))


def _delay_from_reset(value: str, now_ms: float) -> int | None:
    try:
        number = float(value)
    except ValueError:
        number = -1
    if number >= 0:
        target_ms = number if number >= 1_000_000_000_000 else (
            number * 1_000 if number >= 1_000_000_000 else now_ms + number * 1_000
        )
        delay = max(0, int(target_ms - now_ms + 0.999999))
        return delay if delay <= 9_007_199_254_740_991 else None

    matches = list(_DURATION_TOKEN.finditer(value))
    normalized_matches = "".join(match.group(0) for match in matches).replace(" ", "").lower()
    normalized_value = value.replace(" ", "").lower()
    if matches and normalized_matches == normalized_value:
        milliseconds = sum(
            float(match.group(1)) * _DURATION_MULTIPLIERS[match.group(2).lower()]
            for match in matches
        )
        if milliseconds >= 0 and milliseconds <= 9_007_199_254_740_991:
            return int(milliseconds + 0.999999)
    return _delay_from_date(value, now_ms)


def provider_retry_after_ms(headers: Any, *, now_ms: float | None = None) -> int | None:
    """Return the longest valid retry/reset hint without retaining raw headers."""
    now = time.time() * 1_000 if now_ms is None else now_ms
    values: list[int] = []

    retry_after_ms = _header(headers, "retry-after-ms")
    if retry_after_ms is not None:
        try:
            value = float(retry_after_ms)
        except ValueError:
            value = -1
        if value >= 0 and value <= 9_007_199_254_740_991:
            values.append(int(value + 0.999999))

    retry_after = _header(headers, "retry-after")
    if retry_after is not None:
        try:
            seconds = float(retry_after)
        except ValueError:
            seconds = -1
        if seconds >= 0 and seconds <= 9_007_199_254_740:
            values.append(int(seconds * 1_000 + 0.999999))
        else:
            parsed = _delay_from_date(retry_after, now)
            if parsed is not None:
                values.append(parsed)

    for name in _RESET_HEADERS:
        value = _header(headers, name)
        if value is not None:
            parsed = _delay_from_reset(value, now)
            if parsed is not None:
                values.append(parsed)
    return max(values) if values else None
