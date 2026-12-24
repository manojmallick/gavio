"""Shared F-COMP-01 catalogue and F-COMP-02 export verification vectors."""

import json
from pathlib import Path
from typing import Any

import pytest

from gavio.cli import main
from gavio.interceptors.pii import (
    build_compliance_evidence_export,
    compliance_catalogue_digest,
    compliance_evidence_export_digest,
    verify_compliance_catalogue,
    verify_compliance_evidence_export,
)

_ROOT = Path(__file__).resolve().parents[4]
_VECTOR = _ROOT / "test-vectors" / "compliance" / "control-catalogue.json"
_EXPORT_VECTOR = _ROOT / "test-vectors" / "compliance" / "evidence-export.json"
_TRUST_VECTOR = _ROOT / "test-vectors" / "trust" / "residency-period-report.json"


def _build_export() -> dict[str, Any]:
    catalogue = json.loads(_VECTOR.read_text())
    source_trust_bundle = json.loads(_TRUST_VECTOR.read_text())
    period = source_trust_bundle["evidence"]["residencyPeriod"]
    return build_compliance_evidence_export(
        framework="GDPR",
        period_start=period["periodStart"],
        period_end=period["periodEnd"],
        generated_at="2026-07-13T00:00:00Z",
        catalogue=catalogue,
        source_trust_bundle=source_trust_bundle,
    )


def test_shared_compliance_catalogue_vector_verifies() -> None:
    catalogue = json.loads(_VECTOR.read_text())
    assert verify_compliance_catalogue(catalogue)
    assert compliance_catalogue_digest(catalogue) == catalogue["integrity"]["value"]


def test_shared_compliance_catalogue_matches_json_schema() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema_path = _VECTOR.parents[2] / "spec" / "ComplianceControlCatalogue.schema.json"
    schema = json.loads(schema_path.read_text())
    catalogue = json.loads(_VECTOR.read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(catalogue, schema)


def test_compliance_catalogue_rejects_tampering_and_invalid_shape() -> None:
    catalogue = json.loads(_VECTOR.read_text())
    catalogue["controls"][0]["controlDescription"] += " Tampered."
    assert not verify_compliance_catalogue(catalogue)

    catalogue = json.loads(_VECTOR.read_text())
    catalogue["controls"].pop()
    assert not verify_compliance_catalogue(catalogue)

    catalogue = json.loads(_VECTOR.read_text())
    catalogue["unexpected"] = True
    assert not verify_compliance_catalogue(catalogue)


def test_shared_compliance_evidence_export_vector_verifies() -> None:
    export = json.loads(_EXPORT_VECTOR.read_text())
    assert verify_compliance_evidence_export(export)
    assert compliance_evidence_export_digest(export) == export["integrity"]["value"]
    assert export["catalogue"]["integrity"]["value"] == compliance_catalogue_digest(
        export["catalogue"]
    )
    assert len(export["controls"]) == 4


def test_compliance_evidence_export_matches_schema_without_network_resolution() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    from referencing.jsonschema import DRAFT202012

    schema_paths = [
        _ROOT / "spec" / "ComplianceEvidenceExport.schema.json",
        _ROOT / "spec" / "ComplianceControlCatalogue.schema.json",
        _ROOT / "spec" / "ProductionTrustBundle.schema.json",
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
    jsonschema.Draft202012Validator(schemas[0], registry=registry).validate(
        json.loads(_EXPORT_VECTOR.read_text())
    )


def test_compliance_evidence_export_rejects_mutated_or_inconsistent_sources() -> None:
    export = _build_export()
    assert verify_compliance_evidence_export(export)

    changed = json.loads(json.dumps(export))
    changed["controls"][0]["controlDescription"] += " Tampered."
    assert not verify_compliance_evidence_export(changed)

    changed = json.loads(json.dumps(export))
    changed["framework"] = "DORA"
    assert not verify_compliance_evidence_export(changed)

    changed = json.loads(json.dumps(export))
    changed["periodEnd"] = "2026-07-14T00:00:00Z"
    assert not verify_compliance_evidence_export(changed)

    changed = json.loads(json.dumps(export))
    changed["integrity"]["value"] = "0" * 64
    assert not verify_compliance_evidence_export(changed)


def test_compliance_evidence_export_rejects_bad_period_and_source_inputs() -> None:
    catalogue = json.loads(_VECTOR.read_text())
    trust = json.loads(_TRUST_VECTOR.read_text())
    period = trust["evidence"]["residencyPeriod"]
    with pytest.raises(ValueError, match="exactly match"):
        build_compliance_evidence_export(
            framework="GDPR",
            period_start=period["periodStart"],
            period_end="2026-07-14T00:00:00Z",
            generated_at="2026-07-13T00:00:00Z",
            catalogue=catalogue,
            source_trust_bundle=trust,
        )

    with pytest.raises(ValueError, match="catalogue failed verification"):
        build_compliance_evidence_export(
            framework="GDPR",
            period_start=period["periodStart"],
            period_end=period["periodEnd"],
            generated_at="2026-07-13T00:00:00Z",
            catalogue={**catalogue, "title": "Tampered"},
            source_trust_bundle=trust,
        )


def test_compliance_cli_export_and_verify(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "export.json"
    period = json.loads(_TRUST_VECTOR.read_text())["evidence"]["residencyPeriod"]
    code = main(
        [
            "compliance",
            "export",
            "--framework",
            "GDPR",
            "--period",
            f"{period['periodStart']}/{period['periodEnd']}",
            "--catalogue",
            str(_VECTOR),
            "--trust-bundle",
            str(_TRUST_VECTOR),
            "--generated-at",
            "2026-07-13T00:00:00Z",
            "--output",
            str(output),
        ]
    )
    assert code == 0
    assert verify_compliance_evidence_export(json.loads(output.read_text()))
    assert "ok GDPR" in capsys.readouterr().out

    assert main(["compliance", "verify", str(output)]) == 0
    assert "ok GDPR" in capsys.readouterr().out

    data = json.loads(output.read_text())
    data["framework"] = "DORA"
    output.write_text(json.dumps(data))
    assert main(["compliance", "verify", str(output)]) == 1
    assert "invalid evidence export" in capsys.readouterr().err
