"""Versioned classifier-judge contracts and confidence/fallback policy."""

from __future__ import annotations

import inspect
import math
import re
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


_CRITERION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_MAX_CRITERION_REASON_LENGTH = 240


@dataclass(frozen=True)
class CriteriaJudgeCriterion:
    """One named rubric point. Criterion text is sent to the adapter, never reported."""

    id: str
    text: str

    def __post_init__(self) -> None:
        if not _CRITERION_ID.fullmatch(self.id):
            raise ValueError("criterion id must be 1-128 identifier characters")
        if not self.text.strip():
            raise ValueError("criterion text must not be empty")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CriteriaJudgeCriterion:
        criterion_id = data.get("id")
        text = data.get("text")
        if not isinstance(criterion_id, str) or not isinstance(text, str):
            raise ValueError("criteria require string id and text fields")
        return cls(id=criterion_id, text=text)

    def to_dict(self) -> dict[str, str]:
        return {"id": self.id, "text": self.text}


@dataclass(frozen=True)
class CriteriaJudgeConfig:
    """Per-case rubric policy for criteria-based judging."""

    criteria: tuple[CriteriaJudgeCriterion, ...]

    def __post_init__(self) -> None:
        if not self.criteria:
            raise ValueError("criteria judge requires at least one criterion")
        ids = [criterion.id for criterion in self.criteria]
        if len(ids) != len(set(ids)):
            raise ValueError("criteria judge criterion ids must be unique")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CriteriaJudgeConfig:
        if data.get("type") != "criteria":
            raise ValueError("criteria judge type must be criteria")
        raw_criteria = data.get("criteria")
        if not isinstance(raw_criteria, list):
            raise ValueError("criteria judge criteria must be a list")
        if any(not isinstance(item, dict) for item in raw_criteria):
            raise ValueError("criteria judge criteria must contain objects")
        return cls(tuple(CriteriaJudgeCriterion.from_dict(item) for item in raw_criteria))

    def to_dict(self) -> dict[str, Any]:
        return {"type": "criteria", "criteria": [item.to_dict() for item in self.criteria]}


@dataclass(frozen=True)
class CriteriaJudgeRequest:
    """Transient criteria-judge input; do not write it to reports or logs."""

    case_id: str
    template_id: str
    template_version: str
    messages: tuple[dict[str, Any], ...]
    criteria: tuple[CriteriaJudgeCriterion, ...]
    response: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": "gavio.criteria-judge-request.v1",
            "caseId": self.case_id,
            "templateId": self.template_id,
            "templateVersion": self.template_version,
            "messages": [dict(message) for message in self.messages],
            "criteria": [criterion.to_dict() for criterion in self.criteria],
            "response": self.response,
        }


@dataclass(frozen=True)
class CriteriaJudgeVerdict:
    """One adapter verdict for a requested criterion."""

    criterion_id: str
    verdict: Literal["pass", "fail"]
    reason: str

    def __post_init__(self) -> None:
        if not _CRITERION_ID.fullmatch(self.criterion_id):
            raise ValueError("criterionId must be 1-128 identifier characters")
        if self.verdict not in {"pass", "fail"}:
            raise ValueError("criterion verdict must be pass or fail")
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError("criterion reason must not be empty")
        if len(self.reason) > _MAX_CRITERION_REASON_LENGTH:
            raise ValueError("criterion reason must be at most 240 characters")
        if any(not char.isprintable() and char not in "\t\n\r" for char in self.reason):
            raise ValueError("criterion reason contains an invalid control character")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CriteriaJudgeVerdict:
        criterion_id = data.get("criterionId", data.get("criterion_id"))
        verdict = data.get("verdict")
        reason = data.get("reason")
        if not isinstance(criterion_id, str) or not isinstance(reason, str):
            raise ValueError("criterion result requires string criterionId and reason")
        return cls(criterion_id=criterion_id, verdict=verdict, reason=reason)  # type: ignore[arg-type]

    def to_dict(self) -> dict[str, Any]:
        return {
            "criterionId": self.criterion_id,
            "verdict": self.verdict,
            "passed": self.verdict == "pass",
            "reason": self.reason,
        }


@dataclass(frozen=True)
class CriteriaJudgeResponse:
    """Structured per-criterion output from a criteria judge adapter."""

    results: tuple[CriteriaJudgeVerdict, ...]

    def __post_init__(self) -> None:
        ids = [result.criterion_id for result in self.results]
        if len(ids) != len(set(ids)):
            raise ValueError("criteria judge response contains duplicate criterion ids")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CriteriaJudgeResponse:
        version = data.get("schemaVersion", data.get("schema_version"))
        if version != "gavio.criteria-judge-response.v1":
            raise ValueError(f"unsupported criteria judge response schema: {version}")
        raw_results = data.get("results")
        if not isinstance(raw_results, list):
            raise ValueError("criteria judge response results must be a list")
        if any(not isinstance(item, dict) for item in raw_results):
            raise ValueError("criteria judge response results must contain objects")
        return cls(tuple(CriteriaJudgeVerdict.from_dict(item) for item in raw_results))

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": "gavio.criteria-judge-response.v1",
            "results": [
                {
                    "criterionId": result.criterion_id,
                    "verdict": result.verdict,
                    "reason": result.reason,
                }
                for result in self.results
            ],
        }


class CriteriaJudgeAdapter(Protocol):
    """Adapter contract for criteria-based judge backends."""

    name: str

    def judge(
        self, request: CriteriaJudgeRequest
    ) -> CriteriaJudgeResponse | dict[str, Any] | Any: ...


@dataclass(frozen=True)
class CriteriaJudgeResult:
    """Metadata-only per-criterion verdicts stored on an eval case result."""

    results: tuple[CriteriaJudgeVerdict | CriteriaJudgeUnavailable, ...]
    passed: bool
    availability: Literal["available", "unavailable"]
    attempts: int
    adapter: str | None
    flags: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": "gavio.criteria-judge-result.v1",
            "results": [result.to_dict() for result in self.results],
            "passed": self.passed,
            "availability": self.availability,
            "attempts": self.attempts,
            "adapter": self.adapter,
            "flags": list(self.flags),
        }


@dataclass(frozen=True)
class CriteriaJudgeUnavailable:
    """A rubric point that could not be evaluated because all adapters were unavailable."""

    criterion_id: str
    verdict: Literal["unavailable"] = "unavailable"
    reason: str = "Judge backend unavailable"

    def to_dict(self) -> dict[str, Any]:
        return {
            "criterionId": self.criterion_id,
            "verdict": self.verdict,
            "passed": False,
            "reason": self.reason,
        }


class CriteriaJudge:
    """Run criteria adapters in order, falling back only when a backend is unavailable."""

    def __init__(self, adapters: Iterable[CriteriaJudgeAdapter] = ()) -> None:
        self.adapters = tuple(adapters)
        for adapter in self.adapters:
            name = getattr(adapter, "name", None)
            if not isinstance(name, str) or not name.strip():
                raise ValueError("criteria judge adapters require a non-empty name")

    async def evaluate(
        self,
        request: CriteriaJudgeRequest,
        config: CriteriaJudgeConfig,
    ) -> CriteriaJudgeResult:
        attempts = 0
        had_unavailable = False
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
                if isinstance(raw_response, CriteriaJudgeResponse)
                else CriteriaJudgeResponse.from_dict(raw_response)
            )
            requested_ids = [criterion.id for criterion in config.criteria]
            returned_ids = [result.criterion_id for result in response.results]
            if len(returned_ids) != len(requested_ids) or set(returned_ids) != set(requested_ids):
                raise ValueError(
                    "criteria judge response must include each requested criterion exactly once"
                )
            by_id = {result.criterion_id: result for result in response.results}
            results = tuple(
                CriteriaJudgeVerdict(
                    criterion_id=result.criterion_id,
                    verdict=result.verdict,
                    reason=_sanitize_criteria_reason(result.reason, request, config),
                )
                for criterion_id in requested_ids
                for result in (by_id[criterion_id],)
            )
            return CriteriaJudgeResult(
                results=results,
                passed=all(result.verdict == "pass" for result in results),
                availability="available",
                attempts=attempts,
                adapter=adapter.name,
                flags=("judge_unavailable",) if had_unavailable else (),
            )

        unavailable = tuple(
            CriteriaJudgeUnavailable(criterion.id) for criterion in config.criteria
        )
        return CriteriaJudgeResult(
            results=unavailable,
            passed=False,
            availability="unavailable",
            attempts=attempts,
            adapter=None,
            flags=("judge_unavailable",),
        )


def _sanitize_criteria_reason(
    reason: str,
    request: CriteriaJudgeRequest,
    config: CriteriaJudgeConfig,
) -> str:
    sources = [criterion.text for criterion in config.criteria]
    sources.extend(
        str(message["content"])
        for message in request.messages
        if isinstance(message.get("content"), str)
    )
    sources.append(request.response)
    safe_reason = reason
    for source in sorted({item for item in sources if item}, key=len, reverse=True):
        safe_reason = safe_reason.replace(source, "[redacted]")
    return safe_reason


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
