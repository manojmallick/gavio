"""Opt-in MCP server allow-list and sensitive-data guard (F-TOOL-09)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import Any, TypedDict

from ...context import InterceptorContext
from ...exceptions import McpGovernanceBlockedError
from ...request import GavioRequest
from ...response import GavioResponse
from ...types import ToolCall
from ..base import Interceptor
from .context import ScanContext
from .guard import _resolve_overlaps
from .scanner import PiiScanner
from .scanners import default_scanners

_EVENTS_KEY = "mcp_governance_events"
_BLOCKED_KEY = "mcp_governance_blocked"
_DEFINITIONS_KEY = "mcp_governance_definitions"


class McpTarget(TypedDict):
    server: str | None
    tool: str
    allowed: bool


def _mcp_metadata(value: Mapping[str, Any]) -> tuple[bool, Mapping[str, Any]]:
    for key in ("mcp", "mcp_metadata", "mcpMetadata"):
        if key in value:
            data = value.get(key)
            return True, data if isinstance(data, Mapping) else {}
    return False, {}


def _server_and_tool(value: Mapping[str, Any]) -> tuple[bool, str | None, str | None]:
    is_mcp, metadata = _mcp_metadata(value)
    if not is_mcp:
        return False, None, None
    server = metadata.get("server")
    tool = metadata.get("tool") or value.get("name") or value.get("tool")
    return (
        True,
        str(server).strip() if isinstance(server, str) and server.strip() else None,
        str(tool).strip() if isinstance(tool, str) and tool.strip() else None,
    )


def _scan_text(
    text: str, scanners: list[PiiScanner], scan_context: ScanContext
) -> tuple[str, list[str]]:
    matches = []
    for scanner in sorted(scanners, key=lambda item: item.tier):
        matches.extend(scanner.scan(text, scan_context))
    matches = _resolve_overlaps(matches)
    if not matches:
        return text, []
    out = text
    for match in sorted(matches, key=lambda item: item.start, reverse=True):
        # A distinct marker prevents PiiGuard's response restoration from
        # replacing governed MCP values with the original sensitive text.
        token = f"[MCP_REDACTED:{match.entity_type}]"
        out = out[: match.start] + token + out[match.end :]
    return out, sorted({match.entity_type for match in matches})


def _redact_value(
    value: Any, scanners: list[PiiScanner], scan_context: ScanContext
) -> tuple[Any, list[str]]:
    if isinstance(value, str):
        redacted, entity_types = _scan_text(value, scanners, scan_context)
        return redacted, entity_types
    if isinstance(value, int) and not isinstance(value, bool):
        text = str(value)
        redacted, entity_types = _scan_text(text, scanners, scan_context)
        return (redacted if entity_types else value), entity_types
    if isinstance(value, list):
        clean: list[Any] = []
        list_types: set[str] = set()
        for item in value:
            item_clean, item_types = _redact_value(item, scanners, scan_context)
            clean.append(item_clean)
            list_types.update(item_types)
        return clean, sorted(list_types)
    if isinstance(value, dict):
        clean_dict: dict[str, Any] = {}
        dict_types: set[str] = set()
        for key, item in value.items():
            item_clean, item_types = _redact_value(item, scanners, scan_context)
            clean_dict[key] = item_clean
            dict_types.update(item_types)
        return clean_dict, sorted(dict_types)
    return value, []


def evaluate_mcp_call(
    *,
    server: str | None,
    tool: str,
    arguments: dict[str, Any],
    allowed_servers: Iterable[str],
    scanners: list[PiiScanner] | None = None,
) -> dict[str, Any]:
    """Return a deterministic allow-list decision and redacted argument object."""
    scanner_list = scanners if scanners is not None else default_scanners()
    scan_context = ScanContext()
    redacted, entity_types = _redact_value(arguments, scanner_list, scan_context)
    normalized_server = server.strip() if isinstance(server, str) and server.strip() else None
    normalized_tool = tool.strip() if isinstance(tool, str) and tool.strip() else "unknown"
    normalized_allow_list = {
        item.strip()
        for item in allowed_servers
        if isinstance(item, str) and item.strip()
    }
    allowed = bool(normalized_server and normalized_server in normalized_allow_list)
    return {
        "server": normalized_server,
        "tool": normalized_tool,
        "allowed": allowed,
        "arguments": redacted,
        "redacted_entity_types": entity_types,
    }


class McpGovernanceInterceptor(Interceptor):
    """Filter MCP tool declarations and redact MCP calls/results at the gateway boundary.

    MCP tool definitions must carry ``mcp.server`` metadata. The interceptor is
    opt-in; when enabled it removes unlisted MCP definitions from the provider
    request, rejects a response that still attempts one, and redacts tool-call
    arguments before returning the response to the caller. Tool-result messages
    are scanned before the next provider call. Only entity categories and MCP
    identifiers are retained for audit; raw arguments and results are not.
    """

    def __init__(
        self,
        allowed_servers: Iterable[str],
        scanners: list[PiiScanner] | None = None,
        *,
        language: str = "en",
        locale: str = "NL",
    ) -> None:
        self.allowed_servers = frozenset(
            item.strip() for item in allowed_servers if isinstance(item, str) and item.strip()
        )
        self.scanners = scanners if scanners is not None else default_scanners()
        self.language = language
        self.locale = locale

    @property
    def name(self) -> str:
        return "mcp_governance"

    @property
    def dry_run_safe(self) -> bool:
        return True

    async def before(
        self, request: GavioRequest, ctx: InterceptorContext
    ) -> GavioRequest:
        definitions: dict[str, list[McpTarget]] = {}
        filtered: list[dict[str, Any]] = []
        for definition in request.tools or []:
            name = definition.get("name")
            is_mcp, server, mcp_tool = _server_and_tool(definition)
            if not isinstance(name, str) or not is_mcp:
                filtered.append(definition)
                continue
            target: McpTarget = {
                "server": server,
                "tool": mcp_tool or name,
                "allowed": bool(server and server in self.allowed_servers),
            }
            definitions.setdefault(name, []).append(target)
            if target["allowed"]:
                filtered.append(definition)

        ctx.state[_DEFINITIONS_KEY] = definitions
        ctx.state.setdefault(_EVENTS_KEY, [])
        messages, result_types = await self._redact_tool_results(request.messages, definitions, ctx)

        if result_types:
            ctx.record_pii(sorted(result_types))

        choice = request.tool_choice
        if isinstance(choice, dict):
            selected = choice.get("name")
            targets = definitions.get(selected) if isinstance(selected, str) else None
            if targets and not self._targets_allowed(targets):
                target = targets[0]
                self._record(ctx, target, "call", "deny", [])
                self._block(
                    ctx,
                    target["server"],
                    target["tool"],
                    "ambiguous_tool" if len(targets) > 1 else "server_not_allowlisted",
                )
        if choice == "required" and request.tools and not filtered:
            missing_target: McpTarget = {
                "server": None,
                "tool": "unknown",
                "allowed": False,
            }
            first: McpTarget = next(
                (target for targets in definitions.values() for target in targets),
                missing_target,
            )
            self._record(ctx, first, "call", "deny", [])
            self._block(ctx, first["server"], first["tool"], "no_allowed_tools")

        copied = request.copy_with_messages(messages)
        if request.tools is not None:
            copied = replace(copied, tools=filtered)
        return copied

    async def after(
        self, response: GavioResponse, ctx: InterceptorContext
    ) -> GavioResponse:
        definitions: dict[str, list[McpTarget]] = ctx.state.get(_DEFINITIONS_KEY, {})
        if not definitions or not response.tool_calls:
            return response

        calls: list[ToolCall] = []
        all_types: set[str] = set()
        for call in response.tool_calls:
            targets = definitions.get(call.name)
            if not targets:
                calls.append(call)
                continue
            target = targets[0]
            scan_context = ScanContext(language=self.language, locale=self.locale)
            arguments, entity_types = _redact_value(
                call.arguments, self.scanners, scan_context
            )
            all_types.update(entity_types)
            if len(targets) != 1 or not self._targets_allowed(targets):
                self._record(ctx, target, "call", "deny", entity_types)
                self._block(
                    ctx,
                    target["server"],
                    target["tool"],
                    "ambiguous_tool" if len(targets) != 1 else "server_not_allowlisted",
                )
            self._record(
                ctx,
                target,
                "call",
                "redact" if entity_types else "allow",
                entity_types,
            )
            calls.append(ToolCall(id=call.id, name=call.name, arguments=arguments))

        if all_types:
            ctx.record_pii(sorted(all_types))
        return response.copy_with(tool_calls=calls)

    async def _redact_tool_results(
        self,
        messages: list[dict[str, Any]],
        definitions: dict[str, list[McpTarget]],
        ctx: InterceptorContext,
    ) -> tuple[list[dict[str, Any]], set[str]]:
        results: list[dict[str, Any]] = []
        all_types: set[str] = set()
        call_targets = _runtime_call_targets(ctx.tools, self.allowed_servers)
        for message in messages:
            copied = dict(message)
            if message.get("role") == "tool":
                name = message.get("name")
                call_id = message.get("tool_call_id", message.get("toolCallId"))
                targets = definitions.get(name) if isinstance(name, str) else None
                if targets and len(targets) > 1:
                    ambiguous = targets[0]
                    self._record(ctx, ambiguous, "result", "deny", [])
                    self._block(
                        ctx,
                        ambiguous["server"],
                        ambiguous["tool"],
                        "ambiguous_tool",
                    )
                target = targets[0] if targets and len(targets) == 1 else None
                if target is None and isinstance(call_id, str):
                    target = call_targets.get(call_id)
                if target is not None and not target["allowed"]:
                    self._record(ctx, target, "result", "deny", [])
                    self._block(ctx, target["server"], target["tool"], "server_not_allowlisted")

                scan_context = ScanContext(language=self.language, locale=self.locale)
                content, entity_types = _redact_value(
                    message.get("content", ""), self.scanners, scan_context
                )
                all_types.update(entity_types)
                if target is not None and entity_types:
                    self._record(ctx, target, "result", "redact", entity_types)
                if entity_types:
                    copied["content"] = content
            results.append(copied)
        return results, all_types

    def _record(
        self,
        ctx: InterceptorContext,
        target: McpTarget,
        direction: str,
        action: str,
        entity_types: list[str],
    ) -> None:
        event = {
            "server": target.get("server"),
            "tool": target.get("tool"),
            "direction": direction,
            "action": action,
            "redactedEntityTypes": sorted(set(entity_types)),
        }
        ctx.state.setdefault(_EVENTS_KEY, []).append(event)
        ctx.inspect("mcp_governance", event)

    def _block(
        self, ctx: InterceptorContext, server: str | None, tool: str, reason: str
    ) -> None:
        ctx.state[_BLOCKED_KEY] = True
        raise McpGovernanceBlockedError(server, tool, reason)

    @staticmethod
    def _targets_allowed(targets: list[McpTarget]) -> bool:
        return len(targets) == 1 and bool(targets[0].get("allowed"))


def _runtime_call_targets(
    tools: dict[str, Any], allowed_servers: frozenset[str]
) -> dict[str, McpTarget]:
    out: dict[str, McpTarget] = {}
    calls = tools.get("calls")
    if not isinstance(calls, list):
        return out
    for call in calls:
        if not isinstance(call, Mapping):
            continue
        is_mcp, server, tool = _server_and_tool(call)
        call_id = call.get("id", call.get("tool_call_id", call.get("toolCallId")))
        if is_mcp and isinstance(call_id, str):
            out[call_id] = {
                "server": server,
                "tool": tool or str(call.get("name", "unknown")),
                "allowed": bool(server and server in allowed_servers),
            }
    return out
