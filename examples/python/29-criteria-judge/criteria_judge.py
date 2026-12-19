"""Criteria judge with ordered fallback and per-rubric results."""

from __future__ import annotations

import asyncio
import json

from gavio import (
    CriteriaJudge,
    CriteriaJudgeResponse,
    CriteriaJudgeVerdict,
    EvalSuite,
    JudgeUnavailableError,
    PromptRegistry,
    PromptTemplate,
)


class UnavailableJudge:
    name = "primary"

    async def judge(self, _request: object) -> CriteriaJudgeResponse:
        raise JudgeUnavailableError("primary judge is offline")


class LocalFallbackJudge:
    name = "local-fallback"

    async def judge(self, _request: object) -> CriteriaJudgeResponse:
        return CriteriaJudgeResponse((
            CriteriaJudgeVerdict("refund-policy", "pass", "Explains the outcome."),
            CriteriaJudgeVerdict("next-step", "fail", "No next step is offered."),
        ))


async def main() -> None:
    registry = PromptRegistry([
        PromptTemplate(
            id="support.reply",
            version="1.0.0",
            messages=[
                {"role": "system", "content": "You are a concise support assistant."},
                {"role": "user", "content": "Explain the refund outcome for {{ customer }}."},
            ],
            required_variables=("customer",),
        )
    ])
    suite = EvalSuite.from_dict({
        "id": "support-criteria",
        "cases": [{
            "id": "refund-explained",
            "templateId": "support.reply",
            "variables": {"customer": "Avery"},
            "assertions": [],
            "judge": {
                "type": "criteria",
                "criteria": [
                    {"id": "refund-policy", "text": "Explain the refund policy."},
                    {"id": "next-step", "text": "Give a next step."},
                ],
            },
        }],
    })

    report = await suite.run(
        registry,
        lambda _prompt, _case: "Your refund was approved.",
        criteria_judge=CriteriaJudge([UnavailableJudge(), LocalFallbackJudge()]),
    )
    serialized = json.dumps(report.to_dict())
    print(json.dumps({
        "passed": report.cases[0].passed,
        "criteria": report.cases[0].criteria_judge.to_dict() if report.cases[0].criteria_judge else None,
        "raw_response_stored": "Your refund was approved." in serialized,
    }, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
