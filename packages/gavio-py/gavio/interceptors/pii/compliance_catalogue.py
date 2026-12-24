"""Versioned EU compliance catalogue integrity verification (F-COMP-01).

The digest is deterministic tamper evidence. It is not a private-key signature
and does not identify a publisher or establish legal compliance.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any

COMPLIANCE_CATALOGUE_SCHEMA_VERSION = "1.0.0"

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
