"""Dimension-grouped modeled cost reports over runtime-event exports."""

from __future__ import annotations

from typing import Any

from .cost_reconciliation import (
    _amount_units,
    _format_units,
    build_cost_reconciliation_report,
)

_GROUP_FIELDS = {
    "provider": "provider",
    "model": "model",
    "agent_id": "agentId",
    "session_id": "sessionId",
    "feature": "feature",
    "tenant": "tenant",
    "user": "user",
    "endpoint": "endpoint",
    "environment": "environment",
    "workflow": "workflow",
    "tool": "tool",
    "middleware_chain": "middlewareChain",
}
_COST_DIMENSION_FIELDS = frozenset(
    {"feature", "tenant", "user", "endpoint", "environment", "workflow", "tool"}
)
_ATTEMPT_GROUP_FIELDS = frozenset({"provider", "model"})


def build_cost_attribution_report(
    events: list[dict[str, Any]], group_by: str
) -> dict[str, Any]:
    """Group attempt-level modeled cost from Inspector runtime events.

    Missing dimensions use a JSON ``null`` group value, so they cannot collide
    with a user-supplied value such as the literal string ``"unknown"``.
    Amounts stay partitioned by currency and unknown/conflicting attempts stay
    out of known subtotals.
    """
    if group_by not in _GROUP_FIELDS:
        raise ValueError(f"group_by must be one of {sorted(_GROUP_FIELDS)}")

    trace_info: dict[str, dict[str, Any]] = {}
    seen_events: dict[str, dict[str, Any]] = {}
    conflicting_event_ids: set[str] = set()
    conflicting_attempt_keys: set[tuple[str, str]] = set()
    replayed_deliveries = 0
    malformed_dimensions = 0

    for index, event in enumerate(events, 1):
        if not isinstance(event, dict):
            raise ValueError(f"runtime event {index} must be an object")
        event_id = event.get("eventId")
        trace_id = event.get("traceId")
        event_type = event.get("type")
        data = event.get("data")
        if not isinstance(event_id, str) or not event_id.strip():
            raise ValueError(f"runtime event {index} is missing a stable eventId")
        if not isinstance(trace_id, str) or not trace_id.strip():
            raise ValueError(f"runtime event {index} has no traceId")
        if (
            event.get("schemaVersion") != "1.0"
            or not isinstance(event_type, str)
            or not isinstance(data, dict)
        ):
            raise ValueError(f"runtime event {index} has a malformed envelope")

        info = trace_info.setdefault(
            trace_id,
            {
                "taskId": trace_id,
                "groupValue": None,
                "hasStart": False,
                "hasGroupValue": False,
                "dimensionConflict": False,
                "malformedDimension": False,
                "endStatus": None,
                "endSeen": False,
                "endConflict": False,
                "cacheHit": False,
            },
        )
        assigned_task = data.get("rootRunId")
        if not info["hasStart"] and isinstance(assigned_task, str) and assigned_task:
            info["taskId"] = assigned_task

        prior = seen_events.get(event_id)
        if prior is not None:
            if prior == event:
                replayed_deliveries += 1
            else:
                conflicting_event_ids.add(event_id)
                for conflicted in (prior, event):
                    owner_trace_id = conflicted.get("traceId")
                    owner = trace_info.get(owner_trace_id)
                    owner_type = conflicted.get("type")
                    owner_data = conflicted.get("data")
                    if owner is None or not isinstance(owner_data, dict):
                        continue
                    if owner_type == "trace.start":
                        owner["dimensionConflict"] = True
                    if owner_type == "trace.end":
                        owner["endConflict"] = True
                        owner["endStatus"] = None
                        owner["cacheHit"] = False
                        if group_by == "middleware_chain":
                            owner["dimensionConflict"] = True
                    if owner_type in ("provider.call.start", "provider.call.end"):
                        conflicting_attempt_keys.add(
                            (owner_trace_id, _attempt_id(owner_trace_id, owner_data))
                        )
            continue
        seen_events[event_id] = event

        if event_type == "trace.start":
            task_id = data.get("rootRunId")
            task_id = task_id if isinstance(task_id, str) and task_id else trace_id
            value, malformed = _group_value(data, group_by)
            if group_by != "middleware_chain":
                malformed_dimensions += int(malformed)
            if not info["hasStart"]:
                info["taskId"] = task_id
                info["hasStart"] = True
                if group_by != "middleware_chain":
                    info["groupValue"] = value
                    info["hasGroupValue"] = True
            elif info["taskId"] != task_id or (
                group_by != "middleware_chain" and info["groupValue"] != value
            ):
                info["dimensionConflict"] = True
        elif event_type == "trace.end":
            if group_by == "middleware_chain":
                value, malformed = _group_value(data, group_by)
                malformed_dimensions += int(malformed)
                if not info["hasGroupValue"]:
                    info["groupValue"] = value
                    info["hasGroupValue"] = True
                elif info["groupValue"] != value:
                    info["dimensionConflict"] = True
            if not info["endSeen"]:
                info["endStatus"] = data.get("status")
                info["cacheHit"] = data.get("cacheHit") is True
                info["endSeen"] = True
            elif info["endStatus"] != data.get("status") or info["cacheHit"] != (
                data.get("cacheHit") is True
            ):
                info["endConflict"] = True
                info["endStatus"] = None
                info["cacheHit"] = False

    # Reconciliation provides one shared source for replay, late correction,
    # exact amount validation, and attempt conflict semantics.
    task_ids = {info["taskId"] for info in trace_info.values()}
    attempts_by_id: dict[tuple[str, str], dict[str, Any]] = {}
    for task_id in sorted(task_ids):
        report = build_cost_reconciliation_report(events, task_id)
        for attempt in report["attempts"]:
            attempts_by_id[(attempt["traceId"], attempt["attemptId"])] = attempt

    attempts_without_group_value = 0
    attempts_with_group_value = 0
    for (trace_id, attempt_id), attempt in attempts_by_id.items():
        info = trace_info.get(trace_id, {})
        if group_by in _ATTEMPT_GROUP_FIELDS:
            raw_value = attempt.get(group_by)
            if raw_value is None:
                value, malformed = None, False
            elif isinstance(raw_value, str):
                value = raw_value.strip() or None
                malformed = not bool(value)
            else:
                value, malformed = None, True
            malformed_dimensions += int(malformed)
        else:
            value = info.get("groupValue")
        if info.get("dimensionConflict"):
            value = None
        attempt["groupValue"] = value
        if (trace_id, attempt_id) in conflicting_attempt_keys:
            attempt["status"] = "conflict"
            attempt["amount"] = None
            attempt["reason"] = "conflicting-event-id-payload"
        if value is None:
            attempts_without_group_value += 1
        else:
            attempts_with_group_value += 1

    attempts_by_trace: dict[str, list[dict[str, Any]]] = {}
    for attempt in attempts_by_id.values():
        attempts_by_trace.setdefault(attempt["traceId"], []).append(attempt)

    groups: dict[str | None, dict[str, Any]] = {}
    total_by_currency: dict[str, int] = {}
    attributed_by_currency: dict[str, int] = {}
    unknown_attempts = 0
    conflicting_attempts = 0
    denied_before_dispatch = 0
    local_cache_hits = 0
    provider_attempts = 0
    retries = 0
    assigned_requests = 0
    dimension_conflicts = 0

    for trace_id, info in trace_info.items():
        trace_attempts = attempts_by_trace.get(trace_id, [])
        if group_by in _ATTEMPT_GROUP_FIELDS and trace_attempts:
            trace_values = {attempt.get("groupValue") for attempt in trace_attempts}
        else:
            trace_values = {
                None if info["dimensionConflict"] else info["groupValue"]
            }
        assigned_values = {value for value in trace_values if value is not None}
        if assigned_values:
            assigned_requests += 1
        request_values = trace_values or {None}
        if info["dimensionConflict"]:
            dimension_conflicts += 1
        for value in request_values:
            groups.setdefault(value, _new_group(value))["requests"] += 1
        provider_attempts += len(trace_attempts)
        retries += max(0, len(trace_attempts) - 1)

        no_attempt_value = None if info["dimensionConflict"] else info["groupValue"]
        if info["endStatus"] == "blocked" and not trace_attempts and not info["endConflict"]:
            group = groups.setdefault(no_attempt_value, _new_group(no_attempt_value))
            group["deniedBeforeDispatch"] += 1
            denied_before_dispatch += 1
        if info["cacheHit"] and not info["endConflict"]:
            group = groups.setdefault(no_attempt_value, _new_group(no_attempt_value))
            group["localCacheHits"] += 1
            local_cache_hits += 1

        for attempt in trace_attempts:
            value = attempt.get("groupValue")
            group = groups.setdefault(value, _new_group(value))
            group["providerAttempts"] += 1
            if group_by in _ATTEMPT_GROUP_FIELDS:
                try:
                    is_retry = int(attempt.get("attempt", 1)) > 1
                except (TypeError, ValueError):
                    is_retry = False
                group["retries"] += int(is_retry)
            if attempt["status"] in ("priced", "free"):
                currency = str(attempt.get("currency") or "USD")
                amount = _amount_units(str(attempt["amount"]))
                total_by_currency[currency] = total_by_currency.get(currency, 0) + amount
                group["knownModeledSubtotalByCurrency"][currency] = (
                    group["knownModeledSubtotalByCurrency"].get(currency, 0) + amount
                )
                if value is not None:
                    attributed_by_currency[currency] = (
                        attributed_by_currency.get(currency, 0) + amount
                    )
            elif attempt["status"] == "conflict":
                group["conflictingAttempts"] += 1
                conflicting_attempts += 1
            else:
                group["unknownDispatchedAttempts"] += 1
                unknown_attempts += 1
        if group_by not in _ATTEMPT_GROUP_FIELDS and len(trace_attempts) > 1:
            groups.setdefault(no_attempt_value, _new_group(no_attempt_value))["retries"] += (
                len(trace_attempts) - 1
            )

    missing_requests = len(trace_info) - assigned_requests
    partial = bool(
        missing_requests
        or attempts_without_group_value
        or malformed_dimensions
        or dimension_conflicts
        or conflicting_event_ids
        or unknown_attempts
        or conflicting_attempts
    )
    ordered_keys = sorted(groups, key=lambda item: (item is not None, item or ""))
    ordered_groups = [groups[key] for key in ordered_keys]
    totals = _formatted(total_by_currency)
    attributed = _formatted(attributed_by_currency)
    unassigned = _formatted(groups.get(None, _new_group(None))["knownModeledSubtotalByCurrency"])

    if unknown_attempts or conflicting_attempts or conflicting_event_ids:
        next_action = (
            "Resolve every unknown or conflicting provider attempt before treating known modeled "
            "subtotals as complete."
        )
    elif (
        missing_requests
        or attempts_without_group_value
        or malformed_dimensions
        or dimension_conflicts
    ):
        next_action = (
            "Supply a valid cost dimension for each request before treating "
            "attribution as complete."
        )
    else:
        next_action = (
            "Modeled usage and attribution are covered for the supplied event window. "
            "An independent provider bill is unavailable."
        )

    return {
        "schemaVersion": "gavio.cost-attribution.v1",
        "evidenceScope": "supplied-event-window",
        "inputFormat": "gavio.runtime-event.v1",
        "groupBy": group_by,
        "coverage": "partial" if partial else "complete",
        "eventCount": len(events),
        "uniqueEventCount": len(seen_events),
        "replayedEventDeliveries": replayed_deliveries,
        "conflictingEventIds": len(conflicting_event_ids),
        "requestCount": len(trace_info),
        "requestsWithGroupValue": assigned_requests,
        "requestsWithoutGroupValue": missing_requests,
        "attemptsWithGroupValue": attempts_with_group_value,
        "attemptsWithoutGroupValue": attempts_without_group_value,
        "malformedDimensionValues": malformed_dimensions,
        "conflictingDimensionAssignments": dimension_conflicts,
        "providerAttempts": provider_attempts,
        "retries": retries,
        "deniedBeforeDispatch": denied_before_dispatch,
        "localCacheHits": local_cache_hits,
        "knownModeledSubtotalByCurrency": totals,
        "knownModeledSubtotalUsd": totals.get("USD"),
        "attributedKnownSubtotalByCurrency": attributed,
        "unassignedKnownSubtotalByCurrency": unassigned,
        "unknownDispatchedAttempts": unknown_attempts,
        "conflictingAttempts": conflicting_attempts,
        "independentBillStatus": "unavailable",
        "taskCorrectness": "ungraded",
        "groups": [_format_group(group) for group in ordered_groups],
        "attempts": [
            {
                "attemptId": item["attemptId"],
                "traceId": item["traceId"],
                "groupValue": item.get("groupValue"),
                "provider": item.get("provider"),
                "model": item.get("model"),
                "status": item["status"],
                "amount": item["amount"],
                "currency": item["currency"],
                "reason": item.get("reason"),
            }
            for item in sorted(
                attempts_by_id.values(), key=lambda row: (row["traceId"], row["attemptId"])
            )
        ],
        "nextAction": next_action,
    }


def _group_value(data: dict[str, Any], group_by: str) -> tuple[str | None, bool]:
    if group_by in _COST_DIMENSION_FIELDS:
        dimensions = data.get("costDimensions")
        if "costDimensions" in data and not isinstance(dimensions, dict):
            return None, True
        value = dimensions.get(group_by) if isinstance(dimensions, dict) else None
    else:
        value = data.get(_GROUP_FIELDS[group_by])
        if group_by == "middleware_chain":
            if value is None:
                value = data.get("interceptorsFired")
            if isinstance(value, list):
                if any(not isinstance(item, str) for item in value):
                    return None, True
                value = ">".join(value) if value else "[]"
    if value is None:
        return None, False
    if isinstance(value, str):
        stripped = value.strip()
        return (stripped or None), not bool(stripped)
    return None, True


def _attempt_id(trace_id: str, data: dict[str, Any]) -> str:
    attempt_id = data.get("attemptId")
    if isinstance(attempt_id, str) and attempt_id:
        return attempt_id
    attempt = data.get("attempt", 1)
    return f"{trace_id}:{attempt}"


def _new_group(value: str | None) -> dict[str, Any]:
    return {
        "value": value,
        "requests": 0,
        "providerAttempts": 0,
        "retries": 0,
        "deniedBeforeDispatch": 0,
        "localCacheHits": 0,
        "knownModeledSubtotalByCurrency": {},
        "unknownDispatchedAttempts": 0,
        "conflictingAttempts": 0,
    }


def _format_group(group: dict[str, Any]) -> dict[str, Any]:
    out = dict(group)
    out["knownModeledSubtotalByCurrency"] = _formatted(group["knownModeledSubtotalByCurrency"])
    return out


def _formatted(values: dict[str, int]) -> dict[str, str]:
    return {currency: _format_units(amount) for currency, amount in sorted(values.items())}
