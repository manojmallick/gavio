"""Compare a candidate prompt against its previous version with a pairwise judge."""

from __future__ import annotations

import asyncio
import json

from gavio.prompts import (
    EvalSuite,
    PairwiseJudge,
    PairwiseJudgeRequest,
    PairwiseJudgeResponse,
    PromptEvalLink,
    PromptRegistry,
    PromptTemplate,
    evaluate_prompt_version_gate,
)


class LocalPairwiseJudge:
    name = "local-pairwise"

    async def judge(self, request: PairwiseJudgeRequest) -> PairwiseJudgeResponse:
        preference = "first" if len(request.first_response) > len(request.second_response) else "second"
        return PairwiseJudgeResponse(preference)


async def main() -> None:
    registry = PromptRegistry([
        PromptTemplate(
            id="support.reply",
            version="1.0.0",
            messages=[{"role": "user", "content": "Reset password for {{ customer }}."}],
            required_variables=("customer",),
        ),
        PromptTemplate(
            id="support.reply",
            version="2.0.0",
            messages=[{"role": "user", "content": "Reset password for {{ customer }}."}],
            required_variables=("customer",),
        ),
    ])
    suite = EvalSuite.from_dict({
        "id": "support-pairwise",
        "cases": [{
            "id": "password-reset",
            "templateId": "support.reply",
            "templateVersion": "2.0.0",
            "variables": {"customer": "Avery"},
            "assertions": [],
            "judge": {
                "type": "pairwise",
                "criteria": "Prefer the more correct and helpful answer.",
            },
        }],
    })

    def complete(prompt: object, _case: object) -> str:
        version = prompt.lineage.template_version  # type: ignore[attr-defined]
        if version == "2.0.0":
            return "Open account settings, choose Security, and select Reset password. Follow the link sent to your email."
        return "Use the reset link."

    report = await suite.run(
        registry,
        complete,
        pairwise_judge=PairwiseJudge([LocalPairwiseJudge()]),
    )
    gate = evaluate_prompt_version_gate(
        report,
        PromptEvalLink("support.reply", "2.0.0", "support-pairwise"),
    )
    print(json.dumps({
        "gatePassed": gate.passed,
        "pairwise": report.cases[0].pairwise_judge.to_dict()
        if report.cases[0].pairwise_judge else None,
        "rawResponsesStored": "Use the reset link." in json.dumps(report.to_dict()),
    }, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
