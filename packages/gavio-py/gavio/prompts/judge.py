"""Versioned classifier-judge contracts and confidence/fallback policy."""

from __future__ import annotations

import hashlib
import inspect
import json
import math
from collections import OrderedDict
from collections.abc import Iterable, Sequence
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


class ClassifierJudge:
    """Run adapters in order, retry unavailable backends, and escalate uncertainty."""

    def __init__(
        self,
        adapters: Iterable[ClassifierJudgeAdapter] = (),
        *,
        cache: ClassifierJudgeCache | None = None,
    ) -> None:
        self.adapters = tuple(adapters)
        self.cache = cache if cache is not None else InMemoryClassifierJudgeCache()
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
