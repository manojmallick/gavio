"""Versioned classifier-judge contracts and confidence/fallback policy."""

from __future__ import annotations

import hashlib
import inspect
import json
import math
import re
from collections import OrderedDict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, Protocol, cast

ClassifierAction = Literal["escalate", "fail", "pass_with_flag"]
ClassifierFallbackAction = Literal["fail", "pass_with_flag"]
CLASSIFIER_REQUEST_SCHEMA_VERSION = "gavio.classifier-judge-request.v1"
CLASSIFIER_RESPONSE_SCHEMA_VERSION = "gavio.classifier-judge-response.v1"
CLASSIFIER_RESULT_SCHEMA_VERSION = "gavio.classifier-judge-result.v1"
CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION = "gavio.classifier-judge-batch-response.v1"
CLASSIFIER_JUDGE_CACHE_KEY_SCHEMA_VERSION = "gavio.classifier-judge-cache-key.v1"
CLASSIFIER_RUBRIC_SCHEMA_VERSION = "gavio.classifier-rubric.v1"
CLASSIFIER_RUBRIC_CALIBRATION_REPORT_SCHEMA_VERSION = (
    "gavio.classifier-rubric-calibration-report.v1"
)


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
    rubric_version: str | None = None
    rubric_id: str | None = None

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
        if self.rubric_version is not None and not self.rubric_version.strip():
            raise ValueError("rubricVersion must not be empty")
        if self.rubric_id is not None and not self.rubric_id.strip():
            raise ValueError("rubricId must not be empty")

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
        rubric_version = data.get("rubricVersion", data.get("rubric_version"))
        if rubric_version is not None and not isinstance(rubric_version, str):
            raise ValueError("rubricVersion must be a string")
        rubric_id = data.get("rubricId", data.get("rubric_id"))
        if rubric_id is not None and not isinstance(rubric_id, str):
            raise ValueError("rubricId must be a string")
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
            rubric_version=rubric_version,
            rubric_id=rubric_id,
        )

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "type": "classifier",
            "criteria": self.criteria,
            "confidenceThreshold": self.confidence_threshold,
            "onLowConfidence": self.on_low_confidence,
            "onUnavailable": self.on_unavailable,
            "onEscalationExhausted": self.on_escalation_exhausted,
        }
        if self.rubric_version is not None:
            data["rubricVersion"] = self.rubric_version
        if self.rubric_id is not None:
            data["rubricId"] = self.rubric_id
        return data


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


@dataclass(frozen=True)
class ClassifierJudgeBatchResult:
    """One transient classifier outcome associated with its requested case ID."""

    case_id: str
    response: ClassifierJudgeResponse

    def __post_init__(self) -> None:
        if not isinstance(self.case_id, str) or not self.case_id.strip():
            raise ValueError("classifier batch result caseId must not be empty")
        if not isinstance(self.response, ClassifierJudgeResponse):
            raise ValueError("classifier batch result response is required")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ClassifierJudgeBatchResult:
        case_id = data.get("caseId", data.get("case_id"))
        response = data.get("response")
        if not isinstance(case_id, str) or not isinstance(response, dict):
            raise ValueError("classifier batch result requires caseId and response")
        return cls(case_id, ClassifierJudgeResponse.from_dict(response))

    def to_dict(self) -> dict[str, Any]:
        return {"caseId": self.case_id, "response": self.response.to_dict()}


@dataclass(frozen=True)
class ClassifierJudgeBatchResponse:
    """Versioned response envelope returned by a batch judge adapter."""

    results: tuple[ClassifierJudgeBatchResult, ...]

    def __post_init__(self) -> None:
        results = tuple(self.results)
        if any(not isinstance(result, ClassifierJudgeBatchResult) for result in results):
            raise ValueError("classifier batch response results must contain batch result objects")
        object.__setattr__(self, "results", results)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ClassifierJudgeBatchResponse:
        version = data.get("schemaVersion", data.get("schema_version"))
        if version != CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION:
            raise ValueError(f"unsupported classifier batch response schema: {version}")
        raw_results = data.get("results")
        if not isinstance(raw_results, list):
            raise ValueError("classifier batch response results must be an array")
        parsed_results = []
        for item in raw_results:
            if isinstance(item, ClassifierJudgeBatchResult):
                parsed_results.append(item)
            elif isinstance(item, dict):
                parsed_results.append(ClassifierJudgeBatchResult.from_dict(item))
            else:
                raise ValueError("classifier batch result must be an object")
        return cls(tuple(parsed_results))

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION,
            "results": [result.to_dict() for result in self.results],
        }


class ClassifierJudgeAdapter(Protocol):
    """Common name contract for single-request and batch judge adapters."""

    name: str


class JudgeAdapter(ClassifierJudgeAdapter, Protocol):
    """Adapter contract for a classifier judge backend."""

    def judge(
        self, request: JudgeRequest
    ) -> ClassifierJudgeResponse | dict[str, Any] | Any: ...


class BatchJudgeAdapter(ClassifierJudgeAdapter, Protocol):
    """Optional adapter contract that classifies several requests in one call."""

    def judge_batch(
        self, requests: Sequence[JudgeRequest]
    ) -> ClassifierJudgeBatchResponse | dict[str, Any] | Any: ...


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


@dataclass(frozen=True)
class ClassifierJudgeAuditEntry:
    """Hash references plus metadata only; prompt and response content are never retained."""

    case_id: str
    rubric_id: str | None
    rubric_version: str | None
    prompt_hash: str
    response_hash: str
    result: ClassifierJudgeResult

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": "gavio.classifier-judge-audit.v1",
            "caseId": self.case_id,
            "rubricId": self.rubric_id,
            "rubricVersion": self.rubric_version,
            "result": self.result.to_dict(),
        }


class ClassifierJudgeAuditSink(Protocol):
    """Receives completed classifier decisions for metadata-only audit storage."""

    async def record_judge_verdict(self, entry: ClassifierJudgeAuditEntry) -> None: ...


class ClassifierJudgeCache(Protocol):
    """Store metadata-only classifier results under opaque cache keys."""

    def get(self, key: str) -> ClassifierJudgeResult | None: ...

    def set(self, key: str, result: ClassifierJudgeResult) -> None: ...

    def clear(self) -> None: ...


class InMemoryClassifierJudgeCache:
    """LRU cache of opaque hashes and metadata-only results; unbounded by default."""

    def __init__(self, max_entries: int | None = None) -> None:
        if max_entries is not None and (
            isinstance(max_entries, bool) or not isinstance(max_entries, int) or max_entries < 1
        ):
            raise ValueError("max_entries must be a positive integer")
        self.max_entries = max_entries
        self._entries: OrderedDict[str, ClassifierJudgeResult] = OrderedDict()

    @property
    def size(self) -> int:
        return len(self._entries)

    def get(self, key: str) -> ClassifierJudgeResult | None:
        result = self._entries.get(key)
        if result is not None:
            self._entries.move_to_end(key)
        return result

    def set(self, key: str, result: ClassifierJudgeResult) -> None:
        self._entries.pop(key, None)
        self._entries[key] = result
        while self.max_entries is not None and len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()


@dataclass(frozen=True)
class ClassifierRubricCalibrationCase:
    """One labeled prompt/answer pair used to calibrate a classifier rubric."""

    id: str
    messages: tuple[dict[str, Any], ...]
    response: str
    expected_label: Literal["pass", "fail"]

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("rubric calibration case id must not be empty")
        if not isinstance(self.response, str):
            raise ValueError("rubric calibration response must be a string")
        if self.expected_label not in {"pass", "fail"}:
            raise ValueError("rubric calibration expectedLabel must be pass or fail")
        if not isinstance(self.messages, (list, tuple)) or not self.messages:
            raise ValueError("rubric calibration messages must be a non-empty array")
        if any(
            not isinstance(message, dict)
            or not isinstance(message.get("role"), str)
            or not isinstance(message.get("content"), str)
            for message in self.messages
        ):
            raise ValueError("rubric calibration messages require string role and content fields")
        object.__setattr__(self, "messages", tuple(dict(message) for message in self.messages))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ClassifierRubricCalibrationCase:
        case_id = data.get("id")
        expected_label = data.get("expectedLabel", data.get("expected_label"))
        messages = data.get("messages")
        response = data.get("response")
        if (
            not isinstance(case_id, str)
            or not isinstance(expected_label, str)
            or not isinstance(messages, list)
            or not isinstance(response, str)
        ):
            raise ValueError("rubric calibration case requires messages and response")
        return cls(case_id, tuple(messages), response, expected_label)  # type: ignore[arg-type]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "messages": [dict(message) for message in self.messages],
            "response": self.response,
            "expectedLabel": self.expected_label,
        }


@dataclass(frozen=True)
class ClassifierRubricCalibrationSet:
    """Versioned labeled examples owned by one classifier rubric."""

    id: str
    version: str
    cases: tuple[ClassifierRubricCalibrationCase, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("rubric calibration set id must not be empty")
        if not isinstance(self.version, str) or not self.version.strip():
            raise ValueError("rubric calibration set version must not be empty")
        cases = tuple(self.cases)
        if not cases or any(
            not isinstance(case, ClassifierRubricCalibrationCase) for case in cases
        ):
            raise ValueError("rubric calibration set must contain calibration cases")
        case_ids = [case.id for case in cases]
        if len(set(case_ids)) != len(case_ids):
            raise ValueError("rubric calibration case IDs must be unique")
        labels = {case.expected_label for case in cases}
        if labels != {"pass", "fail"}:
            raise ValueError("rubric calibration set must include expected pass and fail cases")
        object.__setattr__(self, "cases", cases)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ClassifierRubricCalibrationSet:
        set_id = data.get("id")
        version = data.get("version")
        raw_cases = data.get("cases")
        if (
            not isinstance(set_id, str)
            or not isinstance(version, str)
            or not isinstance(raw_cases, list)
        ):
            raise ValueError("rubric calibration set cases must be an array")
        cases = tuple(
            item if isinstance(item, ClassifierRubricCalibrationCase)
            else ClassifierRubricCalibrationCase.from_dict(item)
            for item in raw_cases
        )
        return cls(set_id, version, cases)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "version": self.version,
            "cases": [case.to_dict() for case in self.cases],
        }


@dataclass(frozen=True)
class ClassifierRubric:
    """A versioned classifier policy with a labeled calibration set."""

    id: str
    version: str
    criteria: str
    calibration_set: ClassifierRubricCalibrationSet
    confidence_threshold: float = 0.8
    on_low_confidence: ClassifierAction = "fail"
    on_unavailable: ClassifierFallbackAction = "fail"
    on_escalation_exhausted: ClassifierFallbackAction = "fail"

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("classifier rubric id must not be empty")
        if not isinstance(self.version, str) or not self.version.strip():
            raise ValueError("classifier rubric version must not be empty")
        if not isinstance(self.calibration_set, ClassifierRubricCalibrationSet):
            raise ValueError("classifier rubric calibrationSet is required")
        self.judge_config()

    def judge_config(self) -> ClassifierJudgeConfig:
        return ClassifierJudgeConfig(
            criteria=self.criteria,
            confidence_threshold=self.confidence_threshold,
            on_low_confidence=self.on_low_confidence,
            on_unavailable=self.on_unavailable,
            on_escalation_exhausted=self.on_escalation_exhausted,
            rubric_version=self.version,
            rubric_id=self.id,
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ClassifierRubric:
        if data.get("schemaVersion") != CLASSIFIER_RUBRIC_SCHEMA_VERSION:
            raise ValueError(f"unsupported classifier rubric schema: {data.get('schemaVersion')}")
        rubric_id = data.get("id")
        version = data.get("version")
        criteria = data.get("criteria")
        calibration_set = data.get("calibrationSet", data.get("calibration_set"))
        if (
            not isinstance(rubric_id, str)
            or not isinstance(version, str)
            or not isinstance(criteria, str)
        ):
            raise ValueError("classifier rubric requires string id, version, and criteria")
        if not isinstance(calibration_set, dict):
            raise ValueError("classifier rubric calibrationSet must be an object")
        threshold = data.get("confidenceThreshold", data.get("confidence_threshold", 0.8))
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
            raise ValueError("classifier rubric confidenceThreshold must be a number")
        return cls(
            id=rubric_id,
            version=version,
            criteria=criteria,
            calibration_set=ClassifierRubricCalibrationSet.from_dict(calibration_set),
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
        config = self.judge_config().to_dict()
        return {
            "schemaVersion": CLASSIFIER_RUBRIC_SCHEMA_VERSION,
            "id": self.id,
            "version": self.version,
            "criteria": self.criteria,
            "confidenceThreshold": config["confidenceThreshold"],
            "onLowConfidence": config["onLowConfidence"],
            "onUnavailable": config["onUnavailable"],
            "onEscalationExhausted": config["onEscalationExhausted"],
            "calibrationSet": self.calibration_set.to_dict(),
        }


@dataclass(frozen=True)
class ClassifierRubricCalibrationCaseResult:
    """Metadata-only outcome for one calibration example."""

    id: str
    expected_label: Literal["pass", "fail"]
    actual_label: Literal["pass", "fail"] | None
    confidence: float | None
    availability: Literal["available", "unavailable"]
    passed: bool
    flags: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "expectedLabel": self.expected_label,
            "actualLabel": self.actual_label,
            "confidence": self.confidence,
            "availability": self.availability,
            "passed": self.passed,
            "flags": list(self.flags),
        }


@dataclass(frozen=True)
class ClassifierRubricCalibrationReport:
    """Metadata-only report for a versioned rubric calibration run."""

    rubric_id: str
    rubric_version: str
    calibration_set_id: str
    calibration_set_version: str
    cases: tuple[ClassifierRubricCalibrationCaseResult, ...]

    @property
    def total_cases(self) -> int:
        return len(self.cases)

    @property
    def passed_cases(self) -> int:
        return sum(1 for case in self.cases if case.passed)

    @property
    def failed_cases(self) -> int:
        return self.total_cases - self.passed_cases

    @property
    def passed(self) -> bool:
        return self.failed_cases == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": CLASSIFIER_RUBRIC_CALIBRATION_REPORT_SCHEMA_VERSION,
            "rubricId": self.rubric_id,
            "rubricVersion": self.rubric_version,
            "calibrationSetId": self.calibration_set_id,
            "calibrationSetVersion": self.calibration_set_version,
            "totalCases": self.total_cases,
            "passedCases": self.passed_cases,
            "failedCases": self.failed_cases,
            "passed": self.passed,
            "cases": [case.to_dict() for case in self.cases],
        }


class ClassifierJudge:
    """Run adapters in order, retry unavailable backends, and escalate uncertainty."""

    def __init__(
        self,
        adapters: Iterable[ClassifierJudgeAdapter] = (),
        *,
        cache: ClassifierJudgeCache | None = None,
        audit_sink: ClassifierJudgeAuditSink | None = None,
    ) -> None:
        self.adapters = tuple(adapters)
        self.cache = cache if cache is not None else InMemoryClassifierJudgeCache()
        self.audit_sink = audit_sink
        for adapter in self.adapters:
            name = getattr(adapter, "name", None)
            if not isinstance(name, str) or not name.strip():
                raise ValueError("judge adapters require a non-empty name")
            if not callable(getattr(adapter, "judge_batch", None)) and not callable(
                getattr(adapter, "judge", None)
            ):
                raise ValueError("judge adapters require judge or judge_batch")

    async def evaluate(
        self,
        request: JudgeRequest,
        config: ClassifierJudgeConfig,
    ) -> ClassifierJudgeResult:
        return (await self.evaluate_batch((request,), (config,)))[0]

    async def calibrate(
        self, rubric: ClassifierRubric
    ) -> ClassifierRubricCalibrationReport:
        """Run the rubric's labeled calibration set through this judge's adapters."""
        if not isinstance(rubric, ClassifierRubric):
            raise TypeError("calibrate requires a ClassifierRubric")
        requests = tuple(
            JudgeRequest(
                case_id=case.id,
                template_id=rubric.id,
                template_version=rubric.version,
                messages=case.messages,
                criteria=rubric.criteria,
                response=case.response,
            )
            for case in rubric.calibration_set.cases
        )
        config = rubric.judge_config()
        results = await self.evaluate_batch(requests, (config,) * len(requests))
        cases = tuple(
            ClassifierRubricCalibrationCaseResult(
                id=calibration_case.id,
                expected_label=calibration_case.expected_label,
                actual_label=result.label,
                confidence=result.confidence,
                availability=result.availability,
                passed=(
                    result.availability == "available"
                    and result.label == calibration_case.expected_label
                    and "low_confidence" not in result.flags
                ),
                flags=result.flags,
            )
            for calibration_case, result in zip(rubric.calibration_set.cases, results, strict=True)
        )
        return ClassifierRubricCalibrationReport(
            rubric_id=rubric.id,
            rubric_version=rubric.version,
            calibration_set_id=rubric.calibration_set.id,
            calibration_set_version=rubric.calibration_set.version,
            cases=cases,
        )

    def clear_cache(self) -> None:
        """Clear this judge's configured cache."""
        self.cache.clear()

    async def evaluate_batch(
        self,
        requests: Sequence[JudgeRequest],
        configs: Sequence[ClassifierJudgeConfig],
    ) -> list[ClassifierJudgeResult]:
        """Evaluate a suite's classifier cases and batch adapters that support it."""
        request_list = tuple(requests)
        config_list = tuple(configs)
        if len(request_list) != len(config_list):
            raise ValueError("classifier batch requests and configs must have the same length")
        case_ids = [request.case_id for request in request_list]
        if len(set(case_ids)) != len(case_ids):
            raise ValueError("classifier batch request case IDs must be unique")
        if not request_list:
            return []

        states = []
        for request, config in zip(request_list, config_list, strict=True):
            cache_key = _classifier_judge_cache_key(request, config, self.adapters)
            states.append(
                _ClassifierJudgeState(
                    request,
                    config,
                    cache_key=cache_key,
                    result=self.cache.get(cache_key),
                )
            )
        for adapter in self.adapters:
            pending = [state for state in states if state.result is None]
            if not pending:
                break

            batch_method = getattr(adapter, "judge_batch", None)
            if callable(batch_method):
                for state in pending:
                    state.attempts += 1
                try:
                    raw_response = batch_method(tuple(state.request for state in pending))
                    if inspect.isawaitable(raw_response):
                        raw_response = await raw_response
                except JudgeUnavailableError:
                    for state in pending:
                        state.had_unavailable = True
                    continue

                try:
                    response_map = _classifier_batch_response_map(
                        raw_response,
                        {state.request.case_id for state in pending},
                    )
                except (AttributeError, KeyError, TypeError, ValueError):
                    for state in pending:
                        state.had_unavailable = True
                    continue
                for state in pending:
                    _apply_classifier_response(
                        state,
                        response_map[state.request.case_id],
                        adapter.name,
                    )
                continue

            single_method = cast(JudgeAdapter, adapter).judge
            for state in pending:
                state.attempts += 1
                try:
                    raw_response = single_method(state.request)
                    if inspect.isawaitable(raw_response):
                        raw_response = await raw_response
                except JudgeUnavailableError:
                    state.had_unavailable = True
                    continue
                response = (
                    raw_response
                    if isinstance(raw_response, ClassifierJudgeResponse)
                    else ClassifierJudgeResponse.from_dict(raw_response)
                )
                _apply_classifier_response(state, response, adapter.name)

        for state in states:
            if state.result is None:
                if state.last_response is not None:
                    state.result = _low_confidence_result(
                        state.last_response,
                        state.config,
                        action=state.config.on_escalation_exhausted,
                        attempts=state.attempts,
                        adapter=state.last_adapter,
                        escalated=state.escalated,
                        had_unavailable=state.had_unavailable,
                    )
                else:
                    action = state.config.on_unavailable
                    state.result = ClassifierJudgeResult(
                        label=None,
                        confidence=None,
                        confidence_threshold=state.config.confidence_threshold,
                        action=action,
                        availability="unavailable",
                        passed=action == "pass_with_flag",
                        attempts=state.attempts,
                        adapter=None,
                        escalated=state.escalated,
                        flags=("judge_unavailable",),
                    )
            if state.result is not None and _cacheable_result(state.result):
                self.cache.set(state.cache_key, state.result)
        if self.audit_sink is not None:
            for state in states:
                assert state.result is not None
                await self.audit_sink.record_judge_verdict(
                    ClassifierJudgeAuditEntry(
                        case_id=state.request.case_id,
                        rubric_id=state.config.rubric_id,
                        rubric_version=state.config.rubric_version,
                        prompt_hash=hashlib.sha256(
                            _canonical_json(state.request.to_dict()).encode("utf-8")
                        ).hexdigest(),
                        response_hash=hashlib.sha256(
                            _canonical_json(state.result.to_dict()).encode("utf-8")
                        ).hexdigest(),
                        result=state.result,
                    )
                )
        return [state.result for state in states if state.result is not None]


@dataclass
class _ClassifierJudgeState:
    request: JudgeRequest
    config: ClassifierJudgeConfig
    cache_key: str
    attempts: int = 0
    escalated: bool = False
    had_unavailable: bool = False
    last_response: ClassifierJudgeResponse | None = None
    last_adapter: str | None = None
    result: ClassifierJudgeResult | None = None


def _apply_classifier_response(
    state: _ClassifierJudgeState,
    response: ClassifierJudgeResponse,
    adapter: str,
) -> None:
    state.last_response = response
    state.last_adapter = adapter
    if response.confidence >= state.config.confidence_threshold:
        state.result = ClassifierJudgeResult(
            label=response.label,
            confidence=response.confidence,
            confidence_threshold=state.config.confidence_threshold,
            action="escalate" if state.escalated else response.label,
            availability="available",
            passed=response.label == "pass",
            attempts=state.attempts,
            adapter=adapter,
            escalated=state.escalated,
            flags=("judge_unavailable",) if state.had_unavailable else (),
        )
    elif state.config.on_low_confidence != "escalate":
        state.result = _low_confidence_result(
            response,
            state.config,
            action=state.config.on_low_confidence,
            attempts=state.attempts,
            adapter=adapter,
            escalated=state.escalated,
            had_unavailable=state.had_unavailable,
        )
    else:
        state.escalated = True


def _classifier_batch_response_map(
    raw_response: ClassifierJudgeBatchResponse | dict[str, Any],
    expected_case_ids: set[str],
) -> dict[str, ClassifierJudgeResponse]:
    batch = (
        raw_response
        if isinstance(raw_response, ClassifierJudgeBatchResponse)
        else ClassifierJudgeBatchResponse.from_dict(raw_response)
    )
    response_map: dict[str, ClassifierJudgeResponse] = {}
    for item in batch.results:
        if item.case_id not in expected_case_ids or item.case_id in response_map:
            raise ValueError("classifier batch response case IDs do not match requests")
        response_map[item.case_id] = item.response
    if response_map.keys() != expected_case_ids:
        raise ValueError("classifier batch response case IDs do not match requests")
    return response_map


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


def _classifier_judge_cache_key(
    request: JudgeRequest,
    config: ClassifierJudgeConfig,
    adapters: Sequence[ClassifierJudgeAdapter],
) -> str:
    rubric_version = config.rubric_version or (
        "criteria-sha256:" + hashlib.sha256(config.criteria.encode("utf-8")).hexdigest()
    )
    payload = {
        "schemaVersion": CLASSIFIER_JUDGE_CACHE_KEY_SCHEMA_VERSION,
        "adapterNames": [adapter.name for adapter in adapters],
        "adapterModes": [
            "batch" if callable(getattr(adapter, "judge_batch", None)) else "single"
            for adapter in adapters
        ],
        "caseId": request.case_id,
        "templateId": request.template_id,
        "templateVersion": request.template_version,
        "messages": [dict(message) for message in request.messages],
        "response": request.response,
        "criteria": request.criteria,
        "rubricCriteria": config.criteria,
        "rubricVersion": rubric_version,
        "policy": {
            "confidenceThreshold": config.confidence_threshold,
            "onLowConfidence": config.on_low_confidence,
            "onUnavailable": config.on_unavailable,
            "onEscalationExhausted": config.on_escalation_exhausted,
        },
    }
    canonical = _canonical_json(payload)
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _canonical_json(value: Any) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("canonical JSON cannot represent NaN or Infinity")
        if value == int(value):
            return str(int(value))
        text = repr(value)
        return format(Decimal(text), "f") if "e" in text.lower() else text
    if isinstance(value, dict):
        items = sorted((str(key), item) for key, item in value.items())
        return "{" + ",".join(
            f"{json.dumps(key, ensure_ascii=False)}:{_canonical_json(item)}"
            for key, item in items
        ) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_canonical_json(item) for item in value) + "]"
    raise TypeError(f"cannot canonicalize {type(value).__name__}")


def _cacheable_result(result: ClassifierJudgeResult | None) -> bool:
    return (
        result is not None
        and result.availability == "available"
        and "judge_unavailable" not in result.flags
    )
CRITERIA_REQUEST_SCHEMA_VERSION = "gavio.criteria-judge-request.v1"
CRITERIA_RESPONSE_SCHEMA_VERSION = "gavio.criteria-judge-response.v1"
CRITERIA_RESULT_SCHEMA_VERSION = "gavio.criteria-judge-result.v1"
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
    task_record: Mapping[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "schemaVersion": "gavio.criteria-judge-request.v1",
            "caseId": self.case_id,
            "templateId": self.template_id,
            "templateVersion": self.template_version,
            "messages": [dict(message) for message in self.messages],
            "criteria": [criterion.to_dict() for criterion in self.criteria],
            "response": self.response,
        }
        if self.task_record is not None:
            data["taskRecord"] = dict(self.task_record)
        return data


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
class TaskJudgeResult:
    """Metadata-safe criteria verdict linked to one root task record."""

    task_record_root_run_id: str | None
    criteria_judge: CriteriaJudgeResult | None
    reason: str | None = None

    @property
    def passed(self) -> bool:
        return self.criteria_judge is not None and self.criteria_judge.passed

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "schemaVersion": "gavio.task-judge-result.v1",
            "taskRecordRootRunId": self.task_record_root_run_id,
            "passed": self.passed,
        }
        if self.criteria_judge is not None:
            data["criteriaJudge"] = self.criteria_judge.to_dict()
        if self.reason is not None:
            data["reason"] = self.reason
        return data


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
    sources.extend(_task_record_strings(request.task_record))
    safe_reason = reason
    for source in sorted({item for item in sources if item}, key=len, reverse=True):
        safe_reason = safe_reason.replace(source, "[redacted]")
    return safe_reason


def _task_record_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, Mapping):
        result: list[str] = []
        for key, item in value.items():
            result.extend(_task_record_strings(key))
            result.extend(_task_record_strings(item))
        return result
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        result = []
        for item in value:
            result.extend(_task_record_strings(item))
        return result
    return []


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
