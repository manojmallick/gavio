"""DORA B_05.01 provider rows derived from observed Gavio provider calls."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any, TypeGuard

DORA_PROVIDER_REGISTER_SCHEMA_VERSION = "1.0.0"
DORA_PROVIDER_REGISTER_EXPORT_SCHEMA_VERSION = "1.0.0"
DORA_PROVIDER_REGISTER_NOTICE = (
    "Provider details are operator-supplied and route evidence covers only the supplied Gavio "
    "runtime events. This B_05.01 input is not a complete DORA register of information, "
    "legal advice, or a compliance determination."
)
_REGISTER_SCHEMA_URI = "https://gavio.io/schema/DoraProviderRegister.v1.json"
_EXPORT_SCHEMA_URI = "https://gavio.io/schema/DoraProviderRegisterExport.v1.json"
_REGISTER_ROOT_KEYS = {"$schema", "schemaVersion", "providers", "integrity"}
_EXPORT_ROOT_KEYS = {
    "$schema",
    "schemaVersion",
    "assuranceNotice",
    "generatedAt",
    "templateCode",
    "providerRegisterDigest",
    "providers",
    "doraRows",
    "routeEvidence",
    "integrity",
}
_PROVIDER_REQUIRED_KEYS = {
    "providerKey",
    "identificationCode",
    "identificationCodeType",
    "legalName",
    "latinName",
    "personType",
    "headquartersCountry",
    "annualExpense",
    "currency",
}
_PROVIDER_OPTIONAL_KEYS = {
    "additionalIdentificationCode",
    "additionalIdentificationCodeType",
    "ultimateParentIdentificationCode",
    "ultimateParentIdentificationCodeType",
}
_ID_TYPES = {"LEI", "EUID", "CRN", "VAT", "PNR", "NIN"}
_LEGAL_ID_TYPES = {"LEI", "EUID"}
_PERSON_TYPES = {"legal_person", "individual_business"}
_DORA_PERSON_TYPES = {
    "legal_person": "Legal person, excluding individuals acting in business capacity",
    "individual_business": "Individual acting in a business capacity",
}
_DORA_COLUMNS = (
    "B_05.01.0010",
    "B_05.01.0020",
    "B_05.01.0030",
    "B_05.01.0040",
    "B_05.01.0050",
    "B_05.01.0060",
    "B_05.01.0070",
    "B_05.01.0080",
    "B_05.01.0090",
    "B_05.01.0100",
    "B_05.01.0110",
    "B_05.01.0120",
)
_ROUTE_KEYS = {"eventId", "traceId", "providerKey", "model", "attempt"}
_INSPECTOR_EVENT_TYPES = {
    "trace.start",
    "interceptor.before.start",
    "interceptor.before.end",
    "provider.call.start",
    "provider.call.end",
    "interceptor.after.start",
    "interceptor.after.end",
    "trace.end",
    "trace.error",
    "cache.decision",
    "reliability.event",
    "governance.event",
    "stream.first_token",
    "stream.chunk",
}
_UTC_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_PROVIDER_KEY = re.compile(r"[a-z][a-z0-9._-]{0,63}")
_COUNTRY = re.compile(r"[A-Z]{2}")
_CURRENCY = re.compile(r"[A-Z]{3}")


def build_dora_provider_register(providers: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Build a versioned, tamper-evident source register from operator-supplied records."""
    if isinstance(providers, (str, bytes, Mapping)):
        raise ValueError("providers must be an array of provider objects")
    try:
        copied = _json_copy(list(providers))
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("providers must contain JSON-compatible objects") from error
    _validate_providers(copied)
    register: dict[str, Any] = {
        "$schema": _REGISTER_SCHEMA_URI,
        "schemaVersion": DORA_PROVIDER_REGISTER_SCHEMA_VERSION,
        "providers": copied,
        "integrity": {"algorithm": "sha256", "value": None},
    }
    register["integrity"]["value"] = dora_provider_register_digest(register)
    return register


def verify_dora_provider_register(register: object) -> bool:
    """Verify provider record validation and the canonical SHA-256 digest."""
    if not _valid_register_shape(register, allow_empty_digest=False):
        return False
    assert isinstance(register, Mapping)
    try:
        _validate_providers(register["providers"])
        integrity = register.get("integrity")
        if not isinstance(integrity, Mapping):
            return False
        digest = integrity.get("value")
        return isinstance(digest, str) and dora_provider_register_digest(register) == digest
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def dora_provider_register_digest(register: object) -> str:
    """Return the register SHA-256 digest with ``integrity.value`` set to JSON null."""
    if not _valid_register_shape(register, allow_empty_digest=True):
        raise ValueError("invalid DORA provider register structure")
    assert isinstance(register, Mapping)
    payload = _json_copy(register)
    payload["integrity"]["value"] = None
    return _sha256(payload)


def build_dora_provider_register_export(
    *,
    generated_at: str,
    provider_register: Mapping[str, Any],
    events: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """Build B_05.01 provider rows and per-call evidence from Inspector events."""
    if not verify_dora_provider_register(provider_register):
        raise ValueError("DORA provider register failed verification")
    if not _valid_utc_timestamp(generated_at):
        raise ValueError("generatedAt must be an ISO 8601 UTC timestamp ending in Z")
    provider_index = {
        provider["providerKey"]: provider for provider in provider_register["providers"]
    }
    route_evidence = _route_evidence(events, provider_index)
    observed_keys = {route["providerKey"] for route in route_evidence}
    used_providers = [
        _json_copy(provider)
        for provider in provider_register["providers"]
        if provider["providerKey"] in observed_keys
    ]
    export: dict[str, Any] = {
        "$schema": _EXPORT_SCHEMA_URI,
        "schemaVersion": DORA_PROVIDER_REGISTER_EXPORT_SCHEMA_VERSION,
        "assuranceNotice": DORA_PROVIDER_REGISTER_NOTICE,
        "generatedAt": generated_at,
        "templateCode": "B_05.01",
        "providerRegisterDigest": provider_register["integrity"]["value"],
        "providers": used_providers,
        "doraRows": [_dora_row(provider) for provider in used_providers],
        "routeEvidence": route_evidence,
        "integrity": {"algorithm": "sha256", "value": None},
    }
    export["integrity"]["value"] = dora_provider_register_export_digest(export)
    return export


def verify_dora_provider_register_export(export: object) -> bool:
    """Verify provider mappings, observed-key coverage, route evidence, and digest."""
    if not _valid_export_shape(export, allow_empty_digest=False):
        return False
    assert isinstance(export, Mapping)
    try:
        _validate_providers(export["providers"])
        provider_index = {provider["providerKey"]: provider for provider in export["providers"]}
        expected_rows = [_dora_row(provider) for provider in export["providers"]]
        if not _json_equal(export["doraRows"], expected_rows):
            return False
        observed_keys = _validate_route_evidence(export["routeEvidence"], provider_index)
        if observed_keys != set(provider_index):
            return False
        integrity = export.get("integrity")
        if not isinstance(integrity, Mapping):
            return False
        digest = integrity.get("value")
        return isinstance(digest, str) and dora_provider_register_export_digest(export) == digest
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def dora_provider_register_export_digest(export: object) -> str:
    """Return the export SHA-256 digest with ``integrity.value`` set to JSON null."""
    if not _valid_export_shape(export, allow_empty_digest=True):
        raise ValueError("invalid DORA provider register export structure")
    assert isinstance(export, Mapping)
    payload = _json_copy(export)
    payload["integrity"]["value"] = None
    return _sha256(payload)


def _route_evidence(
    events: Iterable[Mapping[str, Any]], provider_index: Mapping[str, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    if isinstance(events, (str, bytes, Mapping)):
        raise ValueError("events must be an array of Inspector event objects")
    event_ids: set[str] = set()
    trace_attempts: set[tuple[str, int]] = set()
    routes: list[dict[str, Any]] = []
    try:
        iterator = iter(events)
    except TypeError as error:
        raise ValueError("events must be iterable") from error
    for index, event in enumerate(iterator, start=1):
        if not isinstance(event, Mapping):
            raise ValueError(f"runtime event {index} must be an object")
        schema_version = event.get("schemaVersion")
        event_id = event.get("eventId")
        trace_id = event.get("traceId")
        event_type = event.get("type")
        t_ns = event.get("tNs")
        sequence = event.get("seq")
        data = event.get("data")
        if (
            schema_version != "1.0"
            or not _nonempty_string(event_id)
            or not _nonempty_string(trace_id)
            or not isinstance(event_type, str)
            or event_type not in _INSPECTOR_EVENT_TYPES
            or not _nonnegative_integer(t_ns)
            or not _nonnegative_integer(sequence)
            or not isinstance(data, Mapping)
        ):
            raise ValueError(f"runtime event {index} has a malformed Inspector event envelope")
        if event_id in event_ids:
            raise ValueError(f"duplicate runtime event ID: {event_id}")
        event_ids.add(event_id)
        if event_type != "provider.call.start":
            continue
        provider_key = data.get("provider")
        model = data.get("model")
        attempt = data.get("attempt")
        if (
            not _nonempty_string(provider_key)
            or not _nonempty_string(model)
            or not _positive_integer(attempt)
        ):
            raise ValueError(f"provider.call.start event {event_id} is malformed")
        if provider_key not in provider_index:
            raise ValueError(
                f"provider.call.start event {event_id} uses unknown provider key: {provider_key}"
            )
        trace_attempt = (trace_id, attempt)
        if trace_attempt in trace_attempts:
            raise ValueError(f"duplicate provider call attempt {attempt} in trace {trace_id}")
        trace_attempts.add(trace_attempt)
        routes.append(
            {
                "eventId": event_id,
                "traceId": trace_id,
                "providerKey": provider_key,
                "model": model,
                "attempt": attempt,
            }
        )
    routes.sort(key=lambda route: (route["traceId"], route["attempt"], route["eventId"]))
    return routes


def _validate_providers(providers: object) -> None:
    if not isinstance(providers, list):
        raise ValueError("providers must be an array")
    provider_keys: set[str] = set()
    identities: set[tuple[str, str]] = set()
    for provider in providers:
        if not isinstance(provider, Mapping):
            raise ValueError("provider register entries must be objects")
        keys = set(provider)
        if (
            not _PROVIDER_REQUIRED_KEYS.issubset(keys)
            or keys - _PROVIDER_REQUIRED_KEYS - _PROVIDER_OPTIONAL_KEYS
        ):
            raise ValueError("provider register entry has missing or unsupported fields")
        key = provider["providerKey"]
        if not isinstance(key, str) or not _PROVIDER_KEY.fullmatch(key):
            raise ValueError("providerKey must be a lowercase provider key")
        if key in provider_keys:
            raise ValueError(f"duplicate provider key: {key}")
        provider_keys.add(key)
        for name in ("identificationCode", "legalName", "latinName"):
            if not _nonempty_string(provider[name]):
                raise ValueError(f"{name} must be a non-empty string for {key}")
        identification_type = provider["identificationCodeType"]
        person_type = provider["personType"]
        if not isinstance(identification_type, str) or identification_type not in _ID_TYPES:
            raise ValueError(f"unsupported identificationCodeType for {key}")
        if not isinstance(person_type, str) or person_type not in _PERSON_TYPES:
            raise ValueError(f"unsupported personType for {key}")
        if person_type == "legal_person" and identification_type not in _LEGAL_ID_TYPES:
            raise ValueError(f"legal person {key} must use LEI or EUID")
        country = provider["headquartersCountry"]
        currency = provider["currency"]
        if not isinstance(country, str) or not _COUNTRY.fullmatch(country):
            raise ValueError(f"headquartersCountry must be an uppercase ISO alpha-2 code for {key}")
        if not isinstance(currency, str) or not _CURRENCY.fullmatch(currency):
            raise ValueError(f"currency must be an uppercase ISO alpha-3 code for {key}")
        expense = provider["annualExpense"]
        if (
            isinstance(expense, bool)
            or not isinstance(expense, (int, float))
            or not math.isfinite(expense)
            or expense < 0
        ):
            raise ValueError(f"annualExpense must be a finite non-negative number for {key}")
        _validate_optional_identity_pair(
            provider, "additionalIdentificationCode", "additionalIdentificationCodeType", key
        )
        _validate_optional_identity_pair(
            provider,
            "ultimateParentIdentificationCode",
            "ultimateParentIdentificationCodeType",
            key,
            allow_type_without_code=False,
        )
        primary_identity = (identification_type, provider["identificationCode"])
        if primary_identity in identities:
            raise ValueError(
                f"duplicate provider identity: {identification_type}/"
                f"{provider['identificationCode']}"
            )
        identities.add(primary_identity)
        if "additionalIdentificationCode" in provider:
            additional_identity = (
                provider["additionalIdentificationCodeType"],
                provider["additionalIdentificationCode"],
            )
            if additional_identity in identities:
                raise ValueError(
                    "duplicate provider identity: "
                    f"{additional_identity[0]}/{additional_identity[1]}"
                )
            identities.add(additional_identity)


def _validate_optional_identity_pair(
    provider: Mapping[str, Any],
    code_key: str,
    type_key: str,
    provider_key: str,
    *,
    allow_type_without_code: bool = False,
) -> None:
    has_code = code_key in provider
    has_type = type_key in provider
    if has_code != has_type and not (allow_type_without_code and has_type and not has_code):
        raise ValueError(f"{code_key} and {type_key} must be supplied together for {provider_key}")
    if has_code and not _nonempty_string(provider[code_key]):
        raise ValueError(f"{code_key} must be a non-empty string for {provider_key}")
    if has_type:
        code_type = provider[type_key]
        if not isinstance(code_type, str) or code_type not in _ID_TYPES:
            raise ValueError(f"unsupported {type_key} for {provider_key}")
        if (
            code_key == "additionalIdentificationCode"
            and provider["personType"] == "legal_person"
            and code_type not in _LEGAL_ID_TYPES
        ):
            raise ValueError(
                f"legal person {provider_key} must use LEI or EUID for the additional code"
            )


def _validate_route_evidence(
    routes: object, provider_index: Mapping[str, Mapping[str, Any]]
) -> set[str]:
    if not isinstance(routes, list):
        raise ValueError("routeEvidence must be an array")
    event_ids: set[str] = set()
    attempts: set[tuple[str, int]] = set()
    observed: set[str] = set()
    for route in routes:
        if not isinstance(route, Mapping) or set(route) != _ROUTE_KEYS:
            raise ValueError("routeEvidence entries have missing or unsupported fields")
        if (
            not _nonempty_string(route["eventId"])
            or not _nonempty_string(route["traceId"])
            or not _nonempty_string(route["providerKey"])
            or not _nonempty_string(route["model"])
            or not _positive_integer(route["attempt"])
        ):
            raise ValueError("routeEvidence entry is malformed")
        if route["eventId"] in event_ids:
            raise ValueError(f"duplicate runtime event ID: {route['eventId']}")
        if route["providerKey"] not in provider_index:
            raise ValueError(f"routeEvidence uses unknown provider key: {route['providerKey']}")
        attempt_key = (route["traceId"], route["attempt"])
        if attempt_key in attempts:
            raise ValueError(
                f"duplicate provider call attempt {route['attempt']} in trace {route['traceId']}"
            )
        event_ids.add(route["eventId"])
        attempts.add(attempt_key)
        observed.add(route["providerKey"])
    expected_order = sorted(
        routes, key=lambda route: (route["traceId"], route["attempt"], route["eventId"])
    )
    if routes != expected_order:
        raise ValueError("routeEvidence must be sorted by traceId, attempt, and eventId")
    return observed


def _dora_row(provider: Mapping[str, Any]) -> dict[str, Any]:
    row: dict[str, Any] = {
        "B_05.01.0010": provider["identificationCode"],
        "B_05.01.0020": provider["identificationCodeType"],
        "B_05.01.0050": provider["legalName"],
        "B_05.01.0060": provider["latinName"],
        "B_05.01.0070": _DORA_PERSON_TYPES[provider["personType"]],
        "B_05.01.0080": provider["headquartersCountry"],
        "B_05.01.0090": provider["currency"],
        "B_05.01.0100": provider["annualExpense"],
    }
    if "additionalIdentificationCode" in provider:
        row["B_05.01.0030"] = provider["additionalIdentificationCode"]
        row["B_05.01.0040"] = provider["additionalIdentificationCodeType"]
    if "ultimateParentIdentificationCode" in provider:
        row["B_05.01.0110"] = provider["ultimateParentIdentificationCode"]
        row["B_05.01.0120"] = provider["ultimateParentIdentificationCodeType"]
    return {key: row[key] for key in _DORA_COLUMNS if key in row}


def _valid_register_shape(value: object, *, allow_empty_digest: bool) -> bool:
    if not isinstance(value, Mapping) or set(value) != _REGISTER_ROOT_KEYS:
        return False
    if (
        value.get("$schema") != _REGISTER_SCHEMA_URI
        or value.get("schemaVersion") != DORA_PROVIDER_REGISTER_SCHEMA_VERSION
        or not isinstance(value.get("providers"), list)
    ):
        return False
    return _valid_integrity(value.get("integrity"), allow_empty_digest=allow_empty_digest)


def _valid_export_shape(value: object, *, allow_empty_digest: bool) -> bool:
    if not isinstance(value, Mapping) or set(value) != _EXPORT_ROOT_KEYS:
        return False
    if (
        value.get("$schema") != _EXPORT_SCHEMA_URI
        or value.get("schemaVersion") != DORA_PROVIDER_REGISTER_EXPORT_SCHEMA_VERSION
        or value.get("assuranceNotice") != DORA_PROVIDER_REGISTER_NOTICE
        or not _valid_utc_timestamp(value.get("generatedAt"))
        or value.get("templateCode") != "B_05.01"
        or not isinstance(value.get("providerRegisterDigest"), str)
        or not _DIGEST.fullmatch(value["providerRegisterDigest"])
        or not isinstance(value.get("providers"), list)
        or not isinstance(value.get("doraRows"), list)
        or not isinstance(value.get("routeEvidence"), list)
    ):
        return False
    return _valid_integrity(value.get("integrity"), allow_empty_digest=allow_empty_digest)


def _valid_integrity(value: object, *, allow_empty_digest: bool) -> bool:
    if (
        not isinstance(value, Mapping)
        or set(value) != {"algorithm", "value"}
        or value.get("algorithm") != "sha256"
    ):
        return False
    digest = value.get("value")
    return (
        digest is None
        and allow_empty_digest
        or isinstance(digest, str)
        and bool(_DIGEST.fullmatch(digest))
    )


def _valid_utc_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not _UTC_TIMESTAMP.fullmatch(value):
        return False
    try:
        datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return False
    return True


def _nonempty_string(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and bool(value.strip())


def _nonnegative_integer(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _positive_integer(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _json_copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))


def _json_equal(left: Any, right: Any) -> bool:
    return _canonical_json(left) == _canonical_json(right)


def _canonical_json(value: Any) -> str:
    from ...workflow import canonical_json

    return str(canonical_json(value))


def _sha256(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()
