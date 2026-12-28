import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.json.Json;
import io.gavio.providers.mistral.MistralAdapter;
import io.gavio.types.Message;
import io.gavio.types.Provider;
import java.util.List;
import java.util.Map;

public final class MistralChatDemo {
    private static final String DEFAULT_MODEL = "mistral-small-latest";

    public static void main(String[] args) {
        String model = System.getenv().getOrDefault("MISTRAL_MODEL", DEFAULT_MODEL);
        String region = System.getenv().getOrDefault("MISTRAL_REGION", "global");
        List<Message> messages = List.of(
                Message.of("system", "Answer clearly and briefly."),
                Message.of("user", "Give one practical tip for debugging an agent tool call."));
        MistralAdapter adapter = MistralAdapter.builder().region(region).build();
        GavioRequest request = GavioRequest.builder().provider(Provider.MISTRAL)
                .model(model).messages(messages).build();

        if (!"1".equals(System.getenv("GAVIO_MISTRAL_LIVE"))) {
            System.out.println("Offline preview. No LLM provider was called.");
            System.out.println(Json.write(Map.of(
                    "endpointRegions", adapter.endpointRegions().stream().map(regionInfo -> regionInfo.toMap()).toList(),
                    "request", MistralAdapter.toProviderPayload(request))));
            System.out.println("Set GAVIO_MISTRAL_LIVE=1 to explicitly enable a real request.");
            return;
        }

        Gateway gateway = Gateway.builder().adapter(adapter).model(model).build();
        GavioResponse response = gateway.complete(request).join();
        System.out.println(Json.write(Map.of(
                "provider", response.provider(),
                "model", response.model(),
                "modelVersion", response.modelVersion(),
                "usage", Map.of(
                        "promptTokens", response.usage().promptTokens(),
                        "completionTokens", response.usage().completionTokens(),
                        "totalTokens", response.usage().totalTokens()),
                "usageBasis", response.metadata().get("usageBasis"),
                "costAssessment", response.metadata().get("gavioCostAssessment"),
                "providerRequestId", response.metadata().getOrDefault("providerRequestId", ""))));
    }
}
