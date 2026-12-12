"""Classifier judge with an unavailable primary and local fallback."""

from __future__ import annotations

import asyncio
import json

from gavio import (
    ClassifierJudge,
    ClassifierJudgeResponse,
    EvalSuite,
    JudgeUnavailableError,
    PromptRegistry,
    PromptTemplate,
)


class UnavailableJudge:
    name = "primary"

    async def judge(self, _request: object) -> ClassifierJudgeResponse:
        raise JudgeUnavailableError("primary judge is offline")


class LocalFallbackJudge:
    name = "local-fallback"

    async def judge(self, _request: object) -> ClassifierJudgeResponse:
        return ClassifierJudgeResponse(label="pass", confidence=0.93)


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
        "id": "support-semantic",
        "cases": [{
            "id": "refund-explained",
            "templateId": "support.reply",
            "variables": {"customer": "Avery"},
            "assertions": [],
            "judge": {
                "type": "classifier",
                "criteria": "The answer accurately explains whether the refund was approved.",
                "confidenceThreshold": 0.8,
                "onLowConfidence": "escalate",
                "onUnavailable": "pass_with_flag",
                "onEscalationExhausted": "fail",
            },
        }],
    })

    report = await suite.run(
        registry,
        lambda _prompt, _case: "Your refund was approved.",
        judge=ClassifierJudge([UnavailableJudge(), LocalFallbackJudge()]),
    )
    serialized = json.dumps(report.to_dict())
    print(json.dumps({
        "passed": report.cases[0].passed,
        "judge": report.cases[0].judge.to_dict() if report.cases[0].judge else None,
        "raw_response_stored": "Your refund was approved." in serialized,
    }, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
