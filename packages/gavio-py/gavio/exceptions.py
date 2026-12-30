"""Gavio exception hierarchy.

All Gavio errors derive from :class:`GavioError` so callers can catch the
whole family with a single ``except``.
"""

from __future__ import annotations

from typing import Any


class GavioError(Exception):
    """Base class for every error raised by Gavio."""


class ConfigurationError(GavioError):
    """Raised when the gateway is misconfigured (e.g. no provider set)."""


class ProviderError(GavioError):
    """Base class for provider-adapter failures."""

    def __init__(
        self,
        message: str = "",
        *,
        status_code: int | None = None,
        provider_request_id: str | None = None,
        retry_after_ms: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = (
            status_code if isinstance(status_code, int) and 100 <= status_code <= 599 else None
        )
        self.provider_request_id = (
            provider_request_id.strip()[:512]
            if isinstance(provider_request_id, str) and provider_request_id.strip()
            else None
        )
        self.retry_after_ms = (
            retry_after_ms
            if isinstance(retry_after_ms, int)
            and not isinstance(retry_after_ms, bool)
            and 0 <= retry_after_ms <= 9_007_199_254_740_991
            else None
        )


class ProviderCancelledError(GavioError):
    """A provider request was cancelled before or after dispatch."""

    def __init__(self, provider_dispatched: bool) -> None:
        self.provider_dispatched = provider_dispatched
        self.cost_assessment = {
            "status": "unknown" if provider_dispatched else "not-applicable",
            "amount": None,
            "amountUsd": None,
            "reason": (
                "provider-acceptance-unknown"
                if provider_dispatched
                else "cancelled-before-provider-dispatch"
            ),
        }
        super().__init__(
            "provider request cancelled after dispatch; spend is unknown"
            if provider_dispatched
            else "provider request cancelled before dispatch"
        )


class MalformedToolCallError(ProviderError):
    """The provider returned a tool call whose arguments are not a JSON object.

    The message names the tool only — never the arguments, which may hold PII.
    """


class ProviderUnavailableError(ProviderError):
    """The provider could not be reached (network / health-check failure)."""


class RateLimitError(ProviderError):
    """The provider returned a rate-limit (HTTP 429) signal."""


class CircuitOpenError(ProviderUnavailableError):
    """The circuit breaker is open; the call was rejected without hitting the provider."""


class ServerError(ProviderError):
    """The provider returned a 5xx server error."""


class TimeoutError(ProviderError):  # noqa: A001 - intentional domain name
    """A request exceeded its configured timeout."""


class PiiBlockedError(GavioError):
    """PiiGuard is in BLOCK mode and detected PII in the request."""

    def __init__(self, entity_types: list[str]) -> None:
        self.entity_types = entity_types
        super().__init__(
            f"Request blocked: PII detected ({', '.join(sorted(set(entity_types)))})"
        )


class ModalitySecurityError(GavioError):
    """A multimodal request could not be scanned or safely masked before dispatch."""


class ResidencyPolicyBlockedError(GavioError):
    """A request's residency selector does not match the provider endpoint."""

    def __init__(
        self,
        requested_residency: str | list[str],
        endpoint_regions: list[dict[str, str]],
        reason: str,
    ) -> None:
        self.requested_residency = requested_residency
        self.endpoint_regions = endpoint_regions
        self.reason = reason
        super().__init__(f"residency policy blocked provider call: {reason}")


class McpGovernanceBlockedError(GavioError):
    """An MCP call was rejected by the configured server allow-list."""

    def __init__(self, server: str | None, tool: str, reason: str) -> None:
        self.server = server
        self.tool = tool
        self.reason = reason
        super().__init__(f"MCP tool {tool!r} blocked by governance policy ({reason})")


class BudgetExceededError(GavioError):
    """A hard budget cap was exceeded. Never swallow this — surface to user."""


class LoopGuardError(GavioError):
    """A loop guard stopped a run that reached one of its limits (F-REL-09).

    The message names the limit and the run's counts, never prompts or tool arguments.
    ``decision`` is the :class:`~gavio.interceptors.reliability.loop_guard.LoopGuardDecision`
    wire dict, for callers that want to react (log, alert, ask a human).
    """

    def __init__(self, message: str, decision: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.decision: dict[str, Any] = dict(decision or {})


class RateLimitExceededError(GavioError):
    """A local rate limit (requests/tokens per minute) was exceeded."""


class ModelNotAllowedError(GavioError):
    """The caller's role is not permitted to use the requested model (RBAC)."""

    def __init__(self, role: str, model: str) -> None:
        self.role = role
        self.model = model
        super().__init__(f"role {role!r} may not use model {model!r}")


class GuardrailViolationError(GavioError):
    """Output failed a guardrail validator with on_failure='error'."""


class ToolRuntimeError(GavioError):
    """Tool Runtime blocked invalid or stale tool context."""


class PromptInjectionError(GavioError):
    """A prompt-injection attempt was detected and the guard is in block mode."""

    def __init__(self, patterns: list[str]) -> None:
        self.patterns = patterns
        super().__init__(f"prompt injection detected: {patterns}")
