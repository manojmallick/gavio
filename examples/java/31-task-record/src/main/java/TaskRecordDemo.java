import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.inspector.InspectorAnalytics;
import java.util.List;
import java.util.Map;

/** Show content-free task totals for an orchestrator and its worker calls. */
public final class TaskRecordDemo {
    public static void main(String[] args) throws Exception {
        Gateway gateway = Gateway.builder().devMode(true).inspect(true).build();
        String runId = "demo-task-31";
        String sessionId = "demo-session-31";
        var root = gateway.complete(GavioRequest.builder()
                .message("user", "Plan a short market research task.")
                .agentId("planner")
                .sessionId(sessionId)
                .metadata("runId", runId)
                .build()).join();

        for (String[] agent : new String[][] {
                {"researcher", "Find three public market signals."},
                {"writer", "Summarize the research signals."}
        }) {
            gateway.complete(GavioRequest.builder()
                    .message("user", agent[1])
                    .agentId(agent[0])
                    .parentTraceId(root.traceId())
                    .sessionId(sessionId)
                    .metadata("runId", runId)
                    .build()).join();
        }

        List<Map<String, Object>> tasks = InspectorAnalytics.buildTaskRecords(
                gateway.inspector().buffer().summaries(0));
        System.out.println(tasks.get(0));
        System.out.println("\nInspector Tasks tab: http://127.0.0.1:" + gateway.inspector().port());
        System.out.print("Press Enter to stop the Inspector... ");
        System.in.read();
        gateway.inspector().stop();
    }
}
