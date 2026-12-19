from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from gavio import Gateway
from gavio.cli import main as cli_main
from gavio.context import InterceptorContext
from gavio.exceptions import BudgetExceededError
from gavio.interceptors.governance import (
    BudgetPolicy,
    BudgetPolicyControl,
    InMemoryBudgetStore,
    build_cost_governance_report,
    evaluate_budget,
    resolve_policy_scope,
)
from gavio.providers.mock import MockProvider
from gavio.request import GavioRequest
from gavio.root_run import RootRunResolver

_VECTORS = Path(__file__).resolve().parents[4] / "test-vectors" / "cost-governance"


def _load(name: str) -> list[dict]:
    return json.loads((_VECTORS / name).read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", _load("budget-decisions.json"), ids=lambda c: c["id"])
def test_budget_decision_vectors(case: dict) -> None:
    decision = evaluate_budget(
        BudgetPolicy.from_dict(case["policy"]),
        scope=case["scope"],
        current_spend_usd=case["currentSpendUsd"],
        request_cost_usd=case["requestCostUsd"],
    ).to_dict()

    expected = case["expected"]
    for key, value in expected.items():
        assert decision.get(key) == value
    assert decision["policyId"] == case["policy"]["id"]
    assert decision["scope"] == case["scope"]


@pytest.mark.parametrize("case", _load("budget-scopes.json"), ids=lambda c: c["id"])
def test_budget_scope_vectors(case: dict) -> None:
    policy = BudgetPolicy.from_dict(case["policy"])
    now = datetime.fromisoformat(case["now"].replace("Z", "+00:00"))
    resolver = RootRunResolver()

    for call in case["calls"]:
        request = GavioRequest(
            messages=[{"role": "user", "content": "scope vector"}],
            model="mock",
            provider="mock",
            trace_id=call["traceId"],
            agent_id=call.get("agentId"),
            parent_trace_id=call.get("parentTraceId"),
            metadata=call.get("metadata", {}),
        )
        root_run_id = resolver.resolve(
            request.trace_id, request.parent_trace_id, request.metadata
        )
        ctx = None
        if not call.get("withoutContext", False):
            ctx = InterceptorContext(
                trace_id=request.trace_id,
                root_run_id=root_run_id,
                agent_id=request.agent_id,
                parent_trace_id=request.parent_trace_id,
            )
        assert resolve_policy_scope(policy, request, ctx, now=now) == call["expectedScope"]


def test_task_agent_budget_isolation() -> None:
    policy = BudgetPolicy(
        id="task-agent-total",
        scope_type="task_agent",
        window="total",
        limit_usd=0.2,
        hard_limit_action="block",
    )
    store = InMemoryBudgetStore()

    def scope(run_id: str, agent_id: str) -> str:
        request = GavioRequest(
            messages=[{"role": "user", "content": "budget isolation"}],
            model="mock",
            provider="mock",
            trace_id=f"trace-{run_id}-{agent_id}",
            agent_id=agent_id,
            metadata={"runId": run_id},
        )
        ctx = InterceptorContext(
            trace_id=request.trace_id, root_run_id=run_id, agent_id=agent_id
        )
        return resolve_policy_scope(policy, request, ctx)

    planner = scope("task-1", "planner")
    coder = scope("task-1", "coder")
    planner_next_task = scope("task-2", "planner")
    store.add(planner, 0.08)
    store.add(planner, 0.08)

    assert evaluate_budget(
        policy, scope=planner, current_spend_usd=store.get(planner), request_cost_usd=0.05
    ).action == "block"
    assert evaluate_budget(
        policy, scope=coder, current_spend_usd=store.get(coder), request_cost_usd=0.05
    ).action == "allow"
    assert evaluate_budget(
        policy,
        scope=planner_next_task,
        current_spend_usd=store.get(planner_next_task),
        request_cost_usd=0.05,
    ).action == "allow"


@pytest.mark.parametrize("case", _load("cost-report.json"), ids=lambda c: c["id"])
def test_cost_governance_report_vectors(case: dict) -> None:
    report = build_cost_governance_report(
        case["summaries"],
        policies=[BudgetPolicy.from_dict(policy) for policy in case["policies"]],
        group_by=case["groupBy"],
        usage_elapsed_ratio=case["usageElapsedRatio"],
    )

    expected = case["expected"]
    for key, value in expected["total"].items():
        assert report["total"][key] == value
    for group, group_expected in expected["groups"].items():
        for key, value in group_expected.items():
            assert report["groups"][group][key] == value
    for idx, budget_expected in enumerate(expected["budgets"]):
        for key, value in budget_expected.items():
            assert report["budgets"][idx][key] == value


async def test_budget_policy_control_falls_back_from_store_state() -> None:
    policy = BudgetPolicy(
        id="tenant-total",
        scope_type="tenant",
        scope_value="acme",
        window="total",
        limit_usd=1.0,
        hard_limit_action="fallback",
        fallback_model="mock-mini",
    )
    store = InMemoryBudgetStore({"tenant:acme|total": 0.95})
    control = BudgetPolicyControl(policy, store=store, estimated_request_cost_usd=0.1)
    gateway = Gateway.builder().adapter(MockProvider()).model("mock").use(control).build()

    response = await gateway.complete(
        messages=[{"role": "user", "content": "hello"}],
        metadata={"costDimensions": {"tenant": "acme"}},
    )

    assert response.model == "mock-mini"
    assert store.get("tenant:acme|total") >= 0.95


async def test_budget_policy_control_blocks_when_policy_requires_block() -> None:
    policy = BudgetPolicy(
        id="tenant-total",
        scope_type="tenant",
        scope_value="acme",
        window="total",
        limit_usd=1.0,
        hard_limit_action="block",
    )
    store = InMemoryBudgetStore({"tenant:acme|total": 0.95})
    control = BudgetPolicyControl(policy, store=store, estimated_request_cost_usd=0.1)
    gateway = Gateway.builder().adapter(MockProvider()).model("mock").use(control).build()

    with pytest.raises(BudgetExceededError):
        await gateway.complete(
            messages=[{"role": "user", "content": "hello"}],
            metadata={"costDimensions": {"tenant": "acme"}},
        )


def test_cost_report_cli_reads_summary_jsonl(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    case = _load("cost-report.json")[0]
    audit = tmp_path / "summaries.jsonl"
    audit.write_text(
        "\n".join(json.dumps(summary) for summary in case["summaries"]) + "\n",
        encoding="utf-8",
    )
    policies = tmp_path / "policies.json"
    policies.write_text(json.dumps({"policies": case["policies"]}), encoding="utf-8")

    rc = cli_main(
        [
            "cost",
            "report",
            "--audit",
            str(audit),
            "--group-by",
            "tenant",
            "--budget-policy",
            str(policies),
            "--usage-elapsed-ratio",
            "0.5",
        ]
    )

    captured = capsys.readouterr()
    assert rc == 0
    report = json.loads(captured.out)
    assert report["groups"]["acme"]["budgetRemainingUsd"] == 0.038
    assert report["budgets"][1]["status"] == "soft_limit"
