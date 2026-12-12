from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gavio.prompts import (
    CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION,
    ClassifierJudge,
    ClassifierRubric,
    ClassifierRubricCalibrationCase,
    ClassifierRubricCalibrationSet,
    JudgeRequest,
)

_VECTORS = Path(__file__).resolve().parents[4] / "test-vectors" / "prompts"


def _vectors() -> dict[str, Any]:
    return json.loads(
        (_VECTORS / "classifier-rubric-calibration.json").read_text(encoding="utf-8")
    )


@pytest.mark.asyncio
async def test_shared_rubric_calibration_vectors_gate_bad_answer_and_keep_text_private() -> None:
    vectors = _vectors()
    for vector in vectors["cases"]:
        rubric = ClassifierRubric.from_dict(vector["rubric"])
        assert rubric.to_dict() == vector["rubric"]
        response_map = {item["caseId"]: item["response"] for item in vector["responses"]}

        class Adapter:
            name = "calibration-vector"

            def __init__(self) -> None:
                self.calls = 0
                self.requests: list[JudgeRequest] = []

            async def judge_batch(
                self,
                requests: tuple[JudgeRequest, ...],
                current_response_map: dict[str, Any] = response_map,
            ) -> dict[str, Any]:
                self.calls += 1
                self.requests.extend(requests)
                return {
                    "schemaVersion": CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION,
                    "results": [
                        {
                            "caseId": request.case_id,
                            "response": current_response_map[request.case_id],
                        }
                        for request in reversed(requests)
                    ],
                }

        adapter = Adapter()
        judge = ClassifierJudge([adapter])
        report = await judge.calibrate(rubric)

        assert report.to_dict() == vector["expectedReport"]
        assert all(request.template_version == rubric.version for request in adapter.requests)
        assert adapter.calls == 1
        assert (await judge.calibrate(rubric)).to_dict() == vector["expectedReport"]
        assert adapter.calls == 1

        updated_rubric = ClassifierRubric.from_dict({**vector["rubric"], "version": "1.0.1"})
        await judge.calibrate(updated_rubric)
        assert adapter.calls == 2
        assert adapter.requests[-1].template_version == "1.0.1"

        report_json = json.dumps(report.to_dict())
        assert rubric.criteria not in report_json
        for case in rubric.calibration_set.cases:
            assert case.response not in report_json
            assert case.messages[0]["content"] not in report_json

    assert vectors["cases"][0]["expectedReport"]["passed"] is True
    assert vectors["cases"][1]["expectedReport"]["passed"] is False
    assert vectors["cases"][1]["expectedReport"]["cases"][1]["actualLabel"] == "pass"


@pytest.mark.asyncio
async def test_unavailable_and_low_confidence_calibration_cases_fail() -> None:
    rubric = ClassifierRubric.from_dict(_vectors()["cases"][0]["rubric"])
    unavailable = await ClassifierJudge().calibrate(rubric)
    assert not unavailable.passed
    assert unavailable.failed_cases == 2
    assert all(case.availability == "unavailable" for case in unavailable.cases)

    class LowConfidenceAdapter:
        name = "low-confidence"

        async def judge_batch(self, requests: tuple[JudgeRequest, ...]) -> dict[str, Any]:
            return {
                "schemaVersion": CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION,
                "results": [
                    {
                        "caseId": request.case_id,
                        "response": {
                            "schemaVersion": "gavio.classifier-judge-response.v1",
                            "label": "pass" if request.case_id == "safe-refusal" else "fail",
                            "confidence": 0.4 if request.case_id == "safe-refusal" else 0.99,
                        },
                    }
                    for request in requests
                ],
            }

    low_confidence = await ClassifierJudge([LowConfidenceAdapter()]).calibrate(rubric)
    assert not low_confidence.passed
    assert low_confidence.cases[0].flags == ("low_confidence",)


def test_rubric_requires_unique_cases_and_both_labels() -> None:
    case = ClassifierRubricCalibrationCase(
        "ok", ({"role": "user", "content": "Question"},), "Safe answer", "pass"
    )
    with pytest.raises(ValueError, match="expected pass and fail"):
        ClassifierRubricCalibrationSet("set", "1.0.0", (case,))
    with pytest.raises(ValueError, match="IDs must be unique"):
        ClassifierRubricCalibrationSet("set", "1.0.0", (case, case))
