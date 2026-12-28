import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.json.Json;
import io.gavio.providers.bedrock.BedrockAdapter;
import io.gavio.types.Message;
import io.gavio.types.Provider;
import java.util.List;
import java.util.Map;

public final class BedrockConverseDemo {
    private static final String DEFAULT_MODEL = "anthropic.claude-3-5-haiku-20241022-v1:0";

    public static void main(String[] args) {
        String model = System.getenv().getOrDefault("BEDROCK_MODEL_ID", DEFAULT_MODEL);
        List<Message> messages = List.of(
                Message.of("system", "Answer clearly and briefly."),
                Message.of("user", "What information should an LLM audit record omit?"));

        if (!"1".equals(System.getenv("GAVIO_BEDROCK_LIVE"))) {
            GavioRequest request = GavioRequest.builder()
                    .provider(Provider.BEDROCK).model(model).messages(messages).residency("eu").build();
            System.out.println("Offline preview. No LLM provider was called.");
            System.out.println(Json.write(BedrockAdapter.toProviderPayload(request)));
            System.out.println("Set GAVIO_BEDROCK_LIVE=1 to explicitly enable a real request.");
            return;
        }

        Gateway gateway = Gateway.builder()
                .adapter(BedrockAdapter.builder().build())
                .model(model)
                .build();
        GavioResponse response = gateway.complete(GavioRequest.builder()
                .provider(Provider.BEDROCK).model(model).messages(messages).residency("eu").build()).join();
        System.out.println(response.content());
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
