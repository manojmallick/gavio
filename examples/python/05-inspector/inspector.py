"""Gavio Inspector — trace a multi-agent flow in the web UI.

Dev mode + inspect(True) serves the Inspector at http://127.0.0.1:7411 while a
small orchestrator → researcher/writer flow runs through the gateway. No API
key, no network beyond localhost.

    pip install "gavio>=4.1.0"
    python inspector.py
"""

import asyncio

from gavio import Gateway
from gavio.interceptors.pii import PiiGuard


async def main() -> None:
    # Dev mode = MockProvider + stdout audit; inspect(True) = UI on port 7411.
    gw = Gateway.builder().dev_mode(True).inspect(True).use(PiiGuard()).build()

    session = "sess-inspector-demo"
    root_run_id = "run-inspector-demo"

    # Orchestrator call — the root of the agent DAG.
    plan = await gw.complete(
        messages=[{"role": "user", "content": "Plan a briefing for jan@example.com"}],
        agent_id="orchestrator",
        session_id=session,
        metadata={"run_id": root_run_id},
    )

    # App-side work is recorded explicitly. Only safe counters and labels enter
    # Inspector; pretend memory matches and tool results remain local.
    memory_span = gw.inspector.start_operation(
        root_run_id=root_run_id,
        kind="memory",
        name="context.lookup",
        agent_id="researcher",
        session_id=session,
        store="briefing-memory",
    )
    memory_span.finish("ok", result_count=2, query_tokens=18, cache_hit=False)

    tool_span = gw.inspector.start_operation(
        root_run_id=root_run_id,
        kind="tool",
        name="search_sources",
        agent_id="researcher",
        session_id=session,
        tool_call_id="call_demo_search",
    )
    tool_span.finish("ok", result_count=3)

    # Two child agents — parent_trace_id links them under the orchestrator.
    for agent, task in [
        ("researcher", "Collect facts for the briefing (IBAN NL91ABNA0417164300 on file)"),
        ("writer", "Draft the briefing from the research notes"),
    ]:
        await gw.complete(
            messages=[{"role": "user", "content": task}],
            agent_id=agent,
            parent_trace_id=plan.trace_id,
            session_id=session,
            metadata={"run_id": root_run_id},
        )

    print("\nInspector: http://127.0.0.1:7411")
    print("  · Traces   — waterfall per request: interceptor spans + the provider call")
    print("  · a trace  — the PII diff: original vs redacted, side by side")
    print("  · DAG      — orchestrator → researcher/writer graph with cost rollups")
    print("  · Sessions —", session, "with per-session totals")
    print("  · Flow     — model calls plus app-side memory/tool work for", root_run_id)
    input("\nOpen the UI, then press Enter to exit... ")


if __name__ == "__main__":
    asyncio.run(main())
