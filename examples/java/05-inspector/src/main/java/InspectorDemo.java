import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.pii.PiiGuard;

/** Multi-agent trace walkthrough in the embedded Gavio Inspector. */
public final class InspectorDemo {
    public static void main(String[] args) throws Exception {
        Gateway gateway = Gateway.builder()
                .devMode(true)
                .inspect(true)
                .use(PiiGuard.builder().build())
                .build();
        String session = "sess-inspector-demo";
        GavioResponse plan = gateway.complete(GavioRequest.builder()
                .message("user", "Plan a briefing for jan@example.com")
                .agentId("orchestrator")
                .sessionId(session)
                .build()).join();

        for (String[] agent : new String[][] {
                {"researcher", "Collect facts for the briefing (IBAN NL91ABNA0417164300 on file)"},
                {"writer", "Draft the briefing from the research notes"}
        }) {
            gateway.complete(GavioRequest.builder()
                    .message("user", agent[1])
                    .agentId(agent[0])
                    .parentTraceId(plan.traceId())
                    .sessionId(session)
                    .build()).join();
        }

        int port = gateway.inspector().port();
        System.out.println("\nInspector: http://127.0.0.1:" + port);
        System.out.println("  · Traces   — waterfall per request: interceptor spans + provider call");
        System.out.println("  · a trace  — PII diff: original vs redacted");
        System.out.println("  · DAG      — orchestrator → researcher/writer graph");
        System.out.println("  · Sessions — " + session + " with per-session totals");
        System.out.print("\nOpen the UI, then press Enter to exit... ");
        System.out.flush();
        System.in.read();
        gateway.inspector().stop();
    }
}
