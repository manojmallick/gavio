"""Shared F-COMP-04 DORA provider register and runtime route evidence tests."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from gavio.cli import main
from gavio.interceptors.pii import (
    build_dora_provider_register,
    build_dora_provider_register_export,
    dora_provider_register_digest,
    dora_provider_register_export_digest,
    verify_dora_provider_register,
    verify_dora_provider_register_export,
)

_ROOT = Path(__file__).resolve().parents[4]
_REGISTER = _ROOT / "test-vectors" / "compliance" / "provider-register.json"
_EVENTS = _ROOT / "test-vectors" / "compliance" / "provider-call-events.jsonl"
_EXPORT = _ROOT / "test-vectors" / "compliance" / "provider-register-export.json"


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_events(path: Path = _EVENTS) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _build_export() -> dict[str, Any]:
    expected = _read_json(_EXPORT)
    return build_dora_provider_register_export(
        generated_at=expected["generatedAt"],
        provider_register=_read_json(_REGISTER),
        events=_read_events(),
    )


def test_shared_register_and_export_vectors_verify_and_rebuild() -> None:
    register = _read_json(_REGISTER)
    expected = _read_json(_EXPORT)
    export = _build_export()
    assert verify_dora_provider_register(register)
    assert dora_provider_register_digest(register) == register["integrity"]["value"]
    assert verify_dora_provider_register_export(expected)
    assert verify_dora_provider_register_export(export)
    assert dora_provider_register_export_digest(expected) == expected["integrity"]["value"]
    assert export == expected
    assert [provider["providerKey"] for provider in export["providers"]] == [
        "orionai",
        "northstarcloud",
    ]
    assert "unusedlabs" not in json.dumps(export)
    assert [route["attempt"] for route in export["routeEvidence"]] == [1, 2, 1]
    assert export["routeEvidence"][1]["model"] == "northstar-final-model"
    assert export["routeEvidence"][1]["eventId"] == "event-call-002"
    assert "B_05.01.0030" in export["doraRows"][1]
    assert export["doraRows"][1]["B_05.01.0120"] == "LEI"
    assert export["doraRows"][0]["B_05.01.0070"] == (
        "Legal person, excluding individuals acting in business capacity"
    )
    assert "private prompt content" not in json.dumps(export)


def test_dora_schemas_validate_shared_register_and_export_vectors() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    from referencing.jsonschema import DRAFT202012

    source_schema = _read_json(_ROOT / "spec" / "DoraProviderRegister.schema.json")
    export_schema = _read_json(_ROOT / "spec" / "DoraProviderRegisterExport.schema.json")
    registry = referencing.Registry().with_resources(
        (
            schema["$id"],
            referencing.Resource.from_contents(schema, default_specification=DRAFT202012),
        )
        for schema in (source_schema, export_schema)
    )
    jsonschema.Draft202012Validator.check_schema(source_schema)
    jsonschema.Draft202012Validator.check_schema(export_schema)
    jsonschema.Draft202012Validator(source_schema, registry=registry).validate(
        _read_json(_REGISTER)
    )
    jsonschema.Draft202012Validator(export_schema, registry=registry).validate(_read_json(_EXPORT))


def test_rejects_tampered_register_export_and_derived_row() -> None:
    register = _read_json(_REGISTER)
    register["providers"][0]["annualExpense"] += 1
    assert not verify_dora_provider_register(register)
    with pytest.raises(ValueError, match="failed verification"):
        build_dora_provider_register_export(
            generated_at="2026-12-24T20:00:00Z", provider_register=register, events=_read_events()
        )

    export = _build_export()
    export["doraRows"][0]["B_05.01.0010"] = "tampered"
    assert not verify_dora_provider_register_export(export)
    export = _build_export()
    export["routeEvidence"][0]["attempt"] = 9
    assert not verify_dora_provider_register_export(export)
    export = _build_export()
    export["integrity"]["value"] = "0" * 64
    assert not verify_dora_provider_register_export(export)
    export = _build_export()
    export["extra"] = True
    assert not verify_dora_provider_register_export(export)


def test_rejects_unknown_provider_malformed_events_and_duplicate_attempts() -> None:
    register = _read_json(_REGISTER)
    events = _read_events()
    unknown = copy.deepcopy(events[1])
    unknown["data"]["provider"] = "not-registered"
    with pytest.raises(ValueError, match="unknown provider key"):
        build_dora_provider_register_export(
            generated_at="2026-12-24T20:00:00Z", provider_register=register, events=[unknown]
        )

    malformed = copy.deepcopy(events[1])
    del malformed["data"]["attempt"]
    with pytest.raises(ValueError, match="is malformed"):
        build_dora_provider_register_export(
            generated_at="2026-12-24T20:00:00Z", provider_register=register, events=[malformed]
        )

    unsupported_type = copy.deepcopy(events[0])
    unsupported_type["type"] = "unknown.event"
    with pytest.raises(ValueError, match="malformed Inspector event envelope"):
        build_dora_provider_register_export(
            generated_at="2026-12-24T20:00:00Z",
            provider_register=register,
            events=[unsupported_type],
        )

    duplicate = copy.deepcopy(events[1])
    duplicate["eventId"] = "event-call-other"
    with pytest.raises(ValueError, match="duplicate provider call attempt"):
        build_dora_provider_register_export(
            generated_at="2026-12-24T20:00:00Z",
            provider_register=register,
            events=[events[1], duplicate],
        )

    duplicate_id = copy.deepcopy(events[1])
    with pytest.raises(ValueError, match="duplicate runtime event ID"):
        build_dora_provider_register_export(
            generated_at="2026-12-24T20:00:00Z",
            provider_register=register,
            events=[events[1], duplicate_id],
        )


def test_rejects_duplicate_provider_keys_identities_and_incomplete_pairs() -> None:
    providers = copy.deepcopy(_read_json(_REGISTER)["providers"])
    with pytest.raises(ValueError, match="duplicate provider key"):
        build_dora_provider_register([providers[0], providers[0]])
    duplicate_identity = copy.deepcopy(providers[0])
    duplicate_identity["providerKey"] = "another-key"
    with pytest.raises(ValueError, match="duplicate provider identity"):
        build_dora_provider_register([providers[0], duplicate_identity])
    incomplete_parent = copy.deepcopy(providers[0])
    incomplete_parent["providerKey"] = "parent-key"
    incomplete_parent["ultimateParentIdentificationCode"] = "parent"
    with pytest.raises(ValueError, match="must be supplied together"):
        build_dora_provider_register([incomplete_parent])
    invalid_legal_type = copy.deepcopy(providers[0])
    invalid_legal_type["identificationCodeType"] = "CRN"
    with pytest.raises(ValueError, match="legal person"):
        build_dora_provider_register([invalid_legal_type])


def test_empty_event_set_yields_empty_observed_rows_and_cli_verifies(
    tmp_path: Path, capsys: Any
) -> None:
    register = _read_json(_REGISTER)
    export = build_dora_provider_register_export(
        generated_at="2026-12-24T20:00:00Z", provider_register=register, events=[]
    )
    assert export["providers"] == []
    assert export["doraRows"] == []
    assert export["routeEvidence"] == []
    assert verify_dora_provider_register_export(export)

    output = tmp_path / "provider-export.json"
    assert (
        main(
            [
                "compliance",
                "providers",
                "--register",
                str(_REGISTER),
                "--events",
                str(_EVENTS),
                "--output",
                str(output),
                "--generated-at",
                "2026-12-24T20:00:00Z",
            ]
        )
        == 0
    )
    assert "ok DORA B_05.01 providers 2 calls 3" in capsys.readouterr().out
    assert main(["compliance", "verify", str(output)]) == 0
    assert "ok DORA B_05.01 providers 2 calls 3" in capsys.readouterr().out
    assert main(["compliance", "verify", str(_REGISTER)]) == 0
    assert "ok DORA provider register 3 providers" in capsys.readouterr().out


def test_cli_rejects_malformed_jsonl_without_overwriting_inputs(
    tmp_path: Path, capsys: Any
) -> None:
    malformed_events = tmp_path / "malformed-events.jsonl"
    malformed_events.write_text('{"type":"provider.call.start"}\n', encoding="utf-8")
    assert (
        main(
            [
                "compliance",
                "providers",
                "--register",
                str(_REGISTER),
                "--events",
                str(malformed_events),
                "--output",
                str(malformed_events),
                "--generated-at",
                "2026-12-24T20:00:00Z",
            ]
        )
        == 1
    )
    assert "must not overwrite" in capsys.readouterr().err

    assert (
        main(
            [
                "compliance",
                "providers",
                "--register",
                str(_REGISTER),
                "--events",
                str(malformed_events),
                "--generated-at",
                "2026-12-24T20:00:00Z",
            ]
        )
        == 1
    )
    assert "malformed Inspector event envelope" in capsys.readouterr().err
