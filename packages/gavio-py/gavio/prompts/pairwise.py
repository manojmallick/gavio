"""Pairwise prompt-version judge contracts and randomized comparison."""

from __future__ import annotations

import inspect
import secrets
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from .judge import JudgeUnavailableError

PairwisePreference = Literal["first", "second", "tie"]
PairwiseWinner = Literal["candidate", "baseline", "tie"]
PairwiseOrder = Literal["first", "second"]
PAIRWISE_REQUEST_SCHEMA_VERSION = "gavio.pairwise-judge-request.v1"
PAIRWISE_RESPONSE_SCHEMA_VERSION = "gavio.pairwise-judge-response.v1"
PAIRWISE_RESULT_SCHEMA_VERSION = "gavio.pairwise-judge-result.v1"


@dataclass(frozen=True)
class PairwiseJudgeConfig:
    """Per-case pairwise policy. The criteria is sent to the judge, never reported."""

    criteria: str

    def __post_init__(self) -> None:
        if not isinstance(self.criteria, str) or not self.criteria.strip():
            raise ValueError("pairwise judge criteria must not be empty")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PairwiseJudgeConfig:
        if data.get("type") != "pairwise":
            raise ValueError("pairwise judge type must be pairwise")
        criteria = data.get("criteria")
        if not isinstance(criteria, str):
            raise ValueError("pairwise judge criteria must be a string")
        return cls(criteria)

    def to_dict(self) -> dict[str, str]:
        return {"type": "pairwise", "criteria": self.criteria}


@dataclass(frozen=True)
class PairwiseJudgeRequest:
    """Transient randomized judge input; it contains response content and must not be logged."""

    case_id: str
    template_id: str
    messages: tuple[dict[str, Any], ...]
    criteria: str
    first_response: str
    second_response: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": PAIRWISE_REQUEST_SCHEMA_VERSION,
            "caseId": self.case_id,
            "templateId": self.template_id,
            "messages": [dict(message) for message in self.messages],
            "criteria": self.criteria,
            "firstResponse": self.first_response,
            "secondResponse": self.second_response,
        }


@dataclass(frozen=True)
class PairwiseJudgeResponse:
    """Preference returned by a pairwise judge adapter."""

    preference: PairwisePreference

    def __post_init__(self) -> None:
        if not isinstance(self.preference, str) or self.preference not in {
            "first",
            "second",
            "tie",
        }:
            raise ValueError("pairwise preference must be first, second, or tie")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PairwiseJudgeResponse:
        version = data.get("schemaVersion", data.get("schema_version"))
        if version != PAIRWISE_RESPONSE_SCHEMA_VERSION:
            raise ValueError(f"unsupported pairwise judge response schema: {version}")
        return cls(preference=str(data.get("preference")))  # type: ignore[arg-type]

    def to_dict(self) -> dict[str, str]:
        return {"schemaVersion": PAIRWISE_RESPONSE_SCHEMA_VERSION, "preference": self.preference}


class PairwiseJudgeAdapter(Protocol):
    """Adapter contract for pairwise judge backends."""

    name: str

    def judge(
        self, request: PairwiseJudgeRequest
    ) -> PairwiseJudgeResponse | dict[str, Any] | Any: ...


@dataclass(frozen=True)
class PairwiseJudgeResult:
    """Metadata-only comparison stored on an eval case result."""

    candidate_version: str
    baseline_version: str
    winner: PairwiseWinner | None
    candidate_order: PairwiseOrder
    passed: bool
    availability: Literal["available", "unavailable"]
    attempts: int
    adapter: str | None
    flags: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": PAIRWISE_RESULT_SCHEMA_VERSION,
            "candidateVersion": self.candidate_version,
            "baselineVersion": self.baseline_version,
            "winner": self.winner,
            "candidateOrder": self.candidate_order,
            "passed": self.passed,
            "availability": self.availability,
            "attempts": self.attempts,
            "adapter": self.adapter,
            "flags": list(self.flags),
        }


def resolve_pairwise_winner(
    preference: PairwisePreference, candidate_order: PairwiseOrder
) -> PairwiseWinner:
    if preference == "tie":
        return "tie"
    return "candidate" if preference == candidate_order else "baseline"


class PairwiseJudge:
    """Randomize candidate position, then try adapters in order on unavailable backends."""

    def __init__(
        self,
        adapters: Iterable[PairwiseJudgeAdapter] = (),
        *,
        random_order: Callable[[], bool] | None = None,
    ) -> None:
        self.adapters = tuple(adapters)
        self._random_order = random_order or (lambda: bool(secrets.randbelow(2)))
        for adapter in self.adapters:
            name = getattr(adapter, "name", None)
            if not isinstance(name, str) or not name.strip():
                raise ValueError("pairwise judge adapters require a non-empty name")

    async def evaluate(
        self,
        *,
        case_id: str,
        template_id: str,
        messages: tuple[dict[str, Any], ...],
        config: PairwiseJudgeConfig,
        candidate_response: str,
        baseline_response: str,
        candidate_version: str,
        baseline_version: str,
    ) -> PairwiseJudgeResult:
        candidate_order: PairwiseOrder = "first" if self._random_order() else "second"
        first_response, second_response = (
            (candidate_response, baseline_response)
            if candidate_order == "first"
            else (baseline_response, candidate_response)
        )
        request = PairwiseJudgeRequest(
            case_id=case_id,
            template_id=template_id,
            messages=tuple(dict(message) for message in messages),
            criteria=config.criteria,
            first_response=first_response,
            second_response=second_response,
        )
        had_unavailable = False
        attempts = 0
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
                if isinstance(raw_response, PairwiseJudgeResponse)
                else PairwiseJudgeResponse.from_dict(raw_response)
            )
            winner = resolve_pairwise_winner(response.preference, candidate_order)
            return PairwiseJudgeResult(
                candidate_version=candidate_version,
                baseline_version=baseline_version,
                winner=winner,
                candidate_order=candidate_order,
                passed=winner in {"candidate", "tie"},
                availability="available",
                attempts=attempts,
                adapter=adapter.name,
                flags=("judge_unavailable",) if had_unavailable else (),
            )
        return PairwiseJudgeResult(
            candidate_version=candidate_version,
            baseline_version=baseline_version,
            winner=None,
            candidate_order=candidate_order,
            passed=False,
            availability="unavailable",
            attempts=attempts,
            adapter=None,
            flags=("judge_unavailable",),
        )
