package io.gavio.springai;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertSame;

import io.gavio.GavioRequest;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.metadata.ChatGenerationMetadata;
import org.springframework.ai.chat.metadata.ChatResponseMetadata;
import org.springframework.ai.chat.metadata.DefaultUsage;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.model.Generation;
import org.springframework.ai.chat.prompt.ChatOptions;
import org.springframework.ai.chat.prompt.Prompt;
import reactor.core.publisher.Flux;

class SpringAiProviderAdapterTest {

    @Test
    void mapsGavioRequestAndProviderUsage() {
        RecordingChatModel delegate = new RecordingChatModel();
        SpringAiProviderAdapter adapter = new SpringAiProviderAdapter(delegate, "mock", List.of());
        GavioRequest request = GavioRequest.builder()
                .model("spring-ai-test")
                .message("user", "hello")
                .build();

        var response = adapter.complete(request).join();

        assertEquals("hello", delegate.prompt.getContents());
        assertEquals("provider answer", response.content());
        assertEquals(7, response.usage().promptTokens());
        assertEquals(4, response.usage().completionTokens());
        assertEquals("mock", response.provider());
    }

    @Test
    void forwardsTheOriginalChatOptionsToTheProviderModel() {
        RecordingChatModel delegate = new RecordingChatModel();
        SpringAiProviderAdapter adapter = new SpringAiProviderAdapter(delegate, "mock", List.of());
        GavioRequest request = GavioRequest.builder()
                .model("spring-ai-test")
                .message("user", "hello")
                .build();
        ChatOptions options = ChatOptions.builder().model("chosen-model").temperature(0.2).build();
        adapter.registerCallOptions(request.traceId(), options);

        adapter.complete(request).join();

        assertSame(options, delegate.prompt.getOptions());
        adapter.clearCallOptions(request.traceId());
    }

    private static final class RecordingChatModel implements ChatModel {
        private Prompt prompt;

        @Override
        public ChatResponse call(Prompt prompt) {
            this.prompt = prompt;
            AssistantMessage output = AssistantMessage.builder().content("provider answer").build();
            Generation generation = new Generation(
                    output, ChatGenerationMetadata.builder().finishReason("stop").build());
            return new ChatResponse(
                    List.of(generation),
                    ChatResponseMetadata.builder().model("provider-model").usage(new DefaultUsage(7, 4)).build());
        }

        @Override
        public Flux<ChatResponse> stream(Prompt prompt) {
            return Flux.defer(() -> Flux.just(call(prompt)));
        }

        @Override
        public ChatOptions getOptions() {
            return ChatOptions.builder().model("default-model").build();
        }
    }
}
