from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import jsonschema

from gavio.cli import main as cli_main
from gavio.exporters.jsonl import JsonlRuntimeExporter
from gavio.inspector.cost_attribution import build_cost_attribution_report

_SCHEMA = json.loads(
    (Path(__file__).resolve().parents[4] / "spec/CostAttributionReport.schema.json").read_text(
        encoding="utf-8"
    )
)
_VECTOR = json.loads(
    (
        Path(__file__).resolve().parents[4]
        / "test-vectors/cost-governance/cost-attribution.json"
    ).read_text(encoding="utf-8")
)


def _event(event_id: str, trace_id: str, type_: str, seq: int, data: dict) -> dict:
    return {
        "schemaVersion": "1.0",
        "eventId": event_id,
        "traceId": trace_id,
        "type": type_,
        "tNs": seq + 1,
        "seq": seq,
        "data": data,
    }


def _trace(
    trace_id: str,
    dimensions: dict | None,
    attempts: list[dict],
    *,
    status: str = "ok",
    cache_hit: bool = False,
    wall_time: str = "2026-12-27T00:00:00+00:00",
) -> list[dict]:
    start_data = {
        "rootRunId": trace_id,
        "provider": "mock",
        "model": "dev-model",
        "agentId": "demo-agent",
        "sessionId": "demo-session",
        "wallTimeUtc": wall_time,
    }
    if dimensions is not None:
        start_data["costDimensions"] = dimensions
    events = [_event(f"{trace_id}:start", trace_id, "trace.start", 0, start_data)]
    seq = 1
    for index, attempt in enumerate(attempts, 1):
        attempt_id = f"{trace_id}:{index}"
        events.append(
            _event(
                f"{trace_id}:attempt:{index}:start",
                trace_id,
                "provider.call.start",
                seq,
                {
                    "provider": attempt.get("provider", "mock"),
                    "model": attempt.get("model", "dev-model"),
                    "attempt": index,
                    "attemptId": attempt_id,
                },
            )
        )
        seq += 1
        assessment = {
            "status": attempt.get("status", "priced"),
            "model": attempt.get("model", "dev-model"),
            "currency": attempt.get("currency", "USD"),
            "amount": attempt.get("amount"),
        }
        if attempt.get("status", "priced") == "priced":
            assessment["amountUsd"] = attempt["amount"]
        else:
            assessment["reason"] = attempt.get("reason", "final-provider-usage-unavailable")
        events.append(
            _event(
                f"{trace_id}:attempt:{index}:end",
                trace_id,
                "provider.call.end",
                seq,
                {
                    "durationUs": 100,
                    "status": "ok",
                    "attempt": index,
                    "attemptId": attempt_id,
                    "gavioCostAssessment": assessment,
                },
            )
        )
        seq += 1
    events.append(
        _event(
            f"{trace_id}:end",
            trace_id,
            "trace.end",
            seq,
            {
                "status": status,
                "latencyMs": 1,
                "interceptorsFired": ["audit"],
                "cacheHit": cache_hit,
            },
        )
    )
    return events


def _write_events(path: Path, events: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8")


def test_complete_tenants_have_exact_grouped_subtotals_and_valid_schema() -> None:
    events = _trace("trace-alpha", {"tenant": "alpha"}, [{"amount": "0.001000000000"}])
    events += _trace("trace-beta", {"tenant": "beta"}, [{"amount": "0.002000000000"}])

    report = build_cost_attribution_report(events, "tenant")

    jsonschema.Draft202012Validator.check_schema(_SCHEMA)
    jsonschema.Draft202012Validator(_SCHEMA).validate(report)
    assert report["schemaVersion"] == "gavio.cost-attribution.v1"
    assert report["coverage"] == "complete"
    assert report["knownModeledSubtotalByCurrency"] == {"USD": "0.003000000000"}
    assert report["attributedKnownSubtotalByCurrency"] == {"USD": "0.003000000000"}
    assert report["unassignedKnownSubtotalByCurrency"] == {}
    grouped_amounts = [
        (group["value"], group["knownModeledSubtotalByCurrency"]) for group in report["groups"]
    ]
    assert grouped_amounts == [
        ("alpha", {"USD": "0.001000000000"}),
        ("beta", {"USD": "0.002000000000"}),
    ]


def test_shared_attempt_level_provider_fallback_vector() -> None:
    report = build_cost_attribution_report(_VECTOR["events"], _VECTOR["groupBy"])
    expected = _VECTOR["expected"]
    for key in (
        "coverage",
        "requestCount",
        "requestsWithGroupValue",
        "requestsWithoutGroupValue",
        "attemptsWithGroupValue",
        "attemptsWithoutGroupValue",
        "providerAttempts",
        "retries",
        "knownModeledSubtotalByCurrency",
        "attributedKnownSubtotalByCurrency",
        "unassignedKnownSubtotalByCurrency",
    ):
        assert report[key] == expected[key], key
    assert [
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
    ] == expected["groups"]
    assert report["attempts"] == expected["attempts"]


def test_missing_cost_unknown_and_replay_stay_distinct() -> None:
    alpha = _trace("trace-alpha", {"tenant": "alpha"}, [{"amount": "0.001000000000"}])
    beta = _trace("trace-beta", {"tenant": "beta"}, [{"amount": "0.002000000000"}])
    missing = _trace("trace-missing", None, [{"amount": "0.003000000000"}])
    unknown = _trace(
        "trace-unknown-price",
        {"tenant": "alpha"},
        [{"status": "unknown", "amount": None}],
    )
    replay = copy.deepcopy(beta[2])

    report = build_cost_attribution_report(alpha + beta + missing + unknown + [replay], "tenant")

    groups = {group["value"]: group for group in report["groups"]}
    assert report["knownModeledSubtotalByCurrency"] == {"USD": "0.006000000000"}
    assert report["attributedKnownSubtotalByCurrency"] == {"USD": "0.003000000000"}
    assert report["unassignedKnownSubtotalByCurrency"] == {"USD": "0.003000000000"}
    assert report["requestsWithGroupValue"] == 3
    assert report["requestsWithoutGroupValue"] == 1
    assert report["unknownDispatchedAttempts"] == 1
    assert report["replayedEventDeliveries"] == 1
    assert report["coverage"] == "partial"
    assert groups["alpha"]["unknownDispatchedAttempts"] == 1
    assert groups[None]["knownModeledSubtotalByCurrency"] == {"USD": "0.003000000000"}


def test_billed_retry_counts_once_and_conflicting_replay_is_excluded() -> None:
    retry_events = _trace(
        "trace-retry",
        {"tenant": "beta"},
        [{"amount": "0.002000000000"}, {"amount": "0.000500000000"}],
    )
    replay_events = retry_events + [copy.deepcopy(retry_events[2])]
    retry_report = build_cost_attribution_report(replay_events, "tenant")
    assert retry_report["providerAttempts"] == 2
    assert retry_report["retries"] == 1
    assert retry_report["replayedEventDeliveries"] == 1
    assert retry_report["knownModeledSubtotalUsd"] == "0.002500000000"

    conflict = copy.deepcopy(retry_events[2])
    conflict["data"]["gavioCostAssessment"]["amount"] = "0.002100000000"
    conflict["data"]["gavioCostAssessment"]["amountUsd"] = "0.002100000000"
    conflict_report = build_cost_attribution_report(retry_events[:3] + [conflict], "tenant")
    assert conflict_report["conflictingEventIds"] == 1
    assert conflict_report["conflictingAttempts"] == 1
    assert conflict_report["knownModeledSubtotalByCurrency"] == {}
    assert conflict_report["coverage"] == "partial"
    assert conflict_report["attempts"][0]["reason"] == "conflicting-event-id-payload"


def test_missing_literal_unknown_and_malformed_dimension_do_not_collide() -> None:
    missing = _trace("trace-missing", None, [{"amount": "0.001000000000"}])
    literal = _trace("trace-literal", {"tenant": "unknown"}, [{"amount": "0.002000000000"}])
    malformed = _trace("trace-malformed", {"tenant": 42}, [{"amount": "0.003000000000"}])
    explicit_null = _trace("trace-null", {"tenant": None}, [{"amount": "0.004000000000"}])
    blank = _trace("trace-blank", {"tenant": "  "}, [{"amount": "0.005000000000"}])

    report = build_cost_attribution_report(
        missing + literal + malformed + explicit_null + blank, "tenant"
    )

    groups = {group["value"]: group for group in report["groups"]}
    assert set(groups) == {None, "unknown"}
    assert report["requestsWithoutGroupValue"] == 4
    assert report["malformedDimensionValues"] == 2
    assert report["knownModeledSubtotalByCurrency"] == {"USD": "0.015000000000"}
    assert groups[None]["knownModeledSubtotalByCurrency"] == {"USD": "0.013000000000"}
    assert groups["unknown"]["knownModeledSubtotalByCurrency"] == {"USD": "0.002000000000"}


def test_jsonl_export_survives_process_restart_and_cli_keeps_input_unchanged(
    tmp_path: Path,
) -> None:
    path = tmp_path / "runtime-events.jsonl"
    events = _trace("trace-alpha", {"tenant": "alpha"}, [{"amount": "0.001000000000"}])
    events += _trace("trace-beta", {"tenant": "beta"}, [{"amount": "0.002000000000"}])
    exporter = JsonlRuntimeExporter(path)
    for event in events:
        exporter.export_event(event)
    exporter.flush()
    original_bytes = path.read_bytes()

    package_root = Path(__file__).resolve().parents[2]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        value for value in (str(package_root), environment.get("PYTHONPATH", "")) if value
    )
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from gavio.cli import main; raise SystemExit(main(["
            "'cost', 'report', '--events', sys.argv[1], '--group-by', 'tenant']))",
            str(path),
        ],
        capture_output=True,
        text=True,
        env=environment,
        check=False,
    )

    assert child.returncode == 0, child.stderr
    report = json.loads(child.stdout)
    jsonschema.Draft202012Validator(_SCHEMA).validate(report)
    assert report["knownModeledSubtotalByCurrency"] == {"USD": "0.003000000000"}
    assert path.read_bytes() == original_bytes
    assert "alpha" not in child.stderr


def test_cli_reads_persisted_runtime_events_and_keeps_stdout_machine_readable(
    tmp_path: Path, capsys
) -> None:
    path = tmp_path / "runtime-events.jsonl"
    events = _trace("trace-alpha", {"tenant": "alpha"}, [{"amount": "0.001000000000"}])
    events += _trace("trace-missing", None, [{"amount": "0.003000000000"}])
    _write_events(path, events)

    code = cli_main(["cost", "report", "--events", str(path), "--group-by", "tenant"])

    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert code == 0
    assert report["schemaVersion"] == "gavio.cost-attribution.v1"
    assert report["knownModeledSubtotalUsd"] == "0.004000000000"
    assert (
        "1 of 2 request records and 1 of 2 dispatched attempts lack a valid 'tenant' value"
        in captured.err
    )
    assert "alpha" not in captured.err


def test_cli_since_filters_whole_traces_by_start_time(tmp_path: Path, capsys) -> None:
    path = tmp_path / "runtime-events.jsonl"
    old = _trace(
        "trace-old",
        {"tenant": "old"},
        [{"amount": "0.001000000000"}],
        wall_time="2026-01-01T00:00:00+00:00",
    )
    recent = _trace("trace-recent", {"tenant": "recent"}, [{"amount": "0.002000000000"}])
    _write_events(path, old + recent)

    code = cli_main(
        [
            "cost",
            "report",
            "--events",
            str(path),
            "--group-by",
            "tenant",
            "--since",
            "2026-12-01T00:00:00Z",
        ]
    )

    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert code == 0
    assert report["requestCount"] == 1
    assert report["knownModeledSubtotalUsd"] == "0.002000000000"
    assert "old" not in captured.out


def test_feature_and_pseudonymous_user_dimensions_are_supported() -> None:
    events = _trace(
        "trace-labeled",
        {"tenant": "alpha", "feature": "support-chat", "user": "user-7f2a"},
        [{"amount": "0.001000000000"}],
    )
    feature_report = build_cost_attribution_report(events, "feature")
    user_report = build_cost_attribution_report(events, "user")

    assert feature_report["groups"][0]["value"] == "support-chat"
    assert user_report["groups"][0]["value"] == "user-7f2a"


def test_provider_and_model_costs_follow_each_dispatched_attempt() -> None:
    events = _trace(
        "trace-fallback",
        {"tenant": "alpha"},
        [
            {"amount": "0.001000000000", "provider": "primary", "model": "large"},
            {"amount": "0.002000000000", "provider": "backup", "model": "small"},
        ],
    )

    by_provider = build_cost_attribution_report(events, "provider")
    by_model = build_cost_attribution_report(events, "model")
    provider_groups = {group["value"]: group for group in by_provider["groups"]}
    model_groups = {group["value"]: group for group in by_model["groups"]}

    assert provider_groups["primary"]["knownModeledSubtotalByCurrency"] == {
        "USD": "0.001000000000"
    }
    assert provider_groups["backup"]["knownModeledSubtotalByCurrency"] == {
        "USD": "0.002000000000"
    }
    assert provider_groups["backup"]["retries"] == 1
    assert model_groups["large"]["knownModeledSubtotalByCurrency"] == {
        "USD": "0.001000000000"
    }
    assert model_groups["small"]["knownModeledSubtotalByCurrency"] == {
        "USD": "0.002000000000"
    }
    assert by_provider["requestCount"] == 1
    assert by_provider["requestsWithGroupValue"] == 1
    assert by_provider["attemptsWithGroupValue"] == 2
    assert by_provider["attemptsWithoutGroupValue"] == 0


def test_middleware_chain_uses_trace_end_interceptor_names() -> None:
    events = _trace("trace-chain", {"tenant": "alpha"}, [{"amount": "0.001000000000"}])
    report = build_cost_attribution_report(events, "middleware_chain")

    assert report["groups"][0]["value"] == "audit"
    assert report["groups"][0]["knownModeledSubtotalByCurrency"] == {
        "USD": "0.001000000000"
    }


def test_conflicting_provider_start_id_excludes_affected_attempt() -> None:
    events = _trace("trace-start-conflict", {"tenant": "alpha"}, [{"amount": "0.001000000000"}])
    conflict = copy.deepcopy(events[1])
    conflict["data"]["attemptId"] = "different-attempt"
    report = build_cost_attribution_report(events[:2] + [conflict] + events[2:], "tenant")

    assert report["conflictingEventIds"] == 1
    assert report["conflictingAttempts"] == 1
    assert report["knownModeledSubtotalByCurrency"] == {}
    assert report["attempts"][0]["status"] == "conflict"


def test_malformed_dimension_container_is_partial() -> None:
    events = _trace(
        "trace-malformed-container",
        {"tenant": "alpha"},
        [{"amount": "0.001000000000"}],
    )
    events[0]["data"]["costDimensions"] = "alpha"
    report = build_cost_attribution_report(events, "tenant")

    assert report["malformedDimensionValues"] == 1
    assert report["attemptsWithoutGroupValue"] == 1
    assert report["coverage"] == "partial"


def test_pre_dispatch_refusals_and_cache_hits_do_not_become_attempts() -> None:
    events = _trace("trace-denied", {"tenant": "alpha"}, [], status="blocked")
    events += _trace("trace-cache", {"tenant": "beta"}, [], cache_hit=True)
    report = build_cost_attribution_report(events, "tenant")
    groups = {group["value"]: group for group in report["groups"]}

    assert report["providerAttempts"] == 0
    assert report["deniedBeforeDispatch"] == 1
    assert report["localCacheHits"] == 1
    assert groups["alpha"]["deniedBeforeDispatch"] == 1
    assert groups["beta"]["localCacheHits"] == 1


def test_cli_rejects_unavailable_budget_options_for_event_reports(tmp_path: Path, capsys) -> None:
    path = tmp_path / "empty.jsonl"
    path.write_text("", encoding="utf-8")
    code = cli_main(
        [
            "cost",
            "report",
            "--events",
            str(path),
            "--group-by",
            "tenant",
            "--budget-policy",
            str(tmp_path / "policy.json"),
        ]
    )
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert "budget policies are not supported with --events" in captured.err


def test_unsupported_group_dimension_is_rejected() -> None:
    import pytest

    with pytest.raises(ValueError, match="group_by must be one of"):
        build_cost_attribution_report([], "subject_id")
