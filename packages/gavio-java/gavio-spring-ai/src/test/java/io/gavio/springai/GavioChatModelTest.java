package io.gavio.springai;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.Gateway;
import io.gavio.GavioException.ResidencyPolicyBlockedException;
import io.gavio.interceptors.audit.AuditInterceptor;
import io.gavio.interceptors.audit.AuditRecord;
import io.gavio.interceptors.audit.AuditSink;
import io.gavio.interceptors.pii.PiiGuard;
import io.gavio.types.EndpointRegion;
import io.gavio.types.ResidencyRequirement;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import org.junit.jupiter.api.Test;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.messages.UserMessage;
import org.springframework.ai.chat.metadata.ChatResponseMetadata;
import org.springframework.ai.chat.metadata.ChatGenerationMetadata;
import org.springframework.ai.chat.metadata.DefaultUsage;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.model.Generation;
import org.springframework.ai.chat.prompt.ChatOptions;
import org.springframework.ai.chat.prompt.Prompt;
import org.springframework.ai.model.tool.ToolCallingChatOptions;
import org.springframework.ai.tool.ToolCallback;
import org.springframework.ai.tool.definition.ToolDefinition;
import reactor.core.publisher.Flux;

class GavioChatModelTest {

    @Test
    void routesPromptThroughPiiAuditAndAllowedResidency() {
        Fixture fixture = fixture(new EndpointRegion("eu-west-1", "eu"));
        String promptText = "Contact ivy@example.com about the request.";
        fixture.delegate().responder = prompt -> response(prompt.getContents(), List.of());

        ChatResponse result = fixture.model().call(new Prompt(new UserMessage(promptText)));

        assertEquals(promptText, result.getResult().getOutput().getText());
        assertEquals(1, fixture.delegate().prompts.size());
        assertFalse(fixture.delegate().prompts.get(0).getContents().contains("ivy@example.com"));
        assertNotNull(result.getMetadata().getId());
        assertEquals("mock", result.getMetadata().get("gavio") instanceof java.util.Map<?, ?> gavio
                ? gavio.get("provider")
                : null);
        assertEquals(1, fixture.sink().records.size());
        AuditRecord record = fixture.sink().records.get(0);
        assertTrue(record.piiEntityTypes().contains("EMAIL"));
        assertFalse(record.dataResidency().isEmpty());
        assertEquals("allow", record.dataResidency().get(0).get("outcome"));
    }

    @Test
    void preservesSpringToolCallbacksAndToolRequests() {
        Fixture fixture = fixture(new EndpointRegion("eu-west-1", "eu"));
        ToolDefinition definition = ToolDefinition.builder()
                .name("lookup")
                .description("Look up a fact")
                .inputSchema("{\"type\":\"object\",\"properties\":{\"query\":{\"type\":\"string\"}}}")
                .build();
        ToolCallback callback = new ToolCallback() {
            @Override
            public ToolDefinition getToolDefinition() {
                return definition;
            }

            @Override
            public String call(String input) {
                throw new UnsupportedOperationException("the test only sends tool definitions");
            }
        };
        fixture.delegate().responder = prompt -> response(
                "",
                List.of(new AssistantMessage.ToolCall("call-1", "function", "lookup", "{\"query\":\"gavio\"}")));
        ToolCallingChatOptions options = ToolCallingChatOptions.builder().toolCallbacks(callback).build();

        ChatResponse result = fixture.model().call(new Prompt(new UserMessage("find it"), options));

        assertEquals("lookup", result.getResult().getOutput().getToolCalls().get(0).name());
        ChatOptions delegateOptions = fixture.delegate().prompts.get(0).getOptions();
        ToolCallingChatOptions delegatedTools = assertInstanceOf(ToolCallingChatOptions.class, delegateOptions);
        assertEquals("lookup", delegatedTools.getToolCallbacks().get(0).getToolDefinition().name());
    }

    @Test
    void buffersStreamUntilGavioPostInterceptorsComplete() {
        Fixture fixture = fixture(new EndpointRegion("eu-west-1", "eu"));
        fixture.delegate().responder = prompt -> response("safe response", List.of());

        List<ChatResponse> chunks = fixture.model().stream(new Prompt(new UserMessage("hello"))).collectList().block();

        assertNotNull(chunks);
        assertEquals(1, chunks.size());
        assertEquals("safe response", chunks.get(0).getResult().getOutput().getText());
    }

    @Test
    void blocksResidencyMismatchBeforeCallingSpringModel() {
        Fixture fixture = fixture(new EndpointRegion("us-east-1", "us"));

        assertThrows(ResidencyPolicyBlockedException.class,
                () -> fixture.model().call(new Prompt(new UserMessage("private request"))));

        assertTrue(fixture.delegate().prompts.isEmpty());
        assertEquals("deny", fixture.sink().records.get(0).dataResidency().get(0).get("outcome"));
    }

    @Test
    void propagatesSpringProviderFailures() {
        Fixture fixture = fixture(new EndpointRegion("eu-west-1", "eu"));
        fixture.delegate().failure = new IllegalStateException("spring provider failed");

        IllegalStateException failure = assertThrows(IllegalStateException.class,
                () -> fixture.model().call(new Prompt(new UserMessage("hello"))));

        assertEquals("spring provider failed", failure.getMessage());
    }

    private static Fixture fixture(EndpointRegion endpoint) {
        RecordingChatModel delegate = new RecordingChatModel();
        CollectingAuditSink sink = new CollectingAuditSink();
        SpringAiProviderAdapter adapter = new SpringAiProviderAdapter(delegate, "mock", List.of(endpoint));
        Gateway gateway = Gateway.builder()
                .model("spring-ai-test")
                .adapter(adapter)
                .use(new AuditInterceptor(sink))
                .use(new PiiGuard())
                .build();
        GavioChatModel model = new GavioChatModel(
                gateway, adapter, delegate.getOptions(), "spring-ai-test", ResidencyRequirement.eu());
        return new Fixture(model, delegate, sink);
    }

    static ChatResponse response(String content, List<AssistantMessage.ToolCall> toolCalls) {
        AssistantMessage assistant = AssistantMessage.builder().content(content).toolCalls(toolCalls).build();
        Generation generation = new Generation(assistant, ChatGenerationMetadata.builder().finishReason("stop").build());
        return new ChatResponse(
                List.of(generation),
                ChatResponseMetadata.builder().model("delegate-model").usage(new DefaultUsage(2, 3)).build());
    }

    private record Fixture(GavioChatModel model, RecordingChatModel delegate, CollectingAuditSink sink) {}

    private static final class RecordingChatModel implements ChatModel {
        private final List<Prompt> prompts = new ArrayList<>();
        private java.util.function.Function<Prompt, ChatResponse> responder =
                prompt -> response("safe response", List.of());
        private RuntimeException failure;

        @Override
        public ChatResponse call(Prompt prompt) {
            prompts.add(prompt);
            if (failure != null) {
                throw failure;
            }
            return responder.apply(prompt);
        }

        @Override
        public Flux<ChatResponse> stream(Prompt prompt) {
            return Flux.defer(() -> Flux.just(call(prompt)));
        }

        @Override
        public ChatOptions getOptions() {
            return ChatOptions.builder().model("delegate-model").temperature(0.1).build();
        }

    }

    private static final class CollectingAuditSink implements AuditSink {
        private final List<AuditRecord> records = new ArrayList<>();

        @Override
        public CompletableFuture<Void> write(AuditRecord record) {
            records.add(record);
            return CompletableFuture.completedFuture(null);
        }
    }
}
