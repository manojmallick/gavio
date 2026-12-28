"""Shared DEV-01 event replay and attempt accounting vectors."""

from __future__ import annotations

import json
from pathlib import Path

from gavio.inspector.cost_reconciliation import build_cost_reconciliation_report

_VECTOR = (
    Path(__file__).resolve().parents[4] / "test-vectors/cost-governance/task-reconciliation.json"
)
_DATA = json.loads(_VECTOR.read_text(encoding="utf-8"))


def _assert_fields(report: dict, expected: dict) -> None:
    for key, value in expected.items():
        assert report[key] == value, key


def test_partial_task_keeps_unknown_dispatched_usage_visible() -> None:
    report = build_cost_reconciliation_report(_DATA["partialEvents"], _DATA["taskId"])
    _assert_fields(report, _DATA["expectedPartial"])
    assert report["attempts"][-1]["reason"] == "final-provider-usage-unavailable"
    priced = next(attempt for attempt in report["attempts"] if attempt["attemptId"] == "trace-r1:1")
    assert (
        priced["rateCardDigest"]
        == "sha256:0384e41711e35a526abe91c8b472857be6f13eb9b23c400b252bd4c0b4449944"
    )
    assert priced["requestedModel"] == "dev-model"
    assert priced["rateComponents"][0]["tokens"] == 1000


def test_late_usage_reconciles_once_and_event_replay_does_not_duplicate() -> None:
    final_events = _DATA["partialEvents"] + _DATA["lateEvents"] + _DATA["lateEvents"]
    report = build_cost_reconciliation_report(final_events, _DATA["taskId"])
    _assert_fields(report, _DATA["expectedFinal"])
    assert len(report["attempts"]) == 5


def test_different_event_ids_with_conflicting_final_amounts_are_flagged() -> None:
    conflict = {
            "eventId": "r6-a5-conflict",
        "traceId": "trace-r6",
        "type": "provider.call.end",
        "seq": 5,
        "data": {
            "status": "ok",
            "attempt": 1,
            "attemptId": "trace-r6:1",
            "gavioCostAssessment": {
                "status": "priced",
                "model": "dev-model",
                "currency": "USD",
                "amount": "0.000281000000",
            },
        },
    }
    report = build_cost_reconciliation_report(
        _DATA["partialEvents"] + _DATA["lateEvents"] + [conflict], _DATA["taskId"]
    )
    assert report["coverage"] == "partial"
    assert report["conflictingAttempts"] == 1
    assert report["knownModeledSubtotalUsd"] == "0.009460000000"


def test_same_event_id_with_conflicting_final_amount_is_flagged() -> None:
    conflict = {
        "eventId": "r6-a5-late",
        "traceId": "trace-r6",
        "type": "provider.call.end",
        "seq": 5,
        "data": {
            "status": "ok",
            "attempt": 1,
            "attemptId": "trace-r6:1",
            "gavioCostAssessment": {
                "status": "priced",
                "model": "dev-model",
                "currency": "USD",
                "amount": "0.000281000000",
            },
        },
    }
    report = build_cost_reconciliation_report(
        _DATA["partialEvents"] + _DATA["lateEvents"] + [conflict], _DATA["taskId"]
    )
    assert report["coverage"] == "partial"
    assert report["conflictingAttempts"] == 1
    assert report["knownModeledSubtotalUsd"] == "0.009460000000"
    attempt = next(item for item in report["attempts"] if item["attemptId"] == "trace-r6:1")
    assert attempt["reason"] == "conflicting-event-id-payload"


def test_same_event_id_with_conflicting_provider_start_is_flagged() -> None:
    events = [
        {"eventId": "s", "traceId": "t", "type": "trace.start", "data": {"rootRunId": "task"}},
        {
            "eventId": "p-start",
            "traceId": "t",
            "type": "provider.call.start",
            "data": {"attempt": 1, "attemptId": "t:1", "provider": "mock", "model": "dev"},
        },
        {
            "eventId": "p-start",
            "traceId": "t",
            "type": "provider.call.start",
            "data": {"attempt": 2, "attemptId": "t:2", "provider": "backup", "model": "dev"},
        },
        {
            "eventId": "p-end",
            "traceId": "t",
            "type": "provider.call.end",
            "data": {
                "status": "ok",
                "attempt": 1,
                "attemptId": "t:1",
                "gavioCostAssessment": {
                    "status": "priced",
                    "model": "dev",
                    "currency": "USD",
                    "amount": "0.001000000000",
                },
            },
        },
    ]
    report = build_cost_reconciliation_report(events, "task")
    assert report["conflictingAttempts"] == 1
    assert report["knownModeledSubtotalByCurrency"] == {}
    assert report["attempts"][0]["reason"] == "conflicting-event-id-payload"


def test_attempt_ids_are_scoped_to_their_trace() -> None:
    events = []
    for trace_id, amount in (("trace-a", "0.001000000000"), ("trace-b", "0.002000000000")):
        events.extend(
            [
                {
                    "eventId": f"{trace_id}:start",
                    "traceId": trace_id,
                    "type": "trace.start",
                    "data": {"rootRunId": "task"},
                },
                {
                    "eventId": f"{trace_id}:call-start",
                    "traceId": trace_id,
                    "type": "provider.call.start",
                    "data": {
                        "attempt": 1,
                        "attemptId": "shared-attempt-id",
                        "provider": "mock",
                        "model": "dev",
                    },
                },
                {
                    "eventId": f"{trace_id}:call-end",
                    "traceId": trace_id,
                    "type": "provider.call.end",
                    "data": {
                        "status": "ok",
                        "attempt": 1,
                        "attemptId": "shared-attempt-id",
                        "gavioCostAssessment": {
                            "status": "priced",
                            "model": "dev",
                            "currency": "USD",
                            "amount": amount,
                        },
                    },
                },
            ]
        )

    report = build_cost_reconciliation_report(events, "task")
    assert report["providerAttempts"] == 2
    assert report["knownModeledSubtotalUsd"] == "0.003000000000"
    assert {attempt["traceId"] for attempt in report["attempts"]} == {"trace-a", "trace-b"}


def test_blocked_trace_with_provider_dispatch_is_not_counted_as_pre_dispatch_denial() -> None:
    events = [
        {
            "eventId": "s",
            "traceId": "t",
            "type": "trace.start",
            "seq": 0,
            "data": {"rootRunId": "task"},
        },
        {
            "eventId": "p-start",
            "traceId": "t",
            "type": "provider.call.start",
            "seq": 1,
            "data": {"attempt": 1, "attemptId": "t:1", "provider": "mock", "model": "dev"},
        },
        {
            "eventId": "p-end",
            "traceId": "t",
            "type": "provider.call.end",
            "seq": 2,
            "data": {
                "status": "ok",
                "attempt": 1,
                "attemptId": "t:1",
                "gavioCostAssessment": {
                    "status": "priced",
                    "model": "dev",
                    "currency": "USD",
                    "amount": "0.000000000001",
                },
            },
        },
        {
            "eventId": "t-end",
            "traceId": "t",
            "type": "trace.end",
            "seq": 3,
            "data": {"rootRunId": "task", "status": "blocked"},
        },
    ]
    report = build_cost_reconciliation_report(events, "task")
    assert report["deniedBeforeDispatch"] == 0
    assert report["evidenceScope"] == "supplied-event-window"
