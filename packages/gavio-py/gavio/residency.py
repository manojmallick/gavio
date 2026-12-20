"""Request residency matching and metadata-only decisions (F-RES-01)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .exceptions import ConfigurationError, ResidencyPolicyBlockedError


@dataclass(frozen=True)
class EndpointRegion:
    """An endpoint's concrete region and its declared residency jurisdiction."""

    id: str
    jurisdiction: str

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not isinstance(self.jurisdiction, str):
            raise ConfigurationError("endpoint region id and jurisdiction must be strings")
        region_id = self.id.strip().lower()
        jurisdiction = self.jurisdiction.strip().lower()
        if not region_id or not jurisdiction:
            raise ConfigurationError("endpoint region id and jurisdiction must be non-empty")
        object.__setattr__(self, "id", region_id)
        object.__setattr__(self, "jurisdiction", jurisdiction)

    def to_dict(self) -> dict[str, str]:
        return {"id": self.id, "jurisdiction": self.jurisdiction}


ResidencyRequirement = str | list[str] | tuple[str, ...] | None


def normalize_residency(value: ResidencyRequirement) -> str | tuple[str, ...] | None:
    """Normalize ``eu`` or explicit allowed region ids; reject empty selectors."""
    if value is None:
        return None
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized != "eu":
            raise ConfigurationError("residency string must be 'eu'; use a region list otherwise")
        return "eu"
    if isinstance(value, (list, tuple)):
        if not value:
            raise ConfigurationError("residency region list must contain a non-empty region id")
        if any(not isinstance(item, str) or not item.strip() for item in value):
            raise ConfigurationError("residency region list must contain non-empty strings")
        region_values = [item.strip().lower() for item in value]
        regions = tuple(sorted(set(region_values)))
        if len(regions) != len(region_values):
            raise ConfigurationError("residency region list contains duplicate region ids")
        return regions
    raise ConfigurationError("residency must be 'eu' or a list of region ids")


def normalize_endpoint_regions(
    values: Iterable[EndpointRegion | Mapping[str, Any]],
) -> tuple[EndpointRegion, ...]:
    regions: list[EndpointRegion] = []
    for value in values:
        if isinstance(value, EndpointRegion):
            regions.append(value)
        elif isinstance(value, Mapping):
            region_id = value.get("id")
            jurisdiction = value.get("jurisdiction")
            if not isinstance(region_id, str) or not isinstance(jurisdiction, str):
                raise ConfigurationError(
                    "endpoint regions require string id and jurisdiction fields"
                )
            regions.append(EndpointRegion(region_id, jurisdiction))
        else:
            raise ConfigurationError("endpoint regions must be EndpointRegion values or mappings")
    if len({region.id for region in regions}) != len(regions):
        raise ConfigurationError("endpoint region ids must be unique")
    return tuple(sorted(regions, key=lambda region: region.id))


def evaluate_residency(
    requested: ResidencyRequirement,
    endpoint_regions: Iterable[EndpointRegion | Mapping[str, Any]],
) -> dict[str, Any] | None:
    """Return a deterministic metadata-only residency decision, or ``None`` if unset.

    Every endpoint a provider adapter may select must satisfy the request. An empty
    endpoint declaration is unknown and therefore fails closed for scoped requests.
    """
    normalized = normalize_residency(requested)
    if normalized is None:
        return None
    endpoints = normalize_endpoint_regions(endpoint_regions)
    if normalized == "eu":
        allowed = bool(endpoints) and all(region.jurisdiction == "eu" for region in endpoints)
        requested_value: str | list[str] = "eu"
    else:
        allowed_regions = set(normalized)
        allowed = bool(endpoints) and all(
            region.id in allowed_regions or region.jurisdiction in allowed_regions
            for region in endpoints
        )
        requested_value = list(normalized)
    return {
        "requestedResidency": requested_value,
        "endpointRegions": [region.to_dict() for region in endpoints],
        "allowed": allowed,
    }


def record_residency_decision(ctx: Any, decision: dict[str, Any], *, allowed: bool) -> None:
    outcome = "allow" if allowed else "would_block" if ctx.dry_run else "deny"
    event = {
        "requestedResidency": decision["requestedResidency"],
        "endpointRegions": decision["endpointRegions"],
        "outcome": outcome,
    }
    ctx.state.setdefault("data_residency_events", []).append(event)
    ctx.inspect("data_residency", event)
    if not allowed:
        ctx.state["data_residency_blocked"] = True


def enforce_residency(
    requested: ResidencyRequirement,
    endpoint_regions: Iterable[EndpointRegion],
    ctx: Any,
) -> None:
    decision = evaluate_residency(requested, endpoint_regions)
    if decision is None:
        return
    record_residency_decision(ctx, decision, allowed=decision["allowed"])
    if not decision["allowed"]:
        raise ResidencyPolicyBlockedError(
            decision["requestedResidency"], decision["endpointRegions"],
            "dry_run_would_block" if ctx.dry_run else "endpoint_region_not_allowed",
        )
