package io.gavio.interceptors.pii;

import io.gavio.GavioException.McpGovernanceBlockedException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.Interceptor;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.interceptors.pii.scanners.DefaultScanners;
import io.gavio.types.Message;
import io.gavio.types.ToolCall;
import io.gavio.types.ToolChoice;
import java.math.BigInteger;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;

/** Opt-in MCP server allow-list and sensitive-data guard (F-TOOL-09). */
public final class McpGovernanceInterceptor implements Interceptor {

    private static final String EVENTS_KEY = "mcp_governance_events";
    private static final String BLOCKED_KEY = "mcp_governance_blocked";
    private static final String DEFINITIONS_KEY = "mcp_governance_definitions";

    private final Set<String> allowedServers;
    private final List<PiiScanner> scanners;
    private final String language;
    private final String locale;

    public McpGovernanceInterceptor(Set<String> allowedServers) {
        this(allowedServers, DefaultScanners.defaults(), "en", "NL");
    }

    public McpGovernanceInterceptor(Set<String> allowedServers, List<PiiScanner> scanners) {
        this(allowedServers, scanners, "en", "NL");
    }

    public McpGovernanceInterceptor(
            Set<String> allowedServers, List<PiiScanner> scanners, String language, String locale) {
        this.allowedServers = allowedServers == null ? Set.of()
                : allowedServers.stream().filter(s -> s != null && !s.isBlank())
                        .map(String::trim).collect(java.util.stream.Collectors.toUnmodifiableSet());
        this.scanners = scanners == null ? DefaultScanners.defaults() : List.copyOf(scanners);
        this.language = language == null ? "en" : language;
        this.locale = locale == null ? "NL" : locale;
    }

    @Override
    public String name() {
        return "mcp_governance";
    }

    @Override
    public boolean dryRunSafe() {
        return true;
    }

    @Override
    @SuppressWarnings("unchecked")
    public CompletableFuture<GavioRequest> before(GavioRequest request, InterceptorContext ctx) {
        try {
            Map<String, List<McpTarget>> definitions = new LinkedHashMap<>();
            List<Map<String, Object>> filtered = new ArrayList<>();
            for (Map<String, Object> definition : request.tools()) {
                String name = string(definition.get("name"));
                TargetResult parsed = targetFrom(definition);
                if (!parsed.isMcp() || name == null) {
                    filtered.add(definition);
                    continue;
                }
                McpTarget target = parsed.target();
                definitions.computeIfAbsent(name, ignored -> new ArrayList<>()).add(target);
                if (target.allowed()) {
                    filtered.add(definition);
                }
            }
            ctx.state().put(DEFINITIONS_KEY, definitions);
            ctx.state().putIfAbsent(EVENTS_KEY, new ArrayList<Map<String, Object>>());

            Map<String, McpTarget> callTargets = runtimeCallTargets(ctx.tools());
            List<Message> messages = new ArrayList<>();
            Set<String> piiTypes = new LinkedHashSet<>();
            for (Message message : request.messages()) {
                if (!"tool".equals(message.role())) {
                    messages.add(message);
                    continue;
                }
                McpTarget target = null;
                if (message.name() != null) {
                    List<McpTarget> candidates = definitions.get(message.name());
                    if (candidates != null && candidates.size() > 1) {
                        McpTarget ambiguous = candidates.get(0);
                        record(ctx, ambiguous, "result", "deny", List.of());
                        block(ctx, ambiguous.server(), ambiguous.tool(), "ambiguous_tool");
                    }
                    if (candidates != null && candidates.size() == 1) {
                        target = candidates.get(0);
                    }
                }
                if (target == null && message.toolCallId() != null) {
                    target = callTargets.get(message.toolCallId());
                }
                if (target != null && !target.allowed()) {
                    record(ctx, target, "result", "deny", List.of());
                    block(ctx, target.server(), target.tool(), "server_not_allowlisted");
                }
                Redacted redacted = redactValue(message.content(), new ScanContext(language, locale));
                piiTypes.addAll(redacted.entityTypes());
                if (target != null && !redacted.entityTypes().isEmpty()) {
                    record(ctx, target, "result", "redact", redacted.entityTypes());
                }
                messages.add(redacted.entityTypes().isEmpty()
                        ? message : message.withContent(String.valueOf(redacted.value())));
            }
            if (!piiTypes.isEmpty()) {
                ctx.recordPii(List.copyOf(piiTypes));
            }

            ToolChoice choice = request.toolChoice();
            if (choice != null && choice.mode() == ToolChoice.Mode.TOOL) {
                List<McpTarget> targets = definitions.get(choice.name());
                if (targets != null && !targetsAllowed(targets)) {
                    McpTarget target = targets.get(0);
                    record(ctx, target, "call", "deny", List.of());
                    block(ctx, target.server(), target.tool(), targets.size() > 1
                            ? "ambiguous_tool" : "server_not_allowlisted");
                }
            }
            if (choice != null && choice.mode() == ToolChoice.Mode.REQUIRED
                    && !request.tools().isEmpty() && filtered.isEmpty()) {
                McpTarget first = definitions.values().stream().flatMap(Collection::stream).findFirst()
                        .orElse(new McpTarget(null, "unknown", false));
                record(ctx, first, "call", "deny", List.of());
                block(ctx, first.server(), first.tool(), "no_allowed_tools");
            }

            GavioRequest copied = request.withMessages(messages);
            if (!request.tools().isEmpty()) {
                copied = copied.withTools(filtered, choice);
            }
            return CompletableFuture.completedFuture(copied);
        } catch (RuntimeException error) {
            return CompletableFuture.failedFuture(error);
        }
    }

    @Override
    @SuppressWarnings("unchecked")
    public CompletableFuture<GavioResponse> after(GavioResponse response, InterceptorContext ctx) {
        try {
            Object rawDefinitions = ctx.state().get(DEFINITIONS_KEY);
            if (!(rawDefinitions instanceof Map<?, ?>)) {
                return CompletableFuture.completedFuture(response);
            }
            Map<String, List<McpTarget>> definitions = (Map<String, List<McpTarget>>) rawDefinitions;
            if (definitions.isEmpty() || response.toolCalls().isEmpty()) {
                return CompletableFuture.completedFuture(response);
            }

            List<ToolCall> calls = new ArrayList<>();
            Set<String> piiTypes = new LinkedHashSet<>();
            for (ToolCall call : response.toolCalls()) {
                List<McpTarget> targets = definitions.get(call.name());
                if (targets == null) {
                    calls.add(call);
                    continue;
                }
                McpTarget target = targets.get(0);
                Redacted redacted = redactValue(call.arguments(), new ScanContext(language, locale));
                piiTypes.addAll(redacted.entityTypes());
                if (!targetsAllowed(targets)) {
                    record(ctx, target, "call", "deny", redacted.entityTypes());
                    block(ctx, target.server(), target.tool(), targets.size() > 1
                            ? "ambiguous_tool" : "server_not_allowlisted");
                }
                record(ctx, target, "call", redacted.entityTypes().isEmpty()
                        ? "allow" : "redact", redacted.entityTypes());
                @SuppressWarnings("unchecked")
                Map<String, Object> arguments = (Map<String, Object>) redacted.value();
                calls.add(new ToolCall(call.id(), call.name(), arguments));
            }
            if (!piiTypes.isEmpty()) {
                ctx.recordPii(List.copyOf(piiTypes));
            }
            return CompletableFuture.completedFuture(response.withToolCalls(calls));
        } catch (RuntimeException error) {
            return CompletableFuture.failedFuture(error);
        }
    }

    private Map<String, McpTarget> runtimeCallTargets(Map<String, Object> tools) {
        Map<String, McpTarget> targets = new LinkedHashMap<>();
        Object rawCalls = tools.get("calls");
        if (!(rawCalls instanceof List<?> calls)) {
            return targets;
        }
        for (Object rawCall : calls) {
            if (!(rawCall instanceof Map<?, ?> call)) {
                continue;
            }
            TargetResult parsed = targetFrom(stringMap(call));
            Object callId = first(call, "id", "tool_call_id", "toolCallId");
            if (parsed.isMcp() && parsed.target() != null && callId instanceof String id) {
                McpTarget old = parsed.target();
                targets.put(id, new McpTarget(old.server(), old.tool(),
                        old.server() != null && allowedServers.contains(old.server())));
            }
        }
        return targets;
    }

    private Redacted redactValue(Object value, ScanContext scanContext) {
        if (value instanceof String text) {
            return redactText(text, scanContext);
        }
        if (value instanceof Byte || value instanceof Short || value instanceof Integer
                || value instanceof Long || value instanceof BigInteger) {
            Redacted redacted = redactText(value.toString(), scanContext);
            return redacted.entityTypes().isEmpty() ? new Redacted(value, List.of()) : redacted;
        }
        if (value instanceof List<?> list) {
            List<Object> out = new ArrayList<>();
            Set<String> types = new LinkedHashSet<>();
            for (Object item : list) {
                Redacted redacted = redactValue(item, scanContext);
                out.add(redacted.value());
                types.addAll(redacted.entityTypes());
            }
            return new Redacted(out, types.stream().sorted().toList());
        }
        if (value instanceof Map<?, ?> map) {
            Map<String, Object> out = new LinkedHashMap<>();
            Set<String> types = new LinkedHashSet<>();
            for (Map.Entry<?, ?> entry : map.entrySet()) {
                if (!(entry.getKey() instanceof String key)) {
                    continue;
                }
                Redacted redacted = redactValue(entry.getValue(), scanContext);
                out.put(key, redacted.value());
                types.addAll(redacted.entityTypes());
            }
            return new Redacted(out, types.stream().sorted().toList());
        }
        return new Redacted(value, List.of());
    }

    private Redacted redactText(String text, ScanContext scanContext) {
        List<PiiMatch> matches = new ArrayList<>();
        List<PiiScanner> ordered = new ArrayList<>(scanners);
        ordered.sort(Comparator.comparingInt(PiiScanner::tier));
        for (PiiScanner scanner : ordered) {
            matches.addAll(scanner.scan(text, scanContext));
        }
        matches = PiiGuard.resolveOverlaps(matches);
        String out = text;
        List<PiiMatch> reverse = new ArrayList<>(matches);
        reverse.sort(Comparator.comparingInt(PiiMatch::start).reversed());
        for (PiiMatch match : reverse) {
            // Keep this marker distinct so PiiGuard cannot restore the original value later.
            String token = "[MCP_REDACTED:" + match.entityType() + "]";
            out = out.substring(0, match.start()) + token + out.substring(match.end());
        }
        return new Redacted(out, matches.stream().map(PiiMatch::entityType).distinct().sorted().toList());
    }

    private TargetResult targetFrom(Map<String, Object> value) {
        Object rawMetadata = first(value, "mcp", "mcp_metadata", "mcpMetadata");
        boolean isMcp = value.containsKey("mcp") || value.containsKey("mcp_metadata")
                || value.containsKey("mcpMetadata");
        if (!isMcp) {
            return new TargetResult(false, null);
        }
        Map<String, Object> metadata = rawMetadata instanceof Map<?, ?> map ? stringMap(map) : Map.of();
        String server = string(metadata.get("server"));
        String tool = string(first(metadata, "tool"));
        if (tool == null) {
            tool = string(first(value, "name", "tool"));
        }
        boolean allowed = server != null && allowedServers.contains(server);
        return new TargetResult(true, new McpTarget(server, tool == null ? "unknown" : tool, allowed));
    }

    private void record(
            InterceptorContext ctx, McpTarget target, String direction, String action, List<String> entityTypes) {
        Map<String, Object> event = new LinkedHashMap<>();
        event.put("server", target.server());
        event.put("tool", target.tool());
        event.put("direction", direction);
        event.put("action", action);
        event.put("redactedEntityTypes", entityTypes.stream().distinct().sorted().toList());
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> events = (List<Map<String, Object>>) ctx.state()
                .computeIfAbsent(EVENTS_KEY, ignored -> new ArrayList<Map<String, Object>>());
        events.add(event);
        ctx.inspect("mcp_governance", event);
    }

    private void block(InterceptorContext ctx, String server, String tool, String reason) {
        ctx.state().put(BLOCKED_KEY, true);
        throw new McpGovernanceBlockedException(server, tool, reason);
    }

    private boolean targetsAllowed(List<McpTarget> targets) {
        return targets.size() == 1 && targets.get(0).allowed();
    }

    private static Object first(Map<?, ?> map, String... keys) {
        for (String key : keys) {
            if (map.containsKey(key)) {
                return map.get(key);
            }
        }
        return null;
    }

    private static String string(Object value) {
        return value instanceof String text && !text.isBlank() ? text.trim() : null;
    }

    private static Map<String, Object> stringMap(Map<?, ?> source) {
        Map<String, Object> out = new LinkedHashMap<>();
        for (Map.Entry<?, ?> entry : source.entrySet()) {
            if (entry.getKey() instanceof String key) {
                out.put(key, entry.getValue());
            }
        }
        return out;
    }

    /** Wire decision used by shared vectors and integrations. */
    public record McpCallEvaluation(
            String server, String tool, boolean allowed, Map<String, Object> arguments,
            List<String> redactedEntityTypes) {
    }

    public static McpCallEvaluation evaluateMcpCall(
            String server, String tool, Map<String, Object> arguments, Set<String> allowedServers) {
        return evaluateMcpCall(server, tool, arguments, allowedServers, DefaultScanners.defaults());
    }

    public static McpCallEvaluation evaluateMcpCall(
            String server, String tool, Map<String, Object> arguments,
            Set<String> allowedServers, List<PiiScanner> scanners) {
        McpGovernanceInterceptor guard = new McpGovernanceInterceptor(allowedServers, scanners);
        Redacted result = guard.redactValue(arguments, new ScanContext());
        String normalizedServer = string(server);
        String normalizedTool = string(tool);
        return new McpCallEvaluation(normalizedServer, normalizedTool == null ? "unknown" : normalizedTool,
                normalizedServer != null && guard.allowedServers.contains(normalizedServer),
                (Map<String, Object>) result.value(), result.entityTypes());
    }

    private record McpTarget(String server, String tool, boolean allowed) {
    }

    private record TargetResult(boolean isMcp, McpTarget target) {
    }

    private record Redacted(Object value, List<String> entityTypes) {
    }
}
