"""Shared F-COMP-03 per-article gap report tests."""

import json
from pathlib import Path
from typing import Any

import pytest

from gavio.cli import main
from gavio.interceptors.pii import (
    build_compliance_gap_report,
    compliance_gap_report_digest,
    verify_compliance_gap_report,
)
from gavio.platform_runtime import platform_profile_hash, platform_runtime_readiness

_ROOT = Path(__file__).resolve().parents[4]
_VECTOR = _ROOT / "test-vectors" / "compliance" / "gap-report.json"


def _read_vector() -> dict[str, Any]:
    return json.loads(_VECTOR.read_text())


def _build_report() -> dict[str, Any]:
    vector = _read_vector()
    return build_compliance_gap_report(
        generated_at=vector["generatedAt"],
        catalogue=vector["catalogue"],
        profile=vector["sourceProfile"],
    )


def test_shared_compliance_gap_report_vector_verifies_and_rebuilds() -> None:
    vector = _read_vector()
    report = _build_report()
    assert verify_compliance_gap_report(vector)
    assert verify_compliance_gap_report(report)
    assert compliance_gap_report_digest(vector) == vector["integrity"]["value"]
    assert report == vector
    assert len(report["articles"]) == 10
    assert {article["framework"] for article in report["articles"]} == {
        "DORA",
        "GDPR",
        "EU_AI_ACT",
        "NIS2",
    }
    assert any(article["externalEvidenceRequired"] for article in report["articles"])
    statuses = {
        artifact["status"]
        for article in report["articles"]
        for artifact in article["evidenceArtifacts"]
    }
    assert statuses == {
        "pass",
        "warn",
        "fail",
        "not_applicable",
        "not_reported",
    }
    assert "score" not in report
    assert "complianceScore" not in report


def test_compliance_gap_report_matches_schema_without_network_resolution() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    from referencing.jsonschema import DRAFT202012

    schema_paths = [
        _ROOT / "spec" / "ComplianceGapReport.schema.json",
        _ROOT / "spec" / "ComplianceControlCatalogue.schema.json",
        _ROOT / "spec" / "PlatformRuntimeProfile.schema.json",
    ]
    schemas = [json.loads(path.read_text()) for path in schema_paths]
    registry = referencing.Registry().with_resources(
        (
            schema["$id"],
            referencing.Resource.from_contents(schema, default_specification=DRAFT202012),
        )
        for schema in schemas
    )
    jsonschema.Draft202012Validator.check_schema(schemas[0])
    jsonschema.Draft202012Validator(schemas[0], registry=registry).validate(_read_vector())


def test_compliance_gap_report_rejects_tampering_and_source_inconsistency() -> None:
    report = _build_report()
    changed = json.loads(json.dumps(report))
    changed["articles"][0]["evidenceArtifacts"][0]["status"] = "not_reported"
    assert not verify_compliance_gap_report(changed)

    changed = json.loads(json.dumps(report))
    changed["catalogue"]["controls"][0]["controlDescription"] += " Tampered."
    assert not verify_compliance_gap_report(changed)

    changed = json.loads(json.dumps(report))
    changed["sourceProfile"]["profileId"] = "tampered-profile"
    assert not verify_compliance_gap_report(changed)

    changed = json.loads(json.dumps(report))
    changed["integrity"]["value"] = "0" * 64
    assert not verify_compliance_gap_report(changed)

    changed = json.loads(json.dumps(report))
    changed["score"] = 100
    assert not verify_compliance_gap_report(changed)


def test_compliance_gap_report_rejects_invalid_timestamp_and_duplicate_profile_controls() -> None:
    report = _read_vector()
    with pytest.raises(ValueError, match="generatedAt"):
        build_compliance_gap_report(
            generated_at="not-a-time",
            catalogue=report["catalogue"],
            profile=report["sourceProfile"],
        )

    profile = json.loads(json.dumps(report["sourceProfile"]))
    profile["controls"].append(json.loads(json.dumps(profile["controls"][0])))
    profile["readiness"] = platform_runtime_readiness(profile)
    profile["profileHash"] = platform_profile_hash(profile)
    with pytest.raises(ValueError, match="duplicate Platform Runtime Profile control ID"):
        build_compliance_gap_report(
            generated_at=report["generatedAt"], catalogue=report["catalogue"], profile=profile
        )

    profile = json.loads(json.dumps(report["sourceProfile"]))
    profile["controls"][0]["type"] = "unknown"
    profile["readiness"] = platform_runtime_readiness(profile)
    profile["profileHash"] = platform_profile_hash(profile)
    with pytest.raises(ValueError, match="unsupported Platform Runtime Profile control type"):
        build_compliance_gap_report(
            generated_at=report["generatedAt"], catalogue=report["catalogue"], profile=profile
        )


def test_compliance_gaps_cli_builds_and_verifies_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    vector = _read_vector()
    catalogue = tmp_path / "catalogue.json"
    profile = tmp_path / "profile.json"
    output = tmp_path / "gap-report.json"
    catalogue.write_text(json.dumps(vector["catalogue"]))
    profile.write_text(json.dumps(vector["sourceProfile"]))

    code = main(
        [
            "compliance",
            "gaps",
            "--catalogue",
            str(catalogue),
            "--profile",
            str(profile),
            "--generated-at",
            vector["generatedAt"],
            "--output",
            str(output),
        ]
    )
    assert code == 0
    assert json.loads(output.read_text()) == vector
    assert "ok compliance gap report 10 articles" in capsys.readouterr().out

    assert main(["compliance", "verify", str(output)]) == 0
    assert "ok compliance gap report 10 articles" in capsys.readouterr().out

    tampered = json.loads(output.read_text())
    tampered["articles"][0]["gaps"].clear()
    output.write_text(json.dumps(tampered))
    assert main(["compliance", "verify", str(output)]) == 1
    assert "invalid compliance gap report" in capsys.readouterr().err

    assert main(
        [
            "compliance",
            "gaps",
            "--catalogue",
            str(catalogue),
            "--profile",
            str(profile),
            "--output",
            str(catalogue),
        ]
    ) == 1
    assert "must not overwrite" in capsys.readouterr().err
