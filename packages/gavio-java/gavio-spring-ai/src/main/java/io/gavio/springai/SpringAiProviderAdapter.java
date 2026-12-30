package io.gavio.springai;

import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.json.Json;
import io.gavio.providers.ProviderAdapter;
import io.gavio.types.EndpointRegion;
import io.gavio.types.FinishReason;
import io.gavio.types.Message;
import io.gavio.types.TokenUsage;
import io.gavio.types.ToolCall;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.messages.SystemMessage;
import org.springframework.ai.chat.messages.ToolResponseMessage;
import org.springframework.ai.chat.messages.UserMessage;
import org.springframework.ai.chat.metadata.Usage;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.model.Generation;
import org.springframework.ai.chat.prompt.ChatOptions;
import org.springframework.ai.chat.prompt.Prompt;

/** Adapts a Spring AI provider model to the Gavio provider contract. */
public final class SpringAiProviderAdapter implements ProviderAdapter {

    private final ChatModel delegate;
    private final String providerName;
    private final List<EndpointRegion> endpointRegions;
    private final Map<String, ChatOptions> callOptions = new ConcurrentHashMap<>();

    public SpringAiProviderAdapter(
            ChatModel delegate, String providerName, List<EndpointRegion> endpointRegions) {
        this.delegate = delegate;
        this.providerName = providerName;
        this.endpointRegions = endpointRegions == null ? List.of() : List.copyOf(endpointRegions);
    }

    @Override
    public String providerName() {
        return providerName;
    }

    @Override
    public CompletableFuture<GavioResponse> complete(GavioRequest request) {
        try {
            ChatOptions options = callOptions.get(request.traceId());
            if (options == null) {
                options = delegate.getOptions();
            }
            ChatResponse response = delegate.call(new Prompt(toSpringMessages(request.messages()), options));
            return CompletableFuture.completedFuture(toGavioResponse(request, response));
        } catch (RuntimeException failure) {
            return CompletableFuture.failedFuture(failure);
        }
    }

    @Override
    public CompletableFuture<Boolean> healthCheck() {
        return CompletableFuture.completedFuture(true);
    }

    @Override
    public List<EndpointRegion> endpointRegions() {
        return endpointRegions;
    }

    ChatOptions defaultOptions() {
        return delegate.getOptions();
    }

    void registerCallOptions(String traceId, ChatOptions options) {
        if (options != null) {
            callOptions.put(traceId, options);
        }
    }

    void clearCallOptions(String traceId) {
        callOptions.remove(traceId);
    }

    private static List<org.springframework.ai.chat.messages.Message> toSpringMessages(List<Message> messages) {
        List<org.springframework.ai.chat.messages.Message> result = new ArrayList<>();
        for (Message message : messages) {
            switch (message.role()) {
                case "system", "developer" -> result.add(new SystemMessage(message.content()));
                case "user" -> result.add(new UserMessage(message.content()));
                case "assistant" -> {
                    List<AssistantMessage.ToolCall> calls = message.toolCalls().stream()
                            .map(call -> new AssistantMessage.ToolCall(
                                    call.id(), "function", call.name(), Json.write(call.arguments())))
                            .toList();
                    result.add(AssistantMessage.builder().content(message.content()).toolCalls(calls).build());
                }
                case "tool" -> {
                    ToolResponseMessage.ToolResponse response = new ToolResponseMessage.ToolResponse(
                            message.toolCallId(), message.name(), message.content());
                    result.add(ToolResponseMessage.builder().responses(List.of(response)).build());
                }
                default -> throw new IllegalArgumentException(
                        "Unsupported Gavio message role for Spring AI: " + message.role());
            }
        }
        return result;
    }

    private GavioResponse toGavioResponse(GavioRequest request, ChatResponse response) {
        if (response == null || response.getResult() == null) {
            throw new IllegalStateException("Spring AI delegate returned no generation");
        }
        Generation generation = response.getResult();
        AssistantMessage assistant = generation.getOutput();
        List<ToolCall> calls = assistant.getToolCalls().stream()
                .map(call -> new ToolCall(
                        call.id() == null || call.id().isBlank() ? "call_0_" + call.name() : call.id(),
                        call.name(),
                        Json.parseObject(call.arguments() == null || call.arguments().isBlank()
                                ? "{}"
                                : call.arguments())))
                .toList();
        Usage usage = response.getMetadata() == null ? null : response.getMetadata().getUsage();
        TokenUsage tokenUsage = usage == null
                ? new TokenUsage()
                : new TokenUsage(valueOrZero(usage.getPromptTokens()), valueOrZero(usage.getCompletionTokens()));
        String model = response.getMetadata() == null ? null : response.getMetadata().getModel();
        String finishReason = generation.getMetadata() == null ? null : generation.getMetadata().getFinishReason();
        FinishReason reason = finishReason(calls, finishReason);
        return GavioResponse.builder()
                .traceId(request.traceId())
                .provider(providerName)
                .model(model == null || model.isBlank() ? request.model() : model)
                .content(assistant.getText())
                .usage(tokenUsage)
                .toolCalls(calls)
                .finishReason(reason)
                .build();
    }

    private static int valueOrZero(Integer value) {
        return value == null ? 0 : value;
    }

    private static FinishReason finishReason(List<ToolCall> calls, String raw) {
        if (!calls.isEmpty()) {
            return FinishReason.TOOL_CALLS;
        }
        if (raw == null || raw.isBlank()) {
            return FinishReason.STOP;
        }
        try {
            return FinishReason.fromValue(raw.toLowerCase());
        } catch (IllegalArgumentException ignored) {
            return FinishReason.OTHER;
        }
    }
}
