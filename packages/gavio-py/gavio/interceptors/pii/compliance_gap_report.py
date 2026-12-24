"""Per-article compliance evidence gaps derived from a Platform Runtime Profile."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from ...platform_runtime import verify_platform_runtime_profile
from .compliance_catalogue import verify_compliance_catalogue

COMPLIANCE_GAP_REPORT_SCHEMA_VERSION = "1.0.0"
COMPLIANCE_GAP_REPORT_NOTICE = (
    "Statuses reflect profile-reported evidence only; this report is not legal advice "
    "or a compliance determination."
)
_REPORT_SCHEMA_URI = "https://gavio.io/schema/ComplianceGapReport.v1.json"
_REPORT_ROOT_KEYS = {
    "$schema",
    "schemaVersion",
    "assuranceNotice",
    "generatedAt",
    "catalogue",
    "sourceProfile",
    "articles",
    "integrity",
}
_PROFILE_STATUSES = {"pass", "warn", "fail", "not_applicable"}
_PROFILE_CONTROL_TYPES = {
    "policy_pack",
    "budget_policy",
    "tool_runtime",
    "eval_suite",
    "trust_bundle",
    "release_gate",
    "integration",
    "other",
}
_GAP_STATUSES = {"warn", "fail", "not_reported"}


def build_compliance_gap_report(
    *,
    generated_at: str,
    catalogue: Mapping[str, Any],
    profile: Mapping[str, Any],
) -> dict[str, Any]:
    """Build a self-contained per-article report from verified source documents."""
    if not verify_compliance_catalogue(catalogue):
        raise ValueError("compliance catalogue failed verification")
    try:
        verification = verify_platform_runtime_profile(profile)
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise ValueError("Platform Runtime Profile is malformed") from error
    if not verification.valid:
        details = "; ".join(verification.errors)
        raise ValueError("Platform Runtime Profile failed verification: " + details)
    if not _valid_utc_timestamp(generated_at):
        raise ValueError("generatedAt must be an ISO 8601 UTC timestamp ending in Z")

    profile_controls = _profile_control_index(profile)
    articles = [_article_report(control, profile_controls) for control in catalogue["controls"]]
    report: dict[str, Any] = {
        "$schema": _REPORT_SCHEMA_URI,
        "schemaVersion": COMPLIANCE_GAP_REPORT_SCHEMA_VERSION,
        "assuranceNotice": COMPLIANCE_GAP_REPORT_NOTICE,
        "generatedAt": generated_at,
        "catalogue": _json_copy(catalogue),
        "sourceProfile": _json_copy(profile),
        "articles": articles,
        "integrity": {"algorithm": "sha256", "value": None},
    }
    report["integrity"]["value"] = compliance_gap_report_digest(report)
    return report


def verify_compliance_gap_report(report: object) -> bool:
    """Verify report structure, both source documents, per-article output and digest."""
    if not _valid_report_shape(report):
        return False
    assert isinstance(report, Mapping)
    try:
        catalogue = report["catalogue"]
        profile = report["sourceProfile"]
        if not verify_compliance_catalogue(catalogue):
            return False
        if not verify_platform_runtime_profile(profile).valid:
            return False
        expected = build_compliance_gap_report(
            generated_at=report["generatedAt"], catalogue=catalogue, profile=profile
        )
        if report["articles"] != expected["articles"]:
            return False
        integrity = report["integrity"]
        if not isinstance(integrity, Mapping):
            return False
        digest = integrity.get("value")
        return isinstance(digest, str) and compliance_gap_report_digest(report) == digest
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def compliance_gap_report_digest(report: object) -> str:
    """Return the canonical lowercase SHA-256 digest for a valid report shape."""
    if not _valid_report_shape(report):
        raise ValueError("invalid compliance gap report structure")
    assert isinstance(report, Mapping)
    from ...workflow import canonical_json

    payload = _json_copy(report)
    payload["integrity"]["value"] = None
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _article_report(
    control: Mapping[str, Any], profile_controls: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    artifacts: list[dict[str, Any]] = []
    gaps: list[dict[str, str]] = []
    for artifact in control["evidenceArtifacts"]:
        profile_control = profile_controls.get(artifact["id"])
        status = str(profile_control["status"]) if profile_control is not None else "not_reported"
        detail: dict[str, Any] = {
            "id": artifact["id"],
            "kind": artifact["kind"],
            "description": artifact["description"],
            "status": status,
        }
        source = profile_control.get("source") if profile_control is not None else None
        if isinstance(source, str):
            detail["source"] = source
        artifacts.append(detail)
        if status in _GAP_STATUSES:
            messages = {
                "warn": f"profile reports warning status for evidence artifact {artifact['id']}",
                "fail": f"profile reports failed status for evidence artifact {artifact['id']}",
                "not_reported": f"profile does not report evidence artifact {artifact['id']}",
            }
            gaps.append(
                {
                    "artifactId": artifact["id"],
                    "kind": artifact["kind"],
                    "status": status,
                    "message": messages[status],
                }
            )
    return {
        "id": control["id"],
        "framework": control["framework"],
        "legalReference": _json_copy(control["legalReference"]),
        "applicability": control["applicability"],
        "controlDescription": control["controlDescription"],
        "evidenceArtifacts": artifacts,
        "limitations": list(control["limitations"]),
        "externalEvidenceRequired": list(control["externalEvidenceRequired"]),
        "gaps": gaps,
    }


def _profile_control_index(profile: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    controls = profile.get("controls")
    if not isinstance(controls, list):
        raise ValueError("Platform Runtime Profile controls must be an array")
    index: dict[str, Mapping[str, Any]] = {}
    for control in controls:
        if not isinstance(control, Mapping):
            raise ValueError("Platform Runtime Profile controls must contain objects")
        control_id = control.get("id")
        control_type = control.get("type")
        status = control.get("status")
        if not isinstance(control_id, str) or not control_id.strip():
            raise ValueError("Platform Runtime Profile control IDs must be non-empty strings")
        if not isinstance(control_type, str) or control_type not in _PROFILE_CONTROL_TYPES:
            raise ValueError(f"unsupported Platform Runtime Profile control type for {control_id}")
        if not isinstance(status, str) or status not in _PROFILE_STATUSES:
            raise ValueError(
                f"unsupported Platform Runtime Profile control status for {control_id}"
            )
        if control_id in index:
            raise ValueError(f"duplicate Platform Runtime Profile control ID: {control_id}")
        source = control.get("source")
        if source is not None and not isinstance(source, str):
            raise ValueError(
                f"Platform Runtime Profile control source must be a string: {control_id}"
            )
        index[control_id] = control
    return index


def _valid_report_shape(value: object) -> bool:
    if not isinstance(value, Mapping) or set(value) != _REPORT_ROOT_KEYS:
        return False
    if (
        value.get("$schema") != _REPORT_SCHEMA_URI
        or value.get("schemaVersion") != COMPLIANCE_GAP_REPORT_SCHEMA_VERSION
        or value.get("assuranceNotice") != COMPLIANCE_GAP_REPORT_NOTICE
        or not _valid_utc_timestamp(value.get("generatedAt"))
        or not isinstance(value.get("catalogue"), Mapping)
        or not isinstance(value.get("sourceProfile"), Mapping)
        or not isinstance(value.get("articles"), list)
    ):
        return False
    integrity = value.get("integrity")
    if not isinstance(integrity, Mapping) or set(integrity) != {"algorithm", "value"}:
        return False
    digest = integrity.get("value")
    return integrity.get("algorithm") == "sha256" and (
        digest is None or isinstance(digest, str) and bool(re.fullmatch(r"[0-9a-f]{64}", digest))
    )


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


def _json_copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))
