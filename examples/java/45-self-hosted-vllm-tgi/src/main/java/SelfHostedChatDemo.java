import com.sun.net.httpserver.HttpServer;
import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.json.Json;
import io.gavio.providers.ProviderAdapter;
import io.gavio.providers.selfhosted.TgiAdapter;
import io.gavio.providers.selfhosted.VllmAdapter;
import io.gavio.types.Message;
import io.gavio.types.Provider;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;

public final class SelfHostedChatDemo {
    private static final String DEFAULT_MODEL = "fixture-chat-model";

    public static void main(String[] args) throws Exception {
        String engine = System.getenv().getOrDefault("GAVIO_SELF_HOSTED_ENGINE", "vllm").toLowerCase();
        if (!engine.equals("vllm") && !engine.equals("tgi")) {
            throw new IllegalArgumentException("GAVIO_SELF_HOSTED_ENGINE must be 'vllm' or 'tgi'");
        }
        boolean live = "1".equals(System.getenv("GAVIO_SELF_HOSTED_LIVE"));
        String model = System.getenv().getOrDefault("GAVIO_SELF_HOSTED_MODEL", DEFAULT_MODEL);
        if (live) {
            String port = engine.equals("vllm") ? "8000" : "8080";
            String baseUrl = System.getenv().getOrDefault(engine.toUpperCase() + "_BASE_URL", "http://localhost:" + port);
            run(engine, model, baseUrl, true);
            return;
        }

        HttpServer server = scriptedServer();
        server.start();
        try {
            run(engine, model, "http://127.0.0.1:" + server.getAddress().getPort(), false);
        } finally {
            server.stop(0);
        }
    }

    private static void run(String engine, String model, String baseUrl, boolean live) {
        ProviderAdapter adapter = engine.equals("vllm")
                ? VllmAdapter.builder().baseUrl(baseUrl).apiKey(live ? null : "").build()
                : TgiAdapter.builder().baseUrl(baseUrl).apiKey(live ? null : "").build();
        Gateway gateway = Gateway.builder().adapter(adapter).model(model).build();
        GavioRequest request = GavioRequest.builder().provider(Provider.coerce(engine)).model(model)
                .option("maxTokens", 64)
                .messages(List.of(
                        Message.of("system", "Answer clearly and briefly."),
                        Message.of("user", "Give one practical tip for debugging an agent tool call.")))
                .build();
        GavioResponse response = gateway.complete(request).join();
        System.out.println(Json.write(Map.of(
                "mode", live ? "self-hosted-live" : "scripted-local",
                "provider", response.provider(),
                "model", response.model(),
                "modelVersion", response.modelVersion(),
                "responseContent", response.content(),
                "usage", Map.of(
                        "promptTokens", response.usage().promptTokens(),
                        "completionTokens", response.usage().completionTokens(),
                        "totalTokens", response.usage().totalTokens()),
                "usageBasis", response.metadata().get("usageBasis"),
                "costAssessment", response.metadata().get("gavioCostAssessment"),
                "providerRequestId", response.metadata().getOrDefault("providerRequestId", ""),
                "endpointRegions", adapter.endpointRegions().stream().map(region -> region.toMap()).toList())));
    }

    private static HttpServer scriptedServer() throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/health", exchange -> {
            exchange.sendResponseHeaders(200, -1);
            exchange.close();
        });
        server.createContext("/v1/chat/completions", exchange -> {
            exchange.getRequestBody().readAllBytes();
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.getResponseHeaders().set("x-request-id", "scripted-self-hosted-request");
            byte[] body = "{\"id\":\"scripted-local-call\",\"model\":\"fixture-chat-model-v2\",\"choices\":[{\"index\":0,\"message\":{\"role\":\"assistant\",\"content\":\"Keep the tool schema and tool result visible in the trace.\"},\"finish_reason\":\"stop\"}],\"usage\":{\"prompt_tokens\":31,\"completion_tokens\":13,\"total_tokens\":44}}"
                    .getBytes(StandardCharsets.UTF_8);
            exchange.sendResponseHeaders(200, body.length);
            exchange.getResponseBody().write(body);
            exchange.close();
        });
        return server;
    }
}
