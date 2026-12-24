"""Versioned EU compliance catalogue integrity verification (F-COMP-01).

The digest is deterministic tamper evidence. It is not a private-key signature
and does not identify a publisher or establish legal compliance.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from ...trust import verify_production_trust_bundle

COMPLIANCE_CATALOGUE_SCHEMA_VERSION = "1.0.0"
COMPLIANCE_EVIDENCE_EXPORT_SCHEMA_VERSION = "1.0.0"
COMPLIANCE_EVIDENCE_EXPORT_NOTICE = (
    "Evidence index only; not legal advice or a compliance determination."
)

_FRAMEWORKS = {
    "DORA": (
        "Regulation (EU) 2022/2554",
        "https://eur-lex.europa.eu/eli/reg/2022/2554/oj/eng",
        {"28", "29", "30"},
    ),
    "GDPR": (
        "Regulation (EU) 2016/679",
        "https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng",
        {"5", "25", "30", "32"},
    ),
    "EU_AI_ACT": (
        "Regulation (EU) 2024/1689",
        "https://eur-lex.europa.eu/eli/reg/2024/1689/oj/eng",
        {"12", "13"},
    ),
    "NIS2": (
        "Directive (EU) 2022/2555",
        "https://eur-lex.europa.eu/eli/dir/2022/2555/oj/eng",
        {"21"},
    ),
}
_EXPECTED_IDS = {
    f"{framework}-{article}"
    for framework, (_, _, articles) in _FRAMEWORKS.items()
    for article in articles
}
_ROOT_KEYS = {
    "$schema",
    "schemaVersion",
    "catalogueId",
    "version",
    "title",
    "description",
    "applicabilityNotice",
    "controls",
    "integrity",
}
_CONTROL_KEYS = {
    "id",
    "framework",
    "legalReference",
    "applicability",
    "controlDescription",
    "evidenceArtifacts",
    "limitations",
    "externalEvidenceRequired",
}
_EXPORT_ROOT_KEYS = {
    "$schema",
    "schemaVersion",
    "assuranceNotice",
    "framework",
    "periodStart",
    "periodEnd",
    "generatedAt",
    "catalogue",
    "sourceTrustBundle",
    "controls",
    "integrity",
}


def compliance_catalogue_digest(catalogue: Mapping[str, Any]) -> str:
    """Return the lowercase SHA-256 digest for a structurally valid catalogue.

    The value at ``integrity.value`` is replaced with JSON null before hashing.
    Canonical JSON uses recursively sorted keys, compact separators, and UTF-8.
    """
    if not _valid_catalogue(catalogue, allow_empty_digest=True):
        raise ValueError("invalid compliance catalogue structure")
    payload = json.loads(json.dumps(catalogue, ensure_ascii=False, allow_nan=False))
    payload["integrity"]["value"] = None
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def verify_compliance_catalogue(catalogue: object) -> bool:
    """Return whether the catalogue is structurally valid and its digest matches."""
    if not _valid_catalogue(catalogue, allow_empty_digest=False):
        return False
    assert isinstance(catalogue, Mapping)
    integrity = catalogue["integrity"]
    assert isinstance(integrity, Mapping)
    try:
        return compliance_catalogue_digest(catalogue) == integrity["value"]
    except (TypeError, ValueError, OverflowError):
        return False


def build_compliance_evidence_export(
    *,
    framework: str,
    period_start: str,
    period_end: str,
    generated_at: str,
    catalogue: Mapping[str, Any],
    source_trust_bundle: Mapping[str, Any],
) -> dict[str, Any]:
    """Build one framework/period evidence index from verified source documents."""
    if not isinstance(framework, str) or framework not in _FRAMEWORKS:
        raise ValueError(f"unsupported compliance framework: {framework}")
    if not verify_compliance_catalogue(catalogue):
        raise ValueError("compliance catalogue failed verification")
    source_verification = verify_production_trust_bundle(source_trust_bundle)
    if not source_verification.valid:
        raise ValueError(
            "source Trust Bundle failed verification: " + "; ".join(source_verification.errors)
        )
    if not _valid_utc_timestamp(generated_at):
        raise ValueError("generatedAt must be an ISO 8601 UTC timestamp ending in Z")

    source_period = _source_period(source_trust_bundle)
    if (
        source_period.get("periodStart") != period_start
        or source_period.get("periodEnd") != period_end
    ):
        raise ValueError("requested period must exactly match source Trust Bundle residencyPeriod")
    controls = [control for control in catalogue["controls"] if control["framework"] == framework]
    if not controls:
        raise ValueError(f"catalogue has no controls for framework: {framework}")

    export: dict[str, Any] = {
        "$schema": "https://gavio.io/schema/ComplianceEvidenceExport.v1.json",
        "schemaVersion": COMPLIANCE_EVIDENCE_EXPORT_SCHEMA_VERSION,
        "assuranceNotice": COMPLIANCE_EVIDENCE_EXPORT_NOTICE,
        "framework": framework,
        "periodStart": period_start,
        "periodEnd": period_end,
        "generatedAt": generated_at,
        "catalogue": json.loads(json.dumps(catalogue, ensure_ascii=False, allow_nan=False)),
        "sourceTrustBundle": json.loads(
            json.dumps(source_trust_bundle, ensure_ascii=False, allow_nan=False)
        ),
        "controls": json.loads(json.dumps(controls, ensure_ascii=False, allow_nan=False)),
        "integrity": {"algorithm": "sha256", "value": None},
    }
    export["integrity"]["value"] = compliance_evidence_export_digest(export)
    return export


def verify_compliance_evidence_export(export: object) -> bool:
    """Verify structure, nested catalogue and Trust Bundle, period, and digest."""
    if not _valid_export_shape(export):
        return False
    assert isinstance(export, Mapping)
    try:
        catalogue = export["catalogue"]
        source_bundle = export["sourceTrustBundle"]
        if not verify_compliance_catalogue(catalogue):
            return False
        if not verify_production_trust_bundle(source_bundle).valid:
            return False
        source_period = _source_period(source_bundle)
        if (
            export["periodStart"] != source_period.get("periodStart")
            or export["periodEnd"] != source_period.get("periodEnd")
        ):
            return False
        expected_controls = [
            control
            for control in catalogue["controls"]
            if control["framework"] == export["framework"]
        ]
        if export["controls"] != expected_controls:
            return False
        integrity = export["integrity"]
        return compliance_evidence_export_digest(export) == integrity["value"]
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def _valid_export_shape(value: object) -> bool:
    if not isinstance(value, Mapping) or set(value) != _EXPORT_ROOT_KEYS:
        return False
    framework = value.get("framework")
    if (
        value.get("$schema") != "https://gavio.io/schema/ComplianceEvidenceExport.v1.json"
        or value.get("schemaVersion") != COMPLIANCE_EVIDENCE_EXPORT_SCHEMA_VERSION
        or value.get("assuranceNotice") != COMPLIANCE_EVIDENCE_EXPORT_NOTICE
        or not isinstance(framework, str)
        or framework not in _FRAMEWORKS
        or not _valid_utc_timestamp(value.get("periodStart"))
        or not _valid_utc_timestamp(value.get("periodEnd"))
        or not _valid_utc_timestamp(value.get("generatedAt"))
        or _timestamp_value(value["periodStart"]) >= _timestamp_value(value["periodEnd"])
        or not isinstance(value.get("catalogue"), Mapping)
        or not isinstance(value.get("sourceTrustBundle"), Mapping)
    ):
        return False
    controls = value.get("controls")
    if not isinstance(controls, list) or not controls:
        return False
    integrity = value.get("integrity")
    return (
        isinstance(integrity, Mapping)
        and set(integrity) == {"algorithm", "value"}
        and integrity.get("algorithm") == "sha256"
        and (
            integrity.get("value") is None
            or isinstance(integrity.get("value"), str)
            and bool(re.fullmatch(r"[0-9a-f]{64}", integrity["value"]))
        )
    )


def _source_period(source_trust_bundle: Mapping[str, Any]) -> Mapping[str, Any]:
    evidence = source_trust_bundle.get("evidence")
    if not isinstance(evidence, Mapping):
        raise ValueError("source Trust Bundle is missing evidence")
    period = evidence.get("residencyPeriod")
    if not isinstance(period, Mapping):
        raise ValueError("source Trust Bundle is missing residencyPeriod evidence")
    return period


def _valid_utc_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z", value
    ):
        return False
    try:
        datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return False
    return True


def _timestamp_value(value: str) -> datetime:
    return datetime.fromisoformat(value[:-1] + "+00:00")


def compliance_evidence_export_digest(export: object) -> str:
    """Return the canonical lowercase SHA-256 digest for a valid export shape."""
    if not _valid_export_shape(export):
        raise ValueError("invalid compliance evidence export structure")
    assert isinstance(export, Mapping)
    # Reuse the repository's F-DX-13 canonical JSON so numbers and Unicode keys
    # serialize identically to the Java and JavaScript SDKs.
    from ...workflow import canonical_json

    payload = json.loads(json.dumps(export, ensure_ascii=False, allow_nan=False))
    payload["integrity"]["value"] = None
    encoded = canonical_json(payload).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _valid_catalogue(value: object, *, allow_empty_digest: bool) -> bool:
    if not isinstance(value, Mapping) or set(value) != _ROOT_KEYS:
        return False
    if value.get("$schema") != "https://gavio.io/schema/ComplianceControlCatalogue.v1.json":
        return False
    if value.get("schemaVersion") != COMPLIANCE_CATALOGUE_SCHEMA_VERSION:
        return False
    if value.get("catalogueId") != "gavio.eu-compliance-controls":
        return False
    if not _non_empty(value.get("version")) or not re.fullmatch(
        r"[0-9]+\.[0-9]+\.[0-9]+", value["version"]
    ):
        return False
    text_fields = ("title", "description", "applicabilityNotice")
    if not all(_non_empty(value.get(key)) for key in text_fields):
        return False

    controls = value.get("controls")
    if not isinstance(controls, list) or len(controls) != len(_EXPECTED_IDS):
        return False
    seen: set[str] = set()
    for control in controls:
        if not isinstance(control, Mapping) or set(control) != _CONTROL_KEYS:
            return False
        control_id = control.get("id")
        if not _non_empty(control_id) or control_id in seen:
            return False
        seen.add(control_id)
        framework = control.get("framework")
        reference = control.get("legalReference")
        if (
            not isinstance(framework, str)
            or framework not in _FRAMEWORKS
            or not isinstance(reference, Mapping)
        ):
            return False
        if set(reference) != {"instrument", "article", "sourceUrl"}:
            return False
        instrument, source_url, articles = _FRAMEWORKS[framework]
        article = reference.get("article")
        if (
            not isinstance(article, str)
            or article not in articles
            or control_id != f"{framework}-{article}"
            or reference.get("instrument") != instrument
            or reference.get("sourceUrl") != source_url
        ):
            return False
        if not _non_empty(control.get("applicability")) or not _non_empty(
            control.get("controlDescription")
        ):
            return False
        artifacts = control.get("evidenceArtifacts")
        if not isinstance(artifacts, list) or not artifacts:
            return False
        for artifact in artifacts:
            if not isinstance(artifact, Mapping) or set(artifact) != {"id", "kind", "description"}:
                return False
            if not _non_empty(artifact.get("id")) or artifact.get("kind") not in (
                "gavio",
                "external",
            ) or not _non_empty(artifact.get("description")):
                return False
        if not _string_list(control.get("limitations"), minimum=1):
            return False
        if not _string_list(control.get("externalEvidenceRequired"), minimum=0):
            return False
    if seen != _EXPECTED_IDS:
        return False

    integrity = value.get("integrity")
    if not isinstance(integrity, Mapping) or set(integrity) != {"algorithm", "value"}:
        return False
    if integrity.get("algorithm") != "sha256":
        return False
    digest = integrity.get("value")
    return digest is None and allow_empty_digest or isinstance(digest, str) and bool(
        re.fullmatch(r"[0-9a-f]{64}", digest)
    )


def _non_empty(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _string_list(value: object, *, minimum: int) -> bool:
    return isinstance(value, list) and len(value) >= minimum and all(
        _non_empty(item) for item in value
    )
