"""Show content-free task totals for an orchestrator and its worker calls."""

import asyncio
import json

from gavio import Gateway
from gavio.inspector import build_task_records


async def main() -> None:
    gateway = Gateway.builder().dev_mode(True).inspect(True).build()
    run_id = "demo-task-31"
    session_id = "demo-session-31"

    root = await gateway.complete(
        [{"role": "user", "content": "Plan a short market research task."}],
        agent_id="planner",
        session_id=session_id,
        metadata={"runId": run_id},
    )
    await gateway.complete(
        [{"role": "user", "content": "Find three public market signals."}],
        agent_id="researcher",
        parent_trace_id=root.trace_id,
        session_id=session_id,
        metadata={"runId": run_id},
    )
    await gateway.complete(
        [{"role": "user", "content": "Summarize the research signals."}],
        agent_id="writer",
        parent_trace_id=root.trace_id,
        session_id=session_id,
        metadata={"runId": run_id},
    )

    task = build_task_records(gateway.inspector.buffer.summaries())[0]
    print(json.dumps(task, indent=2))
    print(f"\nInspector Tasks tab: http://127.0.0.1:{gateway.inspector.server.port}")
    input("Press Enter to stop the Inspector... ")
    gateway.inspector.stop()


if __name__ == "__main__":
    asyncio.run(main())
