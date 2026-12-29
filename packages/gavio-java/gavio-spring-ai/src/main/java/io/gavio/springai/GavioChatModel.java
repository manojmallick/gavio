package io.gavio.springai;

import io.gavio.CancellationToken;
import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.json.Json;
import io.gavio.types.Message;
import io.gavio.types.Provider;
import io.gavio.types.ResidencyRequirement;
import io.gavio.types.ToolCall;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletionException;
import org.springframework.ai.chat.messages.AbstractMessage;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.messages.MessageType;
import org.springframework.ai.chat.messages.ToolResponseMessage;
import org.springframework.ai.chat.metadata.ChatGenerationMetadata;
import org.springframework.ai.chat.metadata.ChatResponseMetadata;
import org.springframework.ai.chat.metadata.DefaultUsage;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.model.Generation;
import org.springframework.ai.chat.prompt.ChatOptions;
import org.springframework.ai.chat.prompt.Prompt;
import org.springframework.ai.model.tool.ToolCallingChatOptions;
import org.springframework.ai.tool.ToolCallback;
import org.springframework.ai.chat.messages.part.MessagePart;
import org.springframework.ai.chat.messages.part.TextPart;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;

/** Spring AI ChatModel decorator that executes each call through a Gavio Gateway. */
public final class GavioChatModel implements ChatModel {

    private final Gateway gateway;
    private final SpringAiProviderAdapter providerAdapter;
    private final ChatOptions defaultOptions;
    private final String defaultModel;
    private final ResidencyRequirement residency;

    public GavioChatModel(
            Gateway gateway,
            SpringAiProviderAdapter providerAdapter,
            ChatOptions defaultOptions,
            String defaultModel,
            ResidencyRequirement residency) {
        this.gateway = gateway;
        this.providerAdapter = providerAdapter;
        this.defaultOptions = defaultOptions;
        this.defaultModel = defaultModel;
        this.residency = residency;
    }

    @Override
    public ChatResponse call(Prompt prompt) {
        Call call = createCall(prompt, new CancellationToken());
        try {
            GavioResponse response = gateway.complete(call.request()).join();
            return toSpringResponse(response);
        } catch (CompletionException failure) {
            if (failure.getCause() instanceof RuntimeException runtime) {
                throw runtime;
            }
            throw failure;
        } finally {
            providerAdapter.clearCallOptions(call.request().traceId());
        }
    }

    @Override
    public Flux<ChatResponse> stream(Prompt prompt) {
        return Flux.defer(() -> {
            CancellationToken cancellationToken = new CancellationToken();
            Call call = createCall(prompt, cancellationToken);
            return Mono.fromFuture(gateway.complete(call.request()))
                    .map(this::toSpringResponse)
                    .doOnCancel(cancellationToken::cancel)
                    .doFinally(signal -> providerAdapter.clearCallOptions(call.request().traceId()))
                    .flux();
        });
    }

    @Override
    public ChatOptions getOptions() {
        return defaultOptions;
    }

    private Call createCall(Prompt prompt, CancellationToken cancellationToken) {
        ChatOptions options = prompt.getOptions() == null ? defaultOptions : prompt.getOptions();
        String model = options == null || options.getModel() == null || options.getModel().isBlank()
                ? defaultModel
                : options.getModel();
        List<Message> messages = toGavioMessages(prompt.getInstructions());
        GavioRequest request = GavioRequest.builder()
                .messages(messages)
                .model(model)
                .provider(Provider.coerce(providerAdapter.providerName()))
                .residency(residency)
                .tools(toGavioTools(options))
                .cancellationToken(cancellationToken)
                .build();
        providerAdapter.registerCallOptions(request.traceId(), options);
        return new Call(request);
    }

    private static List<Message> toGavioMessages(List<org.springframework.ai.chat.messages.Message> messages) {
        List<Message> result = new ArrayList<>();
        for (org.springframework.ai.chat.messages.Message message : messages) {
            if (message instanceof AbstractMessage abstractMessage) {
                requireSupportedParts(abstractMessage);
            }
            String content = message.getText() == null ? "" : message.getText();
            MessageType type = message.getMessageType();
            switch (type) {
                case SYSTEM -> result.add(Message.of("system", content));
                case USER -> result.add(Message.of("user", content));
                case ASSISTANT -> {
                    AssistantMessage assistant = (AssistantMessage) message;
                    List<ToolCall> calls = assistant.getToolCalls().stream()
                            .map(call -> new ToolCall(
                                    call.id() == null || call.id().isBlank() ? "call_0_" + call.name() : call.id(),
                                    call.name(),
                                    Json.parseObject(call.arguments())))
                            .toList();
                    result.add(calls.isEmpty()
                            ? Message.of("assistant", content)
                            : Message.assistantToolCalls(content, calls));
                }
                case TOOL -> {
                    if (!(message instanceof ToolResponseMessage toolResponse)) {
                        throw new IllegalArgumentException("Spring AI tool messages must be ToolResponseMessage instances");
                    }
                    if (toolResponse.getResponses().isEmpty()) {
                        result.add(Message.of("tool", content));
                    } else {
                        toolResponse.getResponses().forEach(response -> result.add(Message.toolResult(
                                response.id(), response.responseData(), response.name(), false)));
                    }
                }
            }
        }
        return result;
    }

    private static void requireSupportedParts(AbstractMessage message) {
        for (MessagePart part : message.getParts()) {
            if (!(part instanceof TextPart)
                    && !(part instanceof org.springframework.ai.chat.messages.part.ToolCallPart)
                    && !(part instanceof org.springframework.ai.chat.messages.part.ToolResultPart)) {
                throw new IllegalArgumentException(
                        "GavioChatModel supports text and tool message parts only. Unsupported part type "
                                + part.getClass().getSimpleName());
            }
        }
    }

    private static List<Map<String, Object>> toGavioTools(ChatOptions options) {
        if (!(options instanceof ToolCallingChatOptions toolOptions)
                || toolOptions.getToolCallbacks() == null) {
            return List.of();
        }
        List<Map<String, Object>> result = new ArrayList<>();
        for (ToolCallback callback : toolOptions.getToolCallbacks()) {
            Map<String, Object> tool = new LinkedHashMap<>();
            tool.put("name", callback.getToolDefinition().name());
            tool.put("description", callback.getToolDefinition().description());
            String schema = callback.getToolDefinition().inputSchema();
            tool.put("inputSchema", Json.parseObject(schema == null || schema.isBlank() ? "{}" : schema));
            result.add(tool);
        }
        return result;
    }

    private ChatResponse toSpringResponse(GavioResponse response) {
        List<AssistantMessage.ToolCall> toolCalls = response.toolCalls().stream()
                .map(call -> new AssistantMessage.ToolCall(
                        call.id(), "function", call.name(), Json.write(call.arguments())))
                .toList();
        AssistantMessage output = AssistantMessage.builder()
                .content(response.content())
                .toolCalls(toolCalls)
                .build();
        String finishReason = response.finishReason() == null ? null : response.finishReason().value();
        ChatGenerationMetadata.Builder generationMetadataBuilder = ChatGenerationMetadata.builder();
        if (finishReason != null) {
            generationMetadataBuilder.finishReason(finishReason);
        }
        ChatGenerationMetadata generationMetadata = generationMetadataBuilder.build();
        Map<String, Object> gavio = new LinkedHashMap<>();
        gavio.put("traceId", response.traceId());
        gavio.put("provider", response.provider());
        gavio.put("model", response.model());
        gavio.put("costUsd", response.costUsd());
        gavio.put("latencyMs", response.latencyMs());
        gavio.put("cacheHit", response.cacheHit());
        gavio.put("interceptorsFired", response.interceptorsFired());
        gavio.put("audited", response.audit() != null);
        ChatResponseMetadata metadata = ChatResponseMetadata.builder()
                .id(response.traceId())
                .model(response.model())
                .usage(new DefaultUsage(
                        response.usage().promptTokens(),
                        response.usage().completionTokens(),
                        response.usage().totalTokens()))
                .metadata(Map.of("gavio", Map.copyOf(gavio)))
                .build();
        return new ChatResponse(List.of(new Generation(output, generationMetadata)), metadata);
    }

    private record Call(GavioRequest request) {}
}
