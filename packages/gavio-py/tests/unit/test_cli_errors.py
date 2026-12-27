"""CLI error handling: --since parsing, unknown cost dimensions, unsafe inspector bind."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from gavio.cli import main as cli_main
from gavio.inspector.analytics import _parse_since, build_cost_report


def _summary(minutes_ago: float) -> dict:
    when = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    return {
        "traceId": f"t{minutes_ago}",
        "wallTimeUtc": when.isoformat(),
        "agentId": "demo",
        "costUsd": 0.01,
        "latencyMs": 5,
        "status": "ok",
    }


@pytest.fixture
def audit(tmp_path: Path) -> Path:
    path = tmp_path / "audit.jsonl"
    path.write_text("\n".join(json.dumps(_summary(m)) for m in (5, 120)) + "\n", encoding="utf-8")
    return path


def test_since_accepts_zone_less_and_z_timestamps() -> None:
    assert _parse_since("2026-10-01T00:00:00").tzinfo is not None
    assert _parse_since("2026-10-01T00:00:00Z") == datetime(2026, 10, 1, tzinfo=timezone.utc)
    assert _parse_since("2026-10-01T02:00:00+02:00") == datetime(2026, 10, 1, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("text", "seconds"), [("30m", 1800), ("1h", 3600), ("7d", 604800), ("2w", 1209600)]
)
def test_since_accepts_relative_durations(text: str, seconds: int) -> None:
    delta = datetime.now(timezone.utc) - _parse_since(text)
    assert abs(delta.total_seconds() - seconds) < 5


@pytest.mark.parametrize("bad", ["bogus", "", "1x", "-1h", "yesterday"])
def test_since_rejects_garbage_with_a_clear_message(bad: str) -> None:
    with pytest.raises(ValueError, match="ISO 8601 timestamp"):
        _parse_since(bad)


def test_relative_since_filters_records() -> None:
    summaries = [_summary(5), _summary(120)]
    assert build_cost_report(summaries, since="1h")["total"]["requests"] == 1
    assert build_cost_report(summaries, since="3h")["total"]["requests"] == 2


def test_cost_report_cli_since_without_zone_does_not_crash(
    audit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli_main(["cost", "report", "--audit", str(audit), "--since", "2000-01-01T00:00:00"])
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["total"]["requests"] == 2


def test_cost_report_cli_bad_since_is_one_line_error(
    audit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli_main(["cost", "report", "--audit", str(audit), "--since", "soon"])
    err = capsys.readouterr().err
    assert rc == 1
    assert err.startswith("gavio cost report: since must be")
    assert "Traceback" not in err


def test_cost_report_warns_when_dimension_is_missing(
    audit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli_main(["cost", "report", "--audit", str(audit), "--group-by", "tenant"])
    captured = capsys.readouterr()
    assert rc == 0
    assert "warning" in captured.err
    assert "none of the 2 records carry a 'tenant' value" in captured.err
    assert list(json.loads(captured.out)["groups"]) == ["unknown"]


def test_cost_report_warns_for_partial_group_coverage_without_values_or_ids(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    audit = tmp_path / "partial.jsonl"
    records = [
        _summary(5) | {"traceId": "trace-acme", "tenant": "acme"},
        _summary(120),
        _summary(240) | {"tenant": ""},
        _summary(360) | {"traceId": "trace-literal-unknown", "tenant": "unknown"},
    ]
    audit.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")

    rc = cli_main(["cost", "report", "--audit", str(audit), "--group-by", "tenant"])
    captured = capsys.readouterr()
    report = json.loads(captured.out)

    assert rc == 0
    assert "2 of 4 records (50.0%) lack a 'tenant' value" in captured.err
    assert "trace-acme" not in captured.err
    assert "acme" not in captured.err
    assert "trace-literal-unknown" not in captured.err
    assert report["total"]["requests"] == 4
    assert list(report["groups"]) == ["acme", "unknown"]
    assert report["groups"]["unknown"]["requests"] == 3


def test_cost_report_treats_literal_unknown_as_present(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    audit = tmp_path / "literal-unknown.jsonl"
    record = _summary(5) | {"tenant": "unknown"}
    audit.write_text(json.dumps(record) + "\n", encoding="utf-8")

    rc = cli_main(["cost", "report", "--audit", str(audit), "--group-by", "tenant"])
    captured = capsys.readouterr()

    assert rc == 0
    assert captured.err == ""
    assert list(json.loads(captured.out)["groups"]) == ["unknown"]


def test_cost_report_does_not_warn_for_empty_input(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    audit = tmp_path / "empty.jsonl"
    audit.write_text("", encoding="utf-8")

    rc = cli_main(["cost", "report", "--audit", str(audit), "--group-by", "tenant"])
    captured = capsys.readouterr()

    assert rc == 0
    assert captured.err == ""
    report = json.loads(captured.out)
    assert report["total"]["requests"] == 0
    assert report["groups"] == {}


def test_cost_report_warning_coverage_uses_since_filtered_records(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    audit = tmp_path / "since-partial.jsonl"
    recent_missing = _summary(5)
    old_complete = _summary(120) | {"tenant": "acme"}
    audit.write_text(
        "\n".join(json.dumps(record) for record in (recent_missing, old_complete)) + "\n",
        encoding="utf-8",
    )

    rc = cli_main(
        ["cost", "report", "--audit", str(audit), "--group-by", "tenant", "--since", "1h"]
    )
    captured = capsys.readouterr()

    assert rc == 0
    assert "none of the 1 records carry a 'tenant' value" in captured.err
    assert json.loads(captured.out)["total"]["requests"] == 1

    recent_complete = _summary(5) | {"tenant": "acme"}
    old_missing = _summary(120)
    audit.write_text(
        "\n".join(json.dumps(record) for record in (recent_complete, old_missing)) + "\n",
        encoding="utf-8",
    )
    rc = cli_main(
        ["cost", "report", "--audit", str(audit), "--group-by", "tenant", "--since", "1h"]
    )
    captured = capsys.readouterr()

    assert rc == 0
    assert captured.err == ""
    assert json.loads(captured.out)["total"]["requests"] == 1


def test_cost_report_since_keeps_existing_scoped_budget_accounting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    audit = tmp_path / "scoped-budget.jsonl"
    records = [
        _summary(5) | {"provider": "mock", "tenant": "acme"},
        _summary(120) | {"provider": "mock", "tenant": "acme"},
    ]
    audit.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")
    policies = tmp_path / "policies.json"
    policies.write_text(
        json.dumps(
            {
                "policies": [
                    {
                        "id": "tenant-acme",
                        "scopeType": "tenant",
                        "scopeValue": "acme",
                        "window": "total",
                        "limitUsd": 1.0,
                        "hardLimitAction": "block",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    rc = cli_main(
        [
            "cost",
            "report",
            "--audit",
            str(audit),
            "--group-by",
            "provider",
            "--since",
            "1h",
            "--budget-policy",
            str(policies),
        ]
    )
    captured = capsys.readouterr()
    report = json.loads(captured.out)

    assert rc == 0
    assert report["total"]["requests"] == 1
    assert report["budgets"][0]["currentSpendUsd"] == 0.02


def test_cost_report_does_not_warn_for_a_present_dimension(
    audit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli_main(["cost", "report", "--audit", str(audit), "--group-by", "agent_id"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.err == ""
    assert list(json.loads(captured.out)["groups"]) == ["demo"]


def test_inspect_non_loopback_bind_without_token_is_one_line_error(
    audit: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli_main(["inspect", "--store", str(audit), "--bind", "0.0.0.0", "--port", "0"])
    err = capsys.readouterr().err
    assert rc == 1
    assert err.startswith("gavio inspect: inspector bind '0.0.0.0' is not loopback")
    assert "Traceback" not in err
