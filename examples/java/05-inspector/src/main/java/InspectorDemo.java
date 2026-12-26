import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.pii.PiiGuard;
import io.gavio.inspector.InspectorOperationSpan;

/** Multi-agent trace walkthrough in the embedded Gavio Inspector. */
public final class InspectorDemo {
    public static void main(String[] args) throws Exception {
        Gateway gateway = Gateway.builder()
                .devMode(true)
                .inspect(true)
                .use(PiiGuard.builder().build())
                .build();
        String session = "sess-inspector-demo";
        String rootRunId = "run-inspector-demo";
        GavioResponse plan = gateway.complete(GavioRequest.builder()
                .message("user", "Plan a briefing for jan@example.com")
                .agentId("orchestrator")
                .sessionId(session)
                .metadata("runId", rootRunId)
                .build()).join();

        // App-side work is recorded explicitly. Only safe counters and labels
        // enter Inspector; pretend memory matches and tool results stay local.
        var memorySpan = gateway.inspector().startOperation(new InspectorOperationSpan.Start(
                rootRunId, InspectorOperationSpan.Kind.MEMORY, "context.lookup",
                null, "researcher", session, null, "briefing-memory"));
        memorySpan.finish(new InspectorOperationSpan.Finish(
                InspectorOperationSpan.Status.OK, null, 2, 18, false, null));
        var toolSpan = gateway.inspector().startOperation(new InspectorOperationSpan.Start(
                rootRunId, InspectorOperationSpan.Kind.TOOL, "search_sources",
                null, "researcher", session, "call_demo_search", null));
        toolSpan.finish(new InspectorOperationSpan.Finish(
                InspectorOperationSpan.Status.OK, null, 3, null, null, null));

        for (String[] agent : new String[][] {
                {"researcher", "Collect facts for the briefing (IBAN NL91ABNA0417164300 on file)"},
                {"writer", "Draft the briefing from the research notes"}
        }) {
            gateway.complete(GavioRequest.builder()
                    .message("user", agent[1])
                    .agentId(agent[0])
                    .parentTraceId(plan.traceId())
                    .sessionId(session)
                    .metadata("runId", rootRunId)
                    .build()).join();
        }

        int port = gateway.inspector().port();
        System.out.println("\nInspector: http://127.0.0.1:" + port);
        System.out.println("  · Traces   — waterfall per request: interceptor spans + provider call");
        System.out.println("  · a trace  — PII diff: original vs redacted");
        System.out.println("  · DAG      — orchestrator → researcher/writer graph");
        System.out.println("  · Sessions — " + session + " with per-session totals");
        System.out.println("  · Flow     — model calls plus app-side memory/tool work for " + rootRunId);
        System.out.print("\nOpen the UI, then press Enter to exit... ");
        System.out.flush();
        System.in.read();
        gateway.inspector().stop();
    }
}
