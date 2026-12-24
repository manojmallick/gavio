"""Shared F-COMP-01 catalogue verification vectors."""

import json
from pathlib import Path

import pytest

from gavio.interceptors.pii import (
    compliance_catalogue_digest,
    verify_compliance_catalogue,
)

_VECTOR = (
    Path(__file__).resolve().parents[4]
    / "test-vectors"
    / "compliance"
    / "control-catalogue.json"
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
