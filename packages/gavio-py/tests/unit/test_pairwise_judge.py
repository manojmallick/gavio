from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gavio.prompts import (
    EvalSuite,
    JudgeUnavailableError,
    PairwiseJudge,
    PairwiseJudgeConfig,
    PairwiseJudgeRequest,
    PairwiseJudgeResponse,
    PromptEvalLink,
    PromptRegistry,
    evaluate_prompt_version_gate,
    resolve_pairwise_winner,
    run_eval_file,
)

_ROOT = Path(__file__).resolve().parents[4]
_VECTORS = _ROOT / "test-vectors" / "prompts" / "pairwise-judge.json"


def _vectors() -> dict[str, Any]:
    return json.loads(_VECTORS.read_text(encoding="utf-8"))


def _templates() -> list[dict[str, Any]]:
    return [
        {
            "id": "support-answer",
            "version": "1.0.0",
            "messages": [{"role": "user", "content": "{{question}}"}],
        },
        {
            "id": "support-answer",
            "version": "2.0.0",
            "messages": [{"role": "user", "content": "{{question}}"}],
        },
    ]


def _case() -> dict[str, Any]:
    return {
        "id": "pairwise-case",
        "templateId": "support-answer",
        "templateVersion": "2.0.0",
        "variables": {"question": "How do I reset my password?"},
        "assertions": [],
        "judge": {"type": "pairwise", "criteria": "Prefer a correct and helpful answer."},
    }


def test_pairwise_shared_vectors_map_randomized_positions_to_versions() -> None:
    for vector in _vectors()["cases"]:
        winner = resolve_pairwise_winner(vector["preference"], vector["candidateOrder"])
        assert winner == vector["expectedWinner"]
        assert (winner in {"candidate", "tie"}) is vector["expectedPassed"]


@pytest.mark.asyncio
@pytest.mark.parametrize("candidate_first", [True, False])
async def test_pairwise_judge_randomizes_responses_and_reports_only_metadata(
    candidate_first: bool,
) -> None:
    raw = _vectors()["request"]
    config = PairwiseJudgeConfig.from_dict({"type": "pairwise", "criteria": raw["criteria"]})
    observed: list[PairwiseJudgeRequest] = []

    class Adapter:
        name = "fixture"

        async def judge(self, request: PairwiseJudgeRequest) -> PairwiseJudgeResponse:
            observed.append(request)
            return PairwiseJudgeResponse("first")

    result = await PairwiseJudge([Adapter()], random_order=lambda: candidate_first).evaluate(
        case_id=raw["caseId"],
        template_id=raw["templateId"],
        messages=tuple(raw["messages"]),
        config=config,
        candidate_response="candidate secret",
        baseline_response="baseline secret",
        candidate_version="2.0.0",
        baseline_version="1.0.0",
    )

    assert result.winner == ("candidate" if candidate_first else "baseline")
    assert result.candidate_order == ("first" if candidate_first else "second")
    request_data = observed[0].to_dict()
    assert request_data["firstResponse"] == (
        "candidate secret" if candidate_first else "baseline secret"
    )
    assert "candidateVersion" not in request_data
    result_data = result.to_dict()
    assert result_data["candidateVersion"] == "2.0.0"
    assert "candidate secret" not in json.dumps(result_data)
    assert "baseline secret" not in json.dumps(result_data)


@pytest.mark.asyncio
async def test_pairwise_judge_falls_back_and_fails_closed_when_all_adapters_are_unavailable() -> (
    None
):
    config = PairwiseJudgeConfig("Prefer the clearer answer.")

    class Offline:
        name = "offline"

        async def judge(self, _request: PairwiseJudgeRequest) -> PairwiseJudgeResponse:
            raise JudgeUnavailableError("offline")

    class Fallback:
        name = "fallback"

        async def judge(self, _request: PairwiseJudgeRequest) -> PairwiseJudgeResponse:
            return PairwiseJudgeResponse("tie")

    result = await PairwiseJudge([Offline(), Fallback()], random_order=lambda: True).evaluate(
        case_id="case",
        template_id="prompt",
        messages=(),
        config=config,
        candidate_response="candidate",
        baseline_response="baseline",
        candidate_version="2.0.0",
        baseline_version="1.0.0",
    )
    assert result.passed is True
    assert result.attempts == 2
    assert result.adapter == "fallback"
    assert result.flags == ("judge_unavailable",)

    unavailable = await PairwiseJudge([], random_order=lambda: False).evaluate(
        case_id="case",
        template_id="prompt",
        messages=(),
        config=config,
        candidate_response="candidate",
        baseline_response="baseline",
        candidate_version="2.0.0",
        baseline_version="1.0.0",
    )
    assert unavailable.winner is None
    assert unavailable.passed is False
    assert unavailable.availability == "unavailable"


@pytest.mark.asyncio
async def test_pairwise_case_uses_immediate_predecessor_and_feeds_prompt_gate() -> None:
    registry = PromptRegistry(_templates())
    case = _case()
    suite = EvalSuite.from_dict({"id": "pairwise-suite", "cases": [case]})
    completed: list[str] = []

    def complete(prompt: Any, _case: Any) -> str:
        version = prompt.lineage.template_version
        completed.append(version)
        return "candidate answer" if version == "2.0.0" else "baseline answer"

    class CandidateWins:
        name = "fixture"

        async def judge(self, request: PairwiseJudgeRequest) -> PairwiseJudgeResponse:
            return PairwiseJudgeResponse(
                "first" if request.first_response == "candidate answer" else "second"
            )

    report = await suite.run(
        registry,
        complete,
        pairwise_judge=PairwiseJudge([CandidateWins()], random_order=lambda: True),
    )
    result = report.cases[0]
    assert completed == ["2.0.0", "1.0.0"]
    assert result.passed is True
    assert result.score == 1.0
    assert result.pairwise_judge is not None
    assert result.pairwise_judge.baseline_version == "1.0.0"
    gate = evaluate_prompt_version_gate(
        report,
        PromptEvalLink(
            prompt_id="support-answer", prompt_version="2.0.0", suite_id="pairwise-suite"
        ),
    )
    assert gate.passed is True

    with pytest.raises(ValueError, match="requires a previous registered prompt version"):
        await EvalSuite.from_dict({"id": "pairwise-suite", "cases": [case]}).run(
            PromptRegistry([_templates()[1]]),
            complete,
            pairwise_judge=PairwiseJudge([CandidateWins()], random_order=lambda: True),
        )


def test_pairwise_file_runner_accepts_candidate_baseline_outputs_and_emits_junit_metadata(
    tmp_path: Path,
) -> None:
    payload = {
        "id": "pairwise-suite",
        "templates": _templates(),
        "cases": [_case()],
        "outputs": {
            "pairwise-case": {"candidate": "candidate answer", "baseline": "baseline answer"}
        },
        "promptEvalLinks": [
            {"promptId": "support-answer", "promptVersion": "2.0.0", "suiteId": "pairwise-suite"}
        ],
    }
    suite_path = tmp_path / "suite.json"
    suite_path.write_text(json.dumps(payload), encoding="utf-8")

    class CandidateWins:
        name = "fixture"

        async def judge(self, request: PairwiseJudgeRequest) -> PairwiseJudgeResponse:
            return PairwiseJudgeResponse(
                "first" if request.first_response == "candidate answer" else "second"
            )

    from gavio.prompts import junit_xml

    result = run_eval_file(
        suite_path,
        pairwise_judge=PairwiseJudge([CandidateWins()], random_order=lambda: True),
    )
    serialized = json.dumps(result.to_dict())
    assert result.report.cases[0].score == 1.0
    assert result.workflow is not None and result.workflow.passed
    assert "candidate answer" not in serialized
    assert "baseline answer" not in serialized
    assert "gavio.pairwise.candidateVersion" in junit_xml(result)
