"""Attempt-level modeled-cost reconciliation for bounded Inspector evidence.

This report never describes provider invoices. It deduplicates replayed events by
event ID, deduplicates liabilities by attempt ID, preserves unknown attempts, and
keeps totals partitioned by original currency.
"""

from __future__ import annotations

import re
from typing import Any


def build_cost_reconciliation_report(events: list[dict[str, Any]], task_id: str) -> dict[str, Any]:
    """Build the cost-reconciliation v1 report from Inspector events.

    The in-memory Inspector supplies a bounded event window. The report's
    coverage therefore describes only the events supplied to this function.
    """
    trace_tasks: dict[str, str] = {}
    task_traces: set[str] = set()
    seen_events: dict[str, dict[str, Any]] = {}
    conflicting_event_ids: set[str] = set()
    attempts: dict[str, dict[str, Any]] = {}
    denied: set[str] = set()
    cache_hits: set[str] = set()

    for event in events:
        trace_id = str(event.get("traceId") or "")
        event_type = event.get("type")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if not trace_id or not isinstance(event_type, str):
            continue
        event_id = str(event.get("eventId") or f"{trace_id}:{event.get('seq')}:{event_type}")
        previous_event = seen_events.get(event_id)
        if previous_event is not None:
            if (
                previous_event != event
                and previous_event.get("type") in ("provider.call.start", "provider.call.end")
                and event_type in ("provider.call.start", "provider.call.end")
            ):
                _mark_conflicting_delivery(attempts, previous_event)
                _mark_conflicting_delivery(attempts, event)
                conflicting_event_ids.add(event_id)
            continue
        seen_events[event_id] = event

        if event_type == "trace.start":
            assigned_task = str(data.get("rootRunId") or trace_id)
            trace_tasks[trace_id] = assigned_task
            if assigned_task == task_id:
                task_traces.add(trace_id)
            continue

        assigned_task = str(data.get("rootRunId") or trace_tasks.get(trace_id) or trace_id)
        if assigned_task != task_id:
            continue
        task_traces.add(trace_id)

        if event_type == "provider.call.start":
            attempt_id = str(data.get("attemptId") or f"{trace_id}:{data.get('attempt', 1)}")
            attempt_key = _attempt_key(trace_id, attempt_id)
            item = attempts.setdefault(
                attempt_key,
                {
                    "attemptId": attempt_id,
                    "traceId": trace_id,
                    "provider": data.get("provider"),
                    "model": data.get("model"),
                    "status": "pending",
                    "amount": None,
                    "currency": None,
                    "reason": "attempt-dispatched-awaiting-usage",
                },
            )
            item["provider"] = data.get("provider", item.get("provider"))
            item["model"] = data.get("model", item.get("model"))
            item["attempt"] = data.get("attempt", item.get("attempt"))
        elif event_type == "provider.call.end":
            attempt_id = str(data.get("attemptId") or f"{trace_id}:{data.get('attempt', 1)}")
            attempt_key = _attempt_key(trace_id, attempt_id)
            item = attempts.setdefault(
                attempt_key,
                {
                    "attemptId": attempt_id,
                    "traceId": trace_id,
                    "provider": None,
                    "model": data.get("modelVersion"),
                    "status": "pending",
                    "amount": None,
                    "currency": None,
                    "reason": "attempt-end-without-start",
                },
            )
            assessment = data.get("gavioCostAssessment")
            state = _assessment_state(assessment)
            item["providerStatus"] = data.get("status")
            if isinstance(assessment, dict):
                item["model"] = assessment.get("model", item.get("model"))
                item["rateCardId"] = assessment.get("rateCardId")
                for evidence_key in (
                    "rateCardDigest",
                    "requestedModel",
                    "resolutionSource",
                    "valuationTime",
                    "effectiveFrom",
                    "effectiveTo",
                    "usage",
                    "rateComponents",
                ):
                    if evidence_key in assessment:
                        item[evidence_key] = assessment[evidence_key]
                item["source"] = assessment.get("source")
                item["verification"] = assessment.get("verification")
            _apply_assessment(item, state)
        elif event_type == "trace.end":
            if data.get("status") == "blocked":
                denied.add(trace_id)
            if data.get("cacheHit") is True:
                cache_hits.add(trace_id)

    by_currency: dict[str, int] = {}
    unknown = 0
    conflicts = 0
    retry_counts: dict[str, int] = {}
    for item in attempts.values():
        retry_counts[item["traceId"]] = retry_counts.get(item["traceId"], 0) + 1
        if item["status"] in ("priced", "free"):
            currency = str(item.get("currency") or "USD")
            by_currency[currency] = by_currency.get(currency, 0) + _amount_units(
                str(item["amount"])
            )
        elif item["status"] == "conflict":
            conflicts += 1
        else:
            unknown += 1

    totals = {currency: _format_units(amount) for currency, amount in sorted(by_currency.items())}
    retry_count = sum(max(0, count - 1) for count in retry_counts.values())
    partial = unknown > 0 or conflicts > 0
    attempted_traces = {item["traceId"] for item in attempts.values()}
    return {
        "schemaVersion": "gavio.cost-reconciliation.v1",
        "evidenceScope": "supplied-event-window",
        "taskId": task_id,
        "coverage": "partial" if partial else "complete",
        "requestCount": len(task_traces),
        "providerAttempts": len(attempts),
        "retries": retry_count,
        "deniedBeforeDispatch": len(denied - attempted_traces),
        "localCacheHits": len(cache_hits),
        "knownModeledSubtotalByCurrency": totals,
        "knownModeledSubtotalUsd": totals.get("USD"),
        "unknownDispatchedAttempts": unknown,
        "conflictingAttempts": conflicts,
        "independentBillStatus": "unavailable",
        "taskCorrectness": "ungraded",
        "attempts": sorted(
            attempts.values(), key=lambda item: (item["attemptId"], item["traceId"])
        ),
        "nextAction": (
            "Resolve every unknown or conflicting dispatched attempt "
            "before treating the modeled subtotal as complete."
            if partial
            else "Modeled usage is covered. An independent provider bill is still unavailable."
        ),
    }


def _mark_conflicting_delivery(
    attempts: dict[str, dict[str, Any]], event: dict[str, Any]
) -> None:
    """Exclude an attempt when one delivery ID carries conflicting end payloads."""
    trace_id = str(event.get("traceId") or "")
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    attempt_id = str(data.get("attemptId") or f"{trace_id}:{data.get('attempt', 1)}")
    item = attempts.get(_attempt_key(trace_id, attempt_id))
    if item is not None:
        item["status"] = "conflict"
        item["amount"] = None
        item["reason"] = "conflicting-event-id-payload"


def _attempt_key(trace_id: str, attempt_id: str) -> str:
    return f"{trace_id}\0{attempt_id}"


def _assessment_state(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {
            "status": "unknown",
            "amount": None,
            "currency": None,
            "reason": "usage-assessment-missing",
        }
    status = value.get("status")
    amount = value.get("amount")
    currency = value.get("currency")
    if (
        status in ("priced", "free")
        and isinstance(amount, str)
        and re.fullmatch(r"(?:0|[1-9]\d*)\.\d{12}", amount)
        and isinstance(currency, str)
    ):
        return {
            "status": status,
            "amount": amount,
            "currency": currency,
            "reason": value.get("reason"),
        }
    if status in ("priced", "free"):
        return {
            "status": "conflict",
            "amount": None,
            "currency": currency,
            "reason": "invalid-assessment-amount",
        }
    if status == "invalid":
        return {
            "status": "unknown",
            "amount": None,
            "currency": currency,
            "reason": value.get("reason") or "invalid-assessment",
        }
    return {
        "status": "unknown",
        "amount": None,
        "currency": currency,
        "reason": value.get("reason") or "usage-unavailable",
    }


def _apply_assessment(item: dict[str, Any], new: dict[str, Any]) -> None:
    old_status = item.get("status")
    if old_status in ("priced", "free") and new["status"] in ("priced", "free"):
        if item.get("amount") != new.get("amount") or item.get("currency") != new.get("currency"):
            item["status"] = "conflict"
            item["reason"] = "conflicting-attempt-assessments"
        return
    if old_status == "conflict":
        return
    if new["status"] in ("priced", "free"):
        item.update(new)
    elif old_status not in ("priced", "free"):
        item.update(new)


def _amount_units(value: str) -> int:
    whole, fraction = value.split(".", 1)
    return int(whole) * 1_000_000_000_000 + int(fraction)


def _format_units(value: int) -> str:
    whole, fraction = divmod(value, 1_000_000_000_000)
    return f"{whole}.{fraction:012d}"
