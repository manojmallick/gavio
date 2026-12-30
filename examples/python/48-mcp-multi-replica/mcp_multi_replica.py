"""Offline demonstration of request-scoped MCP governance across replicas."""

from __future__ import annotations

import asyncio
import json

from gavio import InterceptorContext, McpGovernanceBlockedError
from gavio.interceptors.audit import AuditInterceptor
from gavio.interceptors.audit.sink import AuditSink
from gavio.interceptors.pii import McpGovernanceInterceptor
from gavio.request import GavioRequest
from gavio.response import GavioResponse
from gavio.types import Provider, ToolCall

IBAN = "NL91ABNA0417164300"
SECRET = "sk-ant-abcdef0123456789ABCDEF0123"


class CollectingSink(AuditSink):
    def __init__(self) -> None:
        self.records = []

    async def write(self, record) -> None:
        self.records.append(record)


class Replica:
    def __init__(self, name: str, sink: CollectingSink) -> None:
        self.name = name
        self.guard = McpGovernanceInterceptor(allowed_servers=["payments"])
        self.audit = AuditInterceptor(sink=sink, hash_chain=False)


async def run_request(replica: Replica, sink: CollectingSink, scenario: dict) -> dict:
    trace_id = scenario["traceId"]
    tool = scenario["tool"]
    request = GavioRequest(
        messages=[{"role": "user", "content": "Process this scripted request."}],
        model="mock",
        provider=Provider.MOCK,
        tools=[
            {
                "name": tool,
                "parameters": {"type": "object", "properties": {}},
                "mcp": {"server": scenario["server"]},
            }
        ],
    )
    ctx = InterceptorContext(trace_id=trace_id)
    await replica.audit.before(request, ctx)
    filtered = await replica.guard.before(request, ctx)
    assert [definition["name"] for definition in filtered.tools or []] == scenario["visibleTools"]

    response = GavioResponse(
        trace_id=trace_id,
        content="",
        model="mock",
        provider=Provider.MOCK,
        tool_calls=[ToolCall(f"call-{trace_id}", tool, scenario["arguments"])],
    )
    try:
        governed = await replica.guard.after(response, ctx)
    except McpGovernanceBlockedError as error:
        await replica.audit.on_error(error, ctx)
    else:
        await replica.audit.after(governed, ctx)

    record = next(item for item in sink.records if item.trace_id == trace_id)
    result = {
        "replica": replica.name,
        "traceId": trace_id,
        "status": record.status,
        "mcpCalls": record.mcp_calls,
    }
    if record.status == "ok":
        result["arguments"] = governed.tool_calls[0].arguments
    return result


async def main() -> None:
    sink = CollectingSink()
    replicas = {
        "replica-a": Replica("replica-a", sink),
        "replica-b": Replica("replica-b", sink),
    }
    scenarios = [
        {
            "mode": "sequential",
            "replica": "replica-a",
            "traceId": "replica-a-sensitive",
            "server": "payments",
            "tool": "transfer",
            "arguments": {"iban": IBAN, "credential": SECRET},
            "visibleTools": ["transfer"],
        },
        {
            "mode": "concurrent",
            "replica": "replica-b",
            "traceId": "replica-b-clean",
            "server": "payments",
            "tool": "transfer",
            "arguments": {"memo": "invoice 82"},
            "visibleTools": ["transfer"],
        },
        {
            "mode": "sequential",
            "replica": "replica-a",
            "traceId": "replica-a-denied",
            "server": "unknown",
            "tool": "transfer",
            "arguments": {"contact": "ops@example.com"},
            "visibleTools": [],
        },
        {
            "mode": "sequential",
            "replica": "replica-a",
            "traceId": "replica-a-after-denial",
            "server": "payments",
            "tool": "transfer",
            "arguments": {"memo": "invoice 83"},
            "visibleTools": ["transfer"],
        },
    ]
    results = []
    for item in scenarios:
        if item["mode"] == "sequential":
            results.append(await run_request(replicas[item["replica"]], sink, item))
    results.extend(
        await asyncio.gather(
            *(
                run_request(replicas[item["replica"]], sink, item)
                for item in scenarios
                if item["mode"] == "concurrent"
            )
        )
    )
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
