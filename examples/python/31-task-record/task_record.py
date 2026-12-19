"""Show content-free task totals for an orchestrator and its worker calls."""

import asyncio
import json

from gavio import BudgetExceededError, Gateway
from gavio.inspector import build_task_records
from gavio.interceptors.governance import (
    BudgetPolicy,
    BudgetPolicyControl,
    InMemoryBudgetStore,
)
from gavio.pricing import PricingProvider
from gavio.providers.mock import MockProvider


async def main() -> None:
    run_id = "demo-task-agent-budget"
    session_id = "demo-session-agent-budget"
    policy = BudgetPolicy(
        id="per-agent-task-total",
        scope_type="task_agent",
        window="total",
        limit_usd=0.03,
        hard_limit_action="block",
    )
    store = InMemoryBudgetStore()
    pricing = PricingProvider({"mock": (10.0, 0.0)})
    gateway = (
        Gateway.builder()
        .adapter(MockProvider(response="ok", pricing=pricing))
        .model("mock")
        .inspect(True)
        .use(BudgetPolicyControl(policy, store=store, estimated_request_cost_usd=0.02))
        .build()
    )

    root = await gateway.complete(
        [{"role": "user", "content": "Plan"}],
        agent_id="planner",
        session_id=session_id,
        metadata={"runId": run_id},
    )
    await gateway.complete(
        [{"role": "user", "content": "Code"}],
        agent_id="coder",
        parent_trace_id=root.trace_id,
        session_id=session_id,
        metadata={"runId": run_id},
    )
    await gateway.complete(
        [{"role": "user", "content": "Review"}],
        agent_id="planner",
        parent_trace_id=root.trace_id,
        session_id=session_id,
        metadata={"runId": run_id},
    )
    try:
        await gateway.complete(
            [{"role": "user", "content": "Finalize"}],
            agent_id="planner",
            parent_trace_id=root.trace_id,
            session_id=session_id,
            metadata={"runId": run_id},
        )
    except BudgetExceededError as error:
        print(f"Planner's task budget blocked the final call: {error}")

    print(f"Planner spend: ${store.get(f'task_agent:{run_id}:planner|total'):.4f}")
    print(f"Coder spend: ${store.get(f'task_agent:{run_id}:coder|total'):.4f}")

    task = build_task_records(gateway.inspector.buffer.summaries())[0]
    print(json.dumps(task, indent=2))
    print(f"\nInspector Tasks tab: http://127.0.0.1:{gateway.inspector.server.port}")
    input("Press Enter to stop the Inspector... ")
    gateway.inspector.stop()


if __name__ == "__main__":
    asyncio.run(main())
