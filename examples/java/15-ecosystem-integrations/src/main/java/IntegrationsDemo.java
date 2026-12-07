import io.gavio.integrations.IntegrationAdapters;
import io.gavio.json.Json;
import java.util.List;
import java.util.Map;

/** Metadata-only ecosystem adapter payload tour. */
public final class IntegrationsDemo {
    public static void main(String[] args) {
        List<String> adapters = List.of(
                "litellm", "promptfoo", "langfuse", "openlit", "langchain", "langgraph", "vercel-ai-sdk");
        Map<String, Object> event = Map.of(
                "traceId", "trace_adapter_tour",
                "type", "trace.end",
                "data", Map.of(
                        "status", "ok",
                        "latencyMs", 73,
                        "costUsd", 0.0184,
                        "provider", "openai",
                        "model", "gpt-4o-mini",
                        "content", "synthetic response text that must not appear in output"));
        Map<String, Object> metadata = Map.of(
                "tenant", "acme",
                "feature", "support-chat",
                "environment", "dev",
                "workflow", "adapter-tour",
                "prompt", "synthetic prompt text that must not appear in output");
        List<String> forbidden = List.of(String.valueOf(((Map<?, ?>) event.get("data")).get("content")),
                String.valueOf(metadata.get("prompt")));

        for (String adapter : adapters) {
            Map<String, Object> result = IntegrationAdapters.payload(adapter, event, metadata, "support.release");
            String serialized = Json.write(result);
            if (forbidden.stream().anyMatch(serialized::contains)) {
                throw new IllegalStateException(adapter + " payload exposed raw prompt or response content");
            }
            @SuppressWarnings("unchecked")
            Map<String, Object> payload = (Map<String, Object>) result.get("payload");
            System.out.printf("%s: %s; payload keys=%s; raw content omitted%n",
                    adapter, result.get("kind"), payload.keySet());
        }
    }
}
