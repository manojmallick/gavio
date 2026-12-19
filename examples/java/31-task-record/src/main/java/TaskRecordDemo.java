import io.gavio.Gateway;
import io.gavio.GavioException.BudgetExceededException;
import io.gavio.GavioRequest;
import io.gavio.PricingProvider;
import io.gavio.inspector.InspectorAnalytics;
import io.gavio.interceptors.governance.BudgetPolicyControl;
import io.gavio.interceptors.governance.BudgetPolicyV2;
import io.gavio.interceptors.governance.InMemoryBudgetStore;
import io.gavio.providers.MockProvider;
import java.util.concurrent.CompletionException;
import java.util.List;
import java.util.Map;

/** Show per-agent task budgets and content-free task totals. */
public final class TaskRecordDemo {
    public static void main(String[] args) throws Exception {
        String runId = "demo-task-agent-budget";
        String sessionId = "demo-session-agent-budget";
        BudgetPolicyV2 policy = new BudgetPolicyV2(
                "per-agent-task-total", "task_agent", null, "total", 0.03, 0.8,
                "block", List.of(), null, Map.of());
        InMemoryBudgetStore store = new InMemoryBudgetStore();
        PricingProvider pricing = new PricingProvider(Map.of("mock", new double[] {10.0, 0.0}));
        Gateway gateway = Gateway.builder()
                .devMode(true)
                .inspect(true)
                .adapter(new MockProvider("ok", "mock-1", pricing))
                .model("mock")
                .use(BudgetPolicyControl.builder(policy)
                        .store(store)
                        .estimatedRequestCostUsd(0.02)
                        .build())
                .build();
        var root = gateway.complete(GavioRequest.builder()
                .message("user", "Plan")
                .agentId("planner")
                .sessionId(sessionId)
                .metadata("runId", runId)
                .build()).join();

        complete(gateway, "coder", "Code", root.traceId(), sessionId, runId);
        complete(gateway, "planner", "Review", root.traceId(), sessionId, runId);
        try {
            complete(gateway, "planner", "Finalize", root.traceId(), sessionId, runId);
        } catch (CompletionException error) {
            if (!(error.getCause() instanceof BudgetExceededException)) {
                throw error;
            }
            System.out.println("Planner's task budget blocked the final call: "
                    + error.getCause().getMessage());
        }

        System.out.printf("Planner spend: $%.4f%n",
                store.get("task_agent:" + runId + ":planner|total"));
        System.out.printf("Coder spend: $%.4f%n",
                store.get("task_agent:" + runId + ":coder|total"));

        List<Map<String, Object>> tasks = InspectorAnalytics.buildTaskRecords(
                gateway.inspector().buffer().summaries(0));
        System.out.println(tasks.get(0));
        System.out.println("\nInspector Tasks tab: http://127.0.0.1:" + gateway.inspector().port());
        System.out.print("Press Enter to stop the Inspector... ");
        System.in.read();
        gateway.inspector().stop();
    }

    private static void complete(
            Gateway gateway, String agentId, String content, String parentTraceId,
            String sessionId, String runId) {
        gateway.complete(GavioRequest.builder()
                .message("user", content)
                .agentId(agentId)
                .parentTraceId(parentTraceId)
                .sessionId(sessionId)
                .metadata("runId", runId)
                .build()).join();
    }
}
