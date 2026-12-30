"""Shared-vector and interceptor coverage for F-TOOL-09 MCP governance."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from gavio import McpGovernanceBlockedError
from gavio.context import InterceptorContext
from gavio.interceptors.audit import AuditInterceptor
from gavio.interceptors.audit.sink import AuditSink
from gavio.interceptors.pii import McpGovernanceInterceptor, PiiGuard, evaluate_mcp_call
from gavio.request import GavioRequest
from gavio.response import GavioResponse
from gavio.types import Provider, ToolCall

_VECTORS = Path(__file__).resolve().parents[4] / "test-vectors" / "mcp-governance"
_IBAN = "NL91ABNA0417164300"
_SECRET = "sk-ant-abcdef0123456789ABCDEF0123"


def _cases() -> list[dict]:
    return json.loads((_VECTORS / "cases.json").read_text())["cases"]


def _replica_vectors() -> dict:
    return json.loads((_VECTORS / "replicas.json").read_text())


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["id"])
def test_mcp_governance_shared_vectors(case: dict) -> None:
    result = evaluate_mcp_call(
        server=case["server"],
        tool=case["tool"],
        arguments=case["arguments"],
        allowed_servers=case["allowedServers"],
    )
    assert result == {
        "server": case["expected"].get("server", case["server"]),
        "tool": case["expected"].get("tool", case["tool"]),
        "allowed": case["expected"]["allowed"],
        "arguments": case["expected"]["arguments"],
        "redacted_entity_types": case["expected"]["redactedEntityTypes"],
    }


class CollectingSink(AuditSink):
    def __init__(self) -> None:
        self.records = []

    async def write(self, record) -> None:
        self.records.append(record)


def _request(*, tools: list[dict], messages: list[dict] | None = None) -> GavioRequest:
    return GavioRequest(
        messages=messages or [{"role": "user", "content": "make the transfer"}],
        model="mock",
        provider=Provider.MOCK,
        tools=tools,
    )


def _mcp_tool(server: str | None, name: str) -> dict:
    return {"name": name, "parameters": {"type": "object"}, "mcp": {"server": server}}


async def test_filters_unlisted_servers_and_redacts_call_and_result() -> None:
    guard = McpGovernanceInterceptor(allowed_servers=["payments"])
    ctx = InterceptorContext(trace_id="t-mcp")
    request = _request(
        tools=[
            _mcp_tool("payments", "transfer"),
            _mcp_tool("unknown", "lookup"),
            {"name": "local_search", "parameters": {"type": "object"}},
        ]
    )

    filtered = await guard.before(request, ctx)
    assert [tool["name"] for tool in filtered.tools or []] == ["transfer", "local_search"]

    response = GavioResponse(
        trace_id="t-mcp",
        content="",
        model="mock",
        provider="mock",
        tool_calls=[
            ToolCall(
                id="call-1",
                name="transfer",
                arguments={"iban": _IBAN, "credential": _SECRET},
            )
        ],
    )
    governed = await guard.after(response, ctx)
    assert governed.tool_calls[0].arguments == {
        "iban": "[MCP_REDACTED:IBAN]",
        "credential": "[MCP_REDACTED:SECRET]",
    }

    result_request = _request(
        tools=[_mcp_tool("payments", "transfer")],
        messages=[
            {
                "role": "tool",
                "name": "transfer",
                "tool_call_id": "call-1",
                "content": f"Processed {_IBAN} with credential {_SECRET}",
            }
        ],
    )
    result_ctx = InterceptorContext(trace_id="t-mcp-result")
    clean_request = await guard.before(result_request, result_ctx)
    assert _IBAN not in clean_request.messages[0]["content"]
    assert _SECRET not in clean_request.messages[0]["content"]
    assert "[MCP_REDACTED:IBAN]" in clean_request.messages[0]["content"]
    assert "[MCP_REDACTED:SECRET]" in clean_request.messages[0]["content"]
    assert result_ctx.state["mcp_governance_events"][-1] == {
        "server": "payments",
        "tool": "transfer",
        "direction": "result",
        "action": "redact",
        "redactedEntityTypes": ["IBAN", "SECRET"],
    }


async def test_unlisted_server_is_blocked_and_audited_without_raw_arguments() -> None:
    sink = CollectingSink()
    audit = AuditInterceptor(sink=sink)
    guard = McpGovernanceInterceptor(allowed_servers=["payments"])
    request = _request(tools=[_mcp_tool("unknown", "transfer")])
    ctx = InterceptorContext(trace_id="t-mcp-blocked")
    await audit.before(request, ctx)
    await guard.before(request, ctx)

    response = GavioResponse(
        trace_id="t-mcp-blocked",
        content="",
        model="mock",
        provider="mock",
        tool_calls=[ToolCall(id="call-2", name="transfer", arguments={"iban": _IBAN})],
    )
    with pytest.raises(McpGovernanceBlockedError):
        await guard.after(response, ctx)
    await audit.on_error(
        McpGovernanceBlockedError("unknown", "transfer", "server_not_allowlisted"), ctx
    )

    record = sink.records[0]
    serialized = json.dumps(record.to_dict())
    assert record.status == "blocked"
    assert record.mcp_calls[0]["action"] == "deny"
    assert _IBAN not in serialized
    assert '"arguments":' not in serialized


async def test_explicit_unlisted_tool_choice_is_audited_as_denied() -> None:
    sink = CollectingSink()
    audit = AuditInterceptor(sink=sink)
    guard = McpGovernanceInterceptor(allowed_servers=["payments"])
    request = GavioRequest(
        messages=[{"role": "user", "content": "make the transfer"}],
        model="mock",
        provider=Provider.MOCK,
        tools=[_mcp_tool("unknown", "transfer")],
        tool_choice={"name": "transfer"},
    )
    ctx = InterceptorContext(trace_id="t-mcp-choice")
    await audit.before(request, ctx)
    with pytest.raises(McpGovernanceBlockedError) as error:
        await guard.before(request, ctx)
    await audit.on_error(error.value, ctx)

    record = sink.records[0]
    assert record.status == "blocked"
    assert record.mcp_calls == [
        {
            "server": "unknown",
            "tool": "transfer",
            "direction": "call",
            "action": "deny",
            "redactedEntityTypes": [],
        }
    ]


async def test_allowed_mcp_call_is_audited_without_raw_arguments() -> None:
    sink = CollectingSink()
    audit = AuditInterceptor(sink=sink)
    guard = McpGovernanceInterceptor(allowed_servers=["payments"])
    request = _request(
        tools=[_mcp_tool("payments", "transfer")],
        messages=[
            {
                "role": "tool",
                "name": "transfer",
                "tool_call_id": "call-result-5",
                "content": f"Processed {_IBAN} with credential {_SECRET}",
            }
        ],
    )
    ctx = InterceptorContext(trace_id="t-mcp-allowed")
    await audit.before(request, ctx)
    await guard.before(request, ctx)
    response = GavioResponse(
        trace_id="t-mcp-allowed",
        content="",
        model="mock",
        provider="mock",
        tool_calls=[ToolCall(id="call-5", name="transfer", arguments={"iban": _IBAN})],
    )

    governed = await guard.after(response, ctx)
    await audit.after(governed, ctx)
    record = sink.records[0]
    serialized = json.dumps(record.to_dict())
    assert record.mcp_calls == [
        {
            "server": "payments",
            "tool": "transfer",
            "direction": "result",
            "action": "redact",
            "redactedEntityTypes": ["IBAN", "SECRET"],
        },
        {
            "server": "payments",
            "tool": "transfer",
            "direction": "call",
            "action": "redact",
            "redactedEntityTypes": ["IBAN"],
        },
    ]
    assert _IBAN not in serialized
    assert _SECRET not in serialized
    assert "Processed" not in serialized
    assert '"arguments":' not in serialized


async def test_duplicate_mcp_tool_names_fail_closed() -> None:
    guard = McpGovernanceInterceptor(allowed_servers=["payments", "crm"])
    ctx = InterceptorContext(trace_id="t-mcp-ambiguous")
    request = _request(
        tools=[_mcp_tool("payments", "lookup"), _mcp_tool("crm", "lookup")]
    )
    await guard.before(request, ctx)
    response = GavioResponse(
        trace_id="t-mcp-ambiguous",
        content="",
        model="mock",
        provider="mock",
        tool_calls=[ToolCall(id="call-3", name="lookup", arguments={"query": "safe"})],
    )
    with pytest.raises(McpGovernanceBlockedError, match="ambiguous_tool"):
        await guard.after(response, ctx)


async def test_mcp_redaction_survives_pii_response_restoration() -> None:
    pii = PiiGuard()
    mcp = McpGovernanceInterceptor(allowed_servers=["payments"])
    request = _request(
        tools=[_mcp_tool("payments", "transfer")],
        messages=[{"role": "user", "content": f"Please transfer {_IBAN}"}],
    )
    ctx = InterceptorContext(trace_id="t-mcp-restore")
    pii_request = await pii.before(request, ctx)
    await mcp.before(pii_request, ctx)
    response = GavioResponse(
        trace_id="t-mcp-restore",
        content="",
        model="mock",
        provider="mock",
        tool_calls=[ToolCall(id="call-4", name="transfer", arguments={"iban": _IBAN})],
    )

    governed = await mcp.after(response, ctx)
    restored = await pii.after(governed, ctx)
    assert restored.tool_calls[0].arguments["iban"] == "[MCP_REDACTED:IBAN]"
    assert _IBAN not in json.dumps(restored.tool_calls[0].arguments)


async def test_mcp_governance_is_request_scoped_across_independent_replicas() -> None:
    sink = CollectingSink()
    vectors = _replica_vectors()
    allowed_servers = vectors["allowedServers"]
    replicas = {
        "replica-a": (
            McpGovernanceInterceptor(allowed_servers=allowed_servers),
            AuditInterceptor(sink=sink, hash_chain=False),
        ),
        "replica-b": (
            McpGovernanceInterceptor(allowed_servers=allowed_servers),
            AuditInterceptor(sink=sink, hash_chain=False),
        ),
    }
    scenarios = vectors["scenarios"]

    async def run_scenario(scenario: dict) -> None:
        guard, audit = replicas[scenario["replica"]]
        messages = [{"role": "user", "content": f"Run {scenario['id']}"}]
        if "toolResult" in scenario:
            messages.append(
                {
                    "role": "tool",
                    "name": scenario["tool"],
                    "tool_call_id": f"result-{scenario['traceId']}",
                    "content": scenario["toolResult"],
                }
            )
        request = _request(
            tools=[_mcp_tool(scenario["server"], scenario["tool"])],
            messages=messages,
        )
        ctx = InterceptorContext(trace_id=scenario["traceId"])
        await audit.before(request, ctx)
        filtered = await guard.before(request, ctx)
        tool_visible = any(tool["name"] == scenario["tool"] for tool in filtered.tools or [])
        assert tool_visible is scenario["expected"]["toolVisible"]

        if "toolResult" in scenario:
            clean_result = next(
                message["content"] for message in filtered.messages if message["role"] == "tool"
            )
            assert clean_result != scenario["toolResult"]
            for raw_value in scenario["rawAuditValues"]:
                assert raw_value not in clean_result

        tool_calls = []
        if scenario.get("includeToolCall", True):
            tool_calls = [
                ToolCall(
                    id=f"call-{scenario['traceId']}",
                    name=scenario["tool"],
                    arguments=scenario["arguments"],
                )
            ]
        response = GavioResponse(
            trace_id=scenario["traceId"],
            content="",
            model="mock",
            provider=Provider.MOCK,
            tool_calls=tool_calls,
        )

        if scenario["expected"]["status"] == "blocked":
            try:
                await guard.after(response, ctx)
            except McpGovernanceBlockedError as error:
                await audit.on_error(error, ctx)
            else:
                raise AssertionError(f"{scenario['id']} should have been blocked")
        else:
            governed = await guard.after(response, ctx)
            if "arguments" in scenario["expected"]:
                assert governed.tool_calls[0].arguments == scenario["expected"]["arguments"]
            await audit.after(governed, ctx)

    for scenario in scenarios:
        if scenario["mode"] == "sequential":
            await run_scenario(scenario)
    await asyncio.gather(
        *(run_scenario(scenario) for scenario in scenarios if scenario["mode"] == "concurrent")
    )

    assert len(sink.records) == len(scenarios)
    for scenario in scenarios:
        record = next(item for item in sink.records if item.trace_id == scenario["traceId"])
        assert record.status == scenario["expected"]["status"]
        assert record.mcp_calls == scenario["expected"]["mcpCalls"]
        serialized = json.dumps(record.to_dict())
        for raw_value in scenario["rawAuditValues"]:
            assert raw_value not in serialized
