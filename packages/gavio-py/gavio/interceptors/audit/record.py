"""AuditRecord — the immutable, per-request audit entry."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from ...types import PromptLineage, TokenUsage

SCHEMA_VERSION = "1.0"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class AuditRecord:
    """One append-only audit entry. Carries metadata only — never raw content.

    ``prompt_hash`` / ``response_hash`` are SHA-256 digests so the entry is
    verifiable without storing sensitive text. ``previous_hash`` is reserved
    for the v0.2.0 hash-chain (F-OBS-02); empty in v0.1.0.
    """

    trace_id: str
    provider: str
    model: str
    timestamp_utc: str
    parent_trace_id: str | None = None
    agent_id: str | None = None
    session_id: str | None = None
    subject_id: str | None = None
    model_version: str = ""
    prompt_hash: str = ""
    response_hash: str = ""
    token_usage: TokenUsage = field(default_factory=TokenUsage)
    cost_usd: float = 0.0
    latency_ms: int = 0
    pii_entity_types: list[str] = field(default_factory=list)
    pii_entity_counts: dict[str, int] = field(default_factory=dict)
    interceptors_fired: list[str] = field(default_factory=list)
    cache_hit: bool = False
    cache_type: str | None = None
    guardrail_outcome: str | None = None
    risk_score: float | None = None
    lineage: PromptLineage | None = None
    previous_hash: str = ""
    schema_version: str = SCHEMA_VERSION
    # Tool calls the model requested (F-ADP-03): name + arguments hash only, never the
    # arguments. Omitted from to_dict() when empty so existing hash chains still verify.
    tool_calls: list[dict[str, str]] = field(default_factory=list)
    # The loop guard's verdict on this call (F-REL-09): counts only. Omitted from to_dict() when
    # no guard ran, so existing hash chains still verify.
    loop_guard: dict[str, Any] | None = None
    # Completed classifier verdict metadata; omitted when absent so prior chain inputs are stable.
    classifier_judge: dict[str, Any] | None = None
    # Task aggregation fields (F-AGT-01), omitted when absent to preserve old chain inputs.
    root_run_id: str | None = None
    retry_count: int = 0
    status: str | None = None
    error_type: str | None = None
    # Residency request, endpoint region, and decision only; omitted when unset.
    data_residency: list[dict[str, Any]] = field(default_factory=list)
    # MCP governance decisions and redaction categories only; never raw tool content.
    mcp_calls: list[dict[str, Any]] = field(default_factory=list)

    @staticmethod
    def now_utc() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def hash_text(text: str) -> str:
        return _sha256(text)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["token_usage"] = self.token_usage.to_dict()
        if not data["tool_calls"]:
            del data["tool_calls"]
        if not data["data_residency"]:
            del data["data_residency"]
        if not data["mcp_calls"]:
            del data["mcp_calls"]
        if data["loop_guard"] is None:
            del data["loop_guard"]
        if data["classifier_judge"] is None:
            del data["classifier_judge"]
        if data["root_run_id"] is None:
            del data["root_run_id"]
        if not data["retry_count"]:
            del data["retry_count"]
        if data["status"] is None:
            del data["status"]
        if data["error_type"] is None:
            del data["error_type"]
        return data

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True)

    def content_hash(self) -> str:
        """Hash of this record's content — used to build the v0.2.0 chain."""
        return _sha256(self.to_json())
