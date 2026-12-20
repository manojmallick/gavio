"""Shared-vector and interceptor coverage for F-TOOL-09 MCP governance."""

from __future__ import annotations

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


def _mcp_tool(server: str, name: str) -> dict:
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
