import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.GavioException.McpGovernanceBlockedException;
import io.gavio.interceptors.InterceptorContext;
import io.gavio.interceptors.audit.AuditInterceptor;
import io.gavio.interceptors.audit.AuditRecord;
import io.gavio.interceptors.audit.AuditSink;
import io.gavio.interceptors.pii.McpGovernanceInterceptor;
import io.gavio.json.Json;
import io.gavio.types.Message;
import io.gavio.types.Provider;
import io.gavio.types.ToolCall;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.CopyOnWriteArrayList;

/** Offline demonstration of request-scoped MCP governance across replicas. */
public final class McpMultiReplicaDemo {

    private static final String IBAN = "NL91ABNA0417164300";
    private static final String SECRET = "sk-ant-abcdef0123456789ABCDEF0123";

    private McpMultiReplicaDemo() {}

    public static void main(String[] args) {
        CollectingAuditSink sink = new CollectingAuditSink();
        Map<String, Replica> replicas = Map.of(
                "replica-a", new Replica("replica-a", sink),
                "replica-b", new Replica("replica-b", sink));
        List<Map<String, Object>> scenarios = List.of(
                scenario("sequential", "replica-a", "replica-a-sensitive", "payments", Map.of(
                        "iban", IBAN, "credential", SECRET)),
                scenario("concurrent", "replica-b", "replica-b-clean", "payments", Map.of("memo", "invoice 82")),
                scenario("sequential", "replica-a", "replica-a-denied", "unknown", Map.of("contact", "ops@example.com")),
                scenario("sequential", "replica-a", "replica-a-after-denial", "payments", Map.of("memo", "invoice 83")));
        List<Map<String, Object>> results = new ArrayList<>();
        for (Map<String, Object> item : scenarios) {
            if ("sequential".equals(item.get("mode"))) {
                results.add(runRequest(replicas.get(item.get("replica")), item));
            }
        }
        List<CompletableFuture<Map<String, Object>>> runs = scenarios.stream()
                .filter(item -> "concurrent".equals(item.get("mode")))
                .map(item -> CompletableFuture.supplyAsync(() -> runRequest(replicas.get(item.get("replica")), item)))
                .toList();
        CompletableFuture.allOf(runs.toArray(CompletableFuture[]::new)).join();
        results.addAll(runs.stream().map(CompletableFuture::join).toList());
        System.out.println(Json.write(results));
    }

    private static Map<String, Object> scenario(
            String mode, String replica, String traceId, String server, Map<String, Object> arguments) {
        return Map.of(
                "mode", mode,
                "replica", replica,
                "traceId", traceId,
                "server", server,
                "tool", "transfer",
                "arguments", arguments);
    }

    private static Map<String, Object> mcpTool(String server) {
        Map<String, Object> metadata = new LinkedHashMap<>();
        metadata.put("server", server);
        return Map.of(
                "name", "transfer",
                "description", "Scripted payment tool",
                "parameters", Map.of("type", "object", "properties", Map.of()),
                "mcp", metadata);
    }

    private static Map<String, Object> runRequest(Replica replica, Map<String, Object> scenario) {
        String traceId = String.valueOf(scenario.get("traceId"));
        String server = String.valueOf(scenario.get("server"));
        @SuppressWarnings("unchecked")
        Map<String, Object> arguments = (Map<String, Object>) scenario.get("arguments");
        GavioRequest request = GavioRequest.builder()
                .traceId(traceId)
                .model("mock")
                .provider(Provider.MOCK)
                .messages(List.of(Message.of("user", "Process this scripted request.")))
                .tools(List.of(mcpTool(server)))
                .build();
        InterceptorContext ctx = new InterceptorContext(traceId);
        replica.audit().before(request, ctx).join();
        var filtered = replica.guard().before(request, ctx).join();
        List<String> visibleTools = filtered.tools().stream()
                .map(tool -> String.valueOf(tool.get("name"))).toList();
        boolean allowed = "payments".equals(server);
        if (allowed != visibleTools.contains("transfer")) {
            throw new IllegalStateException(traceId + " has an inconsistent filtered tool list");
        }

        GavioResponse response = GavioResponse.builder()
                .traceId(traceId)
                .content("")
                .model("mock")
                .provider("mock")
                .toolCalls(List.of(new ToolCall("call-" + traceId, "transfer", arguments)))
                .build();
        GavioResponse governed = null;
        try {
            governed = replica.guard().after(response, ctx).join();
        } catch (CompletionException error) {
            if (!(error.getCause() instanceof McpGovernanceBlockedException)) throw error;
            replica.audit().onError(error.getCause(), ctx);
        }
        if (governed != null) replica.audit().after(governed, ctx).join();

        AuditRecord record = replica.records().stream()
                .filter(item -> item.traceId().equals(traceId))
                .findFirst().orElseThrow(() -> new IllegalStateException("audit record missing"));
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("replica", replica.name());
        result.put("traceId", traceId);
        result.put("status", record.status());
        result.put("mcpCalls", record.mcpCalls());
        if (governed != null) result.put("arguments", governed.toolCalls().get(0).arguments());
        return result;
    }

    private record Replica(String name, McpGovernanceInterceptor guard, AuditInterceptor audit,
            List<AuditRecord> records) {
        Replica(String name, CollectingAuditSink sink) {
            this(name, new McpGovernanceInterceptor(Set.of("payments")),
                    new AuditInterceptor(sink, false), sink.records);
        }
    }

    private static final class CollectingAuditSink implements AuditSink {
        private final List<AuditRecord> records = new CopyOnWriteArrayList<>();

        @Override
        public CompletableFuture<Void> write(AuditRecord record) {
            records.add(record);
            return CompletableFuture.completedFuture(null);
        }
    }
}
