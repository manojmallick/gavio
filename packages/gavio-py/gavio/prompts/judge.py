"""Versioned classifier-judge contracts and confidence/fallback policy."""

from __future__ import annotations

import inspect
import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

ClassifierAction = Literal["escalate", "fail", "pass_with_flag"]
ClassifierFallbackAction = Literal["fail", "pass_with_flag"]
CLASSIFIER_REQUEST_SCHEMA_VERSION = "gavio.classifier-judge-request.v1"
CLASSIFIER_RESPONSE_SCHEMA_VERSION = "gavio.classifier-judge-response.v1"
CLASSIFIER_RESULT_SCHEMA_VERSION = "gavio.classifier-judge-result.v1"


class JudgeUnavailableError(Exception):
    """Raised by an adapter when its backend cannot provide a judgment."""


@dataclass(frozen=True)
class ClassifierJudgeConfig:
    """Per-case classifier policy. Criteria are sent to the adapter, never reported."""

    criteria: str
    confidence_threshold: float = 0.8
    on_low_confidence: ClassifierAction = "fail"
    on_unavailable: ClassifierFallbackAction = "fail"
    on_escalation_exhausted: ClassifierFallbackAction = "fail"

    def __post_init__(self) -> None:
        if not self.criteria.strip():
            raise ValueError("classifier judge criteria must not be empty")
        if (
            isinstance(self.confidence_threshold, bool)
            or not math.isfinite(self.confidence_threshold)
            or not 0 <= self.confidence_threshold <= 1
        ):
            raise ValueError("classifier confidenceThreshold must be between 0 and 1")
        if self.on_low_confidence not in {"escalate", "fail", "pass_with_flag"}:
            raise ValueError("onLowConfidence must be escalate, fail, or pass_with_flag")
        if self.on_unavailable not in {"fail", "pass_with_flag"}:
            raise ValueError("onUnavailable must be fail or pass_with_flag")
        if self.on_escalation_exhausted not in {"fail", "pass_with_flag"}:
            raise ValueError("onEscalationExhausted must be fail or pass_with_flag")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ClassifierJudgeConfig:
        if data.get("type", "classifier") != "classifier":
            raise ValueError("only classifier judge cases are supported")
        criteria = data.get("criteria")
        threshold = data.get("confidenceThreshold", data.get("confidence_threshold", 0.8))
        if not isinstance(criteria, str):
            raise ValueError("classifier judge criteria must be a string")
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
            raise ValueError("classifier confidenceThreshold must be a number")
        return cls(
            criteria=criteria,
            confidence_threshold=float(threshold),
            on_low_confidence=str(
                data.get("onLowConfidence", data.get("on_low_confidence", "fail"))
            ),  # type: ignore[arg-type]
            on_unavailable=str(
                data.get("onUnavailable", data.get("on_unavailable", "fail"))
            ),  # type: ignore[arg-type]
            on_escalation_exhausted=str(data.get(
                "onEscalationExhausted",
                data.get("on_escalation_exhausted", "fail"),
            )),  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": "classifier",
            "criteria": self.criteria,
            "confidenceThreshold": self.confidence_threshold,
            "onLowConfidence": self.on_low_confidence,
            "onUnavailable": self.on_unavailable,
            "onEscalationExhausted": self.on_escalation_exhausted,
        }


@dataclass(frozen=True)
class JudgeRequest:
    """Transient judge input. Do not write this object to an eval report or log."""

    case_id: str
    template_id: str
    template_version: str
    messages: tuple[dict[str, Any], ...]
    criteria: str
    response: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": CLASSIFIER_REQUEST_SCHEMA_VERSION,
            "caseId": self.case_id,
            "templateId": self.template_id,
            "templateVersion": self.template_version,
            "messages": [dict(message) for message in self.messages],
            "criteria": self.criteria,
            "response": self.response,
            "labels": ["pass", "fail"],
        }


@dataclass(frozen=True)
class ClassifierJudgeResponse:
    """Fixed-answer-space classifier response returned by a judge adapter."""

    label: Literal["pass", "fail"]
    confidence: float

    def __post_init__(self) -> None:
        if self.label not in {"pass", "fail"}:
            raise ValueError("classifier judge label must be pass or fail")
        if (
            isinstance(self.confidence, bool)
            or not math.isfinite(self.confidence)
            or not 0 <= self.confidence <= 1
        ):
            raise ValueError("classifier confidence must be between 0 and 1")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ClassifierJudgeResponse:
        version = data.get("schemaVersion", data.get("schema_version"))
        if version != CLASSIFIER_RESPONSE_SCHEMA_VERSION:
            raise ValueError(f"unsupported classifier judge response schema: {version}")
        confidence = data.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
            raise ValueError("classifier confidence must be a number")
        return cls(label=str(data["label"]), confidence=float(confidence))  # type: ignore[arg-type]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": CLASSIFIER_RESPONSE_SCHEMA_VERSION,
            "label": self.label,
            "confidence": self.confidence,
        }


class JudgeAdapter(Protocol):
    """Adapter contract for a classifier judge backend."""

    name: str

    def judge(
        self, request: JudgeRequest
    ) -> ClassifierJudgeResponse | dict[str, Any] | Any: ...


@dataclass(frozen=True)
class ClassifierJudgeResult:
    """Metadata-only classifier decision stored on an eval case result."""

    label: Literal["pass", "fail"] | None
    confidence: float | None
    confidence_threshold: float
    action: Literal["pass", "fail", "escalate", "pass_with_flag"]
    availability: Literal["available", "unavailable"]
    passed: bool
    attempts: int
    adapter: str | None
    escalated: bool
    flags: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": CLASSIFIER_RESULT_SCHEMA_VERSION,
            "label": self.label,
            "confidence": self.confidence,
            "confidenceThreshold": self.confidence_threshold,
            "action": self.action,
            "availability": self.availability,
            "passed": self.passed,
            "attempts": self.attempts,
            "adapter": self.adapter,
            "escalated": self.escalated,
            "flags": list(self.flags),
        }


class ClassifierJudge:
    """Run adapters in order, retry unavailable backends, and escalate uncertainty."""

    def __init__(self, adapters: Iterable[JudgeAdapter] = ()) -> None:
        self.adapters = tuple(adapters)
        for adapter in self.adapters:
            name = getattr(adapter, "name", None)
            if not isinstance(name, str) or not name.strip():
                raise ValueError("judge adapters require a non-empty name")

    async def evaluate(
        self,
        request: JudgeRequest,
        config: ClassifierJudgeConfig,
    ) -> ClassifierJudgeResult:
        attempts = 0
        escalated = False
        had_unavailable = False
        last_response: ClassifierJudgeResponse | None = None
        last_adapter: str | None = None

        for adapter in self.adapters:
            attempts += 1
            try:
                raw_response = adapter.judge(request)
                if inspect.isawaitable(raw_response):
                    raw_response = await raw_response
            except JudgeUnavailableError:
                had_unavailable = True
                continue

            response = (
                raw_response
                if isinstance(raw_response, ClassifierJudgeResponse)
                else ClassifierJudgeResponse.from_dict(raw_response)
            )
            last_response = response
            last_adapter = adapter.name

            # Equality is decisive: confidence at the configured threshold is accepted.
            if response.confidence >= config.confidence_threshold:
                return ClassifierJudgeResult(
                    label=response.label,
                    confidence=response.confidence,
                    confidence_threshold=config.confidence_threshold,
                    action="escalate" if escalated else response.label,
                    availability="available",
                    passed=response.label == "pass",
                    attempts=attempts,
                    adapter=last_adapter,
                    escalated=escalated,
                    flags=("judge_unavailable",) if had_unavailable else (),
                )

            if config.on_low_confidence != "escalate":
                return _low_confidence_result(
                    response,
                    config,
                    action=config.on_low_confidence,
                    attempts=attempts,
                    adapter=last_adapter,
                    escalated=escalated,
                    had_unavailable=had_unavailable,
                )

            escalated = True

        if last_response is not None:
            return _low_confidence_result(
                last_response,
                config,
                action=config.on_escalation_exhausted,
                attempts=attempts,
                adapter=last_adapter,
                escalated=escalated,
                had_unavailable=had_unavailable,
            )

        action = config.on_unavailable
        return ClassifierJudgeResult(
            label=None,
            confidence=None,
            confidence_threshold=config.confidence_threshold,
            action=action,
            availability="unavailable",
            passed=action == "pass_with_flag",
            attempts=attempts,
            adapter=None,
            escalated=escalated,
            flags=("judge_unavailable",),
        )


def _low_confidence_result(
    response: ClassifierJudgeResponse,
    config: ClassifierJudgeConfig,
    *,
    action: ClassifierFallbackAction,
    attempts: int,
    adapter: str | None,
    escalated: bool,
    had_unavailable: bool,
) -> ClassifierJudgeResult:
    return ClassifierJudgeResult(
        label=response.label,
        confidence=response.confidence,
        confidence_threshold=config.confidence_threshold,
        action=action,
        availability="available",
        passed=action == "pass_with_flag",
        attempts=attempts,
        adapter=adapter,
        escalated=escalated,
        flags=("low_confidence", "judge_unavailable") if had_unavailable else ("low_confidence",),
    )
