package io.gavio.providers.bedrock;

import io.gavio.CancellationToken;
import io.gavio.GavioException.ConfigurationException;
import io.gavio.GavioException.ProviderCancelledException;
import io.gavio.GavioException.ProviderException;
import io.gavio.GavioException.ProviderUnavailableException;
import io.gavio.GavioException.RateLimitException;
import io.gavio.GavioException.ServerException;
import io.gavio.GavioException.TimeoutException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.PricingProvider;
import io.gavio.json.Json;
import io.gavio.providers.AbstractProviderAdapter;
import io.gavio.providers.CancellationSupport;
import io.gavio.providers.ProviderRateLimitFeedback;
import io.gavio.toolcalling.ProviderCompletion;
import io.gavio.toolcalling.ToolCalling;
import io.gavio.types.EndpointRegion;
import io.gavio.types.FinishReason;
import io.gavio.types.Message;
import io.gavio.types.TokenUsage;
import io.gavio.types.ToolCall;
import io.gavio.types.ToolChoice;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.net.http.HttpTimeoutException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;

/** AWS Bedrock Converse adapter using bearer API keys, with no AWS SDK dependency. */
public final class BedrockAdapter extends AbstractProviderAdapter {

    private static final HttpClient CLIENT = HttpClient.newHttpClient();
    private final String bearerToken;
    private final String region;
    private final String baseUrl;
    private final double timeoutSeconds;

    private BedrockAdapter(String bearerToken, String region, String baseUrl,
            double timeoutSeconds, PricingProvider pricing) {
        super(pricing);
        this.bearerToken = firstNonBlank(bearerToken, System.getenv("AWS_BEARER_TOKEN_BEDROCK"));
        this.region = firstNonBlank(region, System.getenv("AWS_REGION"), System.getenv("AWS_DEFAULT_REGION"));
        this.baseUrl = baseUrl == null || baseUrl.isBlank() ? null : stripTrailingSlash(baseUrl.trim());
        this.timeoutSeconds = timeoutSeconds;
    }

    @Override
    public String providerName() {
        return "bedrock";
    }

    @Override
    public List<EndpointRegion> endpointRegions() {
        // Inference profiles can route across Regions, so resolve residency per request.
        return List.of();
    }

    @Override
    public Optional<List<EndpointRegion>> requestEndpointRegions(GavioRequest request) {
        return Optional.of(endpointRegionsForModel(request.model()));
    }

    public String url(String model) {
        String configuredRegion = requireRegion();
        String base = baseUrl == null
                ? "https://bedrock-runtime." + configuredRegion + ".amazonaws.com"
                : baseUrl;
        String encodedModel = URLEncoder.encode(model, StandardCharsets.UTF_8).replace("+", "%20");
        return base + "/model/" + encodedModel + "/converse";
    }

    public Map<String, String> headers() {
        if (bearerToken == null || bearerToken.isEmpty()) {
            throw new ConfigurationException(
                    "AWS_BEARER_TOKEN_BEDROCK not set (pass bearerToken or set the env var)");
        }
        requireRegion();
        return Map.of("Authorization", "Bearer " + bearerToken, "Accept", "application/json");
    }

    private String requireRegion() {
        if (region == null || region.isBlank()) {
            throw new ConfigurationException("AWS region not set (pass region or set AWS_REGION)");
        }
        return region.trim();
    }

    @Override
    public CompletableFuture<GavioResponse> complete(GavioRequest request) {
        if (!request.images().isEmpty()) {
            return CompletableFuture.failedFuture(
                    new ConfigurationException("Bedrock Converse adapter does not support image inputs"));
        }
        if (request.model() == null || request.model().isBlank() || "mock".equals(request.model())) {
            return CompletableFuture.failedFuture(
                    new ConfigurationException("Bedrock requires an explicit model or inference profile ID"));
        }
        if (request.model().contains(":prompt/")) {
            return CompletableFuture.failedFuture(new ConfigurationException(
                    "Bedrock Prompt Management ARNs are not supported by this adapter"));
        }
        String modelRegion = modelArnRegion(request.model());
        if (modelRegion != null && !request.model().contains(":inference-profile/")
                && !request.model().contains(":application-inference-profile/")
                && !modelRegion.equals(requireRegion())) {
            return CompletableFuture.failedFuture(new ConfigurationException(
                    "Bedrock model ARN Region does not match the configured AWS Region"));
        }
        final Map<String, String> requestHeaders;
        final Map<String, Object> payload;
        final String requestUrl;
        try {
            requestHeaders = headers();
            payload = toProviderPayload(request);
            requestUrl = url(request.model());
        } catch (RuntimeException error) {
            return CompletableFuture.failedFuture(error);
        }
        long started = System.nanoTime();
        return postJson(requestUrl, payload, requestHeaders, timeoutSeconds, request.cancellationToken())
                .thenApply(data -> buildCompletionResponse(request, fromProviderResponse(data), started));
    }

    @Override
    public CompletableFuture<Boolean> healthCheck() {
        return CompletableFuture.completedFuture(
                bearerToken != null && !bearerToken.isEmpty() && region != null && !region.isBlank());
    }

    /** Translate a Gavio request to Converse JSON. Pure and safe for local fixtures. */
    public static Map<String, Object> toProviderPayload(GavioRequest request) {
        if (!request.images().isEmpty()) {
            throw new ConfigurationException("Bedrock Converse adapter does not support image inputs");
        }
        if (request.model() != null && request.model().contains(":prompt/")) {
            throw new ConfigurationException("Bedrock Prompt Management ARNs are not supported by this adapter");
        }
        List<Object> system = new ArrayList<>();
        List<Object> messages = new ArrayList<>();
        for (Message message : request.messages()) {
            String role = message.role();
            String content = message.content();
            if ("system".equals(role)) {
                if (!content.isEmpty()) system.add(Map.of("text", content));
                continue;
            }
            if ("tool".equals(role)) {
                if (message.toolCallId() == null || message.toolCallId().isBlank()) {
                    throw new ConfigurationException("Bedrock tool result requires a toolCallId");
                }
                Map<String, Object> result = new LinkedHashMap<>();
                result.put("toolUseId", message.toolCallId());
                result.put("content", List.of(Map.of("text", content)));
                if (message.isError()) result.put("status", "error");
                messages.add(Map.of("role", "user", "content", List.of(Map.of("toolResult", result))));
                continue;
            }
            if (!"user".equals(role) && !"assistant".equals(role)) {
                throw new ConfigurationException("Bedrock Converse does not support message role '" + role + "'");
            }
            List<Object> blocks = new ArrayList<>();
            if (!content.isEmpty()) blocks.add(Map.of("text", content));
            if ("assistant".equals(role)) {
                for (ToolCall call : message.toolCalls()) {
                    blocks.add(Map.of("toolUse", Map.of(
                            "toolUseId", call.id(), "name", call.name(), "input", call.arguments())));
                }
            }
            if (blocks.isEmpty()) blocks.add(Map.of("text", ""));
            messages.add(Map.of("role", role, "content", blocks));
        }

        Map<String, Object> inference = new LinkedHashMap<>();
        inference.put("maxTokens", request.maxTokens());
        inference.put("temperature", request.temperature());
        Object topP = first(request.options(), "topP", "top_p");
        if (topP != null) inference.put("topP", ((Number) topP).doubleValue());
        Object stopSequences = first(request.options(), "stopSequences", "stop_sequences");
        if (stopSequences != null) inference.put("stopSequences", stopSequences);

        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("messages", messages);
        payload.put("inferenceConfig", inference);
        if (!system.isEmpty()) payload.put("system", system);

        List<ToolCalling.ToolSpec> specs = ToolCalling.toolSpecs(request.tools());
        ToolChoice choice = ToolCalling.activeToolChoice(request);
        if (!specs.isEmpty() && (choice == null || choice.mode() != ToolChoice.Mode.NONE)) {
            List<Object> tools = new ArrayList<>();
            for (ToolCalling.ToolSpec spec : specs) {
                Map<String, Object> toolSpec = new LinkedHashMap<>();
                toolSpec.put("name", spec.name());
                toolSpec.put("inputSchema", Map.of("json", spec.inputSchema() == null
                        ? ToolCalling.emptyObjectSchema() : spec.inputSchema()));
                if (spec.description() != null) toolSpec.put("description", spec.description());
                tools.add(Map.of("toolSpec", toolSpec));
            }
            Map<String, Object> toolConfig = new LinkedHashMap<>();
            toolConfig.put("tools", tools);
            if (choice != null) {
                switch (choice.mode()) {
                    case AUTO -> toolConfig.put("toolChoice", Map.of("auto", Map.of()));
                    case REQUIRED -> toolConfig.put("toolChoice", Map.of("any", Map.of()));
                    case TOOL -> toolConfig.put("toolChoice", Map.of("tool", Map.of("name", choice.name())));
                    case NONE -> { }
                }
            }
            payload.put("toolConfig", toolConfig);
        }
        return payload;
    }

    /** Normalize Converse output without requiring an AWS SDK dependency. */
    public static ProviderCompletion fromProviderResponse(Map<String, Object> data) {
        Map<String, Object> output = object(data.get("output"));
        Map<String, Object> message = object(output.get("message"));
        Object rawBlocks = message.get("content");
        if (!(rawBlocks instanceof List<?> blocks)) {
            throw new ProviderUnavailableException("Bedrock Converse response is missing output.message.content");
        }
        StringBuilder content = new StringBuilder();
        List<ToolCall> calls = new ArrayList<>();
        int index = 0;
        for (Object rawBlock : blocks) {
            Map<String, Object> block = object(rawBlock);
            Object text = block.get("text");
            if (text instanceof String value) content.append(value);
            Map<String, Object> toolUse = object(block.get("toolUse"));
            if (!toolUse.isEmpty()) {
                Object rawName = toolUse.get("name");
                if (!(rawName instanceof String name) || name.isBlank()) {
                    throw new ProviderUnavailableException("Bedrock returned a tool call without a name");
                }
                Object rawId = toolUse.get("toolUseId");
                String id = rawId == null ? "call_" + index + "_" + name : String.valueOf(rawId);
                calls.add(new ToolCall(id, name, ToolCalling.parseArguments(toolUse.get("input"), name)));
            }
            index++;
        }

        Map<String, Object> rawUsage = object(data.get("usage"));
        Object input = rawUsage.get("inputTokens");
        Object outputTokens = rawUsage.get("outputTokens");
        boolean hasUsage = input instanceof Number && outputTokens instanceof Number;
        TokenUsage usage = hasUsage
                ? new TokenUsage(((Number) input).intValue(), ((Number) outputTokens).intValue())
                : new TokenUsage();
        String nativeReason = data.get("stopReason") instanceof String reason ? reason : null;
        FinishReason reason = switch (nativeReason == null ? "" : nativeReason) {
            case "end_turn" -> FinishReason.STOP;
            case "stop_sequence" -> FinishReason.STOP;
            case "tool_use" -> FinishReason.TOOL_CALLS;
            case "max_tokens" -> FinishReason.LENGTH;
            case "guardrail_intervened" -> FinishReason.CONTENT_FILTER;
            case "content_filtered" -> FinishReason.CONTENT_FILTER;
            case "" -> null;
            default -> FinishReason.OTHER;
        };
        if (!calls.isEmpty() && (reason == null || reason == FinishReason.STOP)) reason = FinishReason.TOOL_CALLS;
        String requestId = data.get("__gavioProviderRequestId") instanceof String id ? id : null;
        Integer status = data.get("__gavioProviderStatusCode") instanceof Number code ? code.intValue() : null;
        return new ProviderCompletion(content.toString(), calls, reason, usage, null,
                requestId, status, hasUsage ? "provider-reported" : "unknown");
    }

    private List<EndpointRegion> endpointRegionsForModel(String model) {
        // A custom proxy/endpoint override does not prove where a request is processed.
        if (baseUrl != null) return List.of();
        String profile = profileId(model);
        if (profile != null) {
            String prefix = profile.contains(".") ? profile.substring(0, profile.indexOf('.')).toLowerCase() : "";
            if (List.of("us", "eu", "apac", "ca", "sa", "me", "af").contains(prefix)) {
                return List.of(new EndpointRegion("bedrock-profile:" + prefix, prefix));
            }
            return List.of(); // global and unclassified profiles fail closed for scoped calls.
        }
        String modelRegion = modelArnRegion(model);
        if (modelRegion != null && region != null && !modelRegion.equals(region.trim())) return List.of();
        if (modelRegion == null) modelRegion = region == null ? null : region.trim();
        if (modelRegion == null || modelRegion.isBlank()) return List.of();
        return List.of(new EndpointRegion(modelRegion, regionJurisdiction(modelRegion)));
    }

    private static String profileId(String model) {
        for (String marker : List.of(":inference-profile/", ":application-inference-profile/")) {
            int index = model.indexOf(marker);
            if (index >= 0) return model.substring(index + marker.length());
        }
        return model.matches("^(us|eu|apac|ca|sa|me|af|global)\\..+") ? model : null;
    }

    private static String modelArnRegion(String model) {
        if (!model.startsWith("arn:")) return null;
        String[] parts = model.split(":", 6);
        return parts.length == 6 && !parts[3].isBlank() ? parts[3] : null;
    }

    private static String regionJurisdiction(String region) {
        String prefix = region.split("-", 2)[0].toLowerCase();
        return Map.of("eu", "eu", "us", "us", "ap", "apac", "ca", "ca", "sa", "sa", "me", "me", "af", "af")
                .getOrDefault(prefix, "unknown");
    }

    private CompletableFuture<Map<String, Object>> postJson(String url, Map<String, Object> payload,
            Map<String, String> headers, double timeout, CancellationToken cancellationToken) {
        if (cancellationToken != null && cancellationToken.isCancelled()) {
            return CompletableFuture.failedFuture(new ProviderCancelledException(false));
        }
        HttpRequest.Builder builder = HttpRequest.newBuilder()
                .uri(URI.create(url))
                .timeout(Duration.ofMillis((long) (timeout * 1000)))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(Json.write(payload)));
        headers.forEach(builder::header);
        CompletableFuture<Map<String, Object>> request = CLIENT.sendAsync(builder.build(), HttpResponse.BodyHandlers.ofString())
                .handle((response, error) -> {
                    if (error != null) {
                        Throwable cause = error instanceof CompletionException && error.getCause() != null
                                ? error.getCause() : error;
                        if (cause instanceof HttpTimeoutException) {
                            throw new TimeoutException("provider request timed out", cause);
                        }
                        throw new ProviderUnavailableException("network error: " + cause.getClass().getSimpleName());
                    }
                    int code = response.statusCode();
                    String requestId = response.headers().firstValue("x-amzn-requestid")
                            .orElseGet(() -> response.headers().firstValue("x-amzn-request-id").orElse(null));
                    if (code == 429) throw new RateLimitException("429 from Bedrock", code, requestId,
                            ProviderRateLimitFeedback.retryAfterMillis(response.headers()));
                    if (code >= 500) throw new ServerException(code + " from Bedrock", code, requestId);
                    if (code >= 400) throw new ProviderUnavailableException(code + " from Bedrock", code, requestId);
                    Map<String, Object> parsed = new LinkedHashMap<>(Json.parseObject(response.body()));
                    if (requestId != null) parsed.put("__gavioProviderRequestId", requestId);
                    parsed.put("__gavioProviderStatusCode", code);
                    return parsed;
                });
        return CancellationSupport.bestEffortCancel(request, cancellationToken);
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> object(Object value) {
        return value instanceof Map<?, ?> map ? (Map<String, Object>) map : Map.of();
    }

    private static Object first(Map<String, Object> map, String preferred, String legacy) {
        return map.containsKey(preferred) ? map.get(preferred) : map.get(legacy);
    }

    private static String firstNonBlank(String... values) {
        for (String value : values) if (value != null && !value.isBlank()) return value;
        return null;
    }

    private static String stripTrailingSlash(String value) {
        int end = value.length();
        while (end > 0 && value.charAt(end - 1) == '/') end--;
        return value.substring(0, end);
    }

    public static Builder builder() {
        return new Builder();
    }

    /** Fluent construction without mandatory AWS SDK dependencies. */
    public static final class Builder {
        private String bearerToken;
        private String region;
        private String baseUrl;
        private double timeoutSeconds = 30.0;
        private PricingProvider pricing;

        public Builder bearerToken(String value) { bearerToken = value; return this; }
        public Builder region(String value) { region = value; return this; }
        public Builder baseUrl(String value) { baseUrl = value; return this; }
        public Builder timeoutSeconds(double value) { timeoutSeconds = value; return this; }
        public Builder pricing(PricingProvider value) { pricing = value; return this; }

        public BedrockAdapter build() {
            return new BedrockAdapter(bearerToken, region, baseUrl, timeoutSeconds, pricing);
        }
    }
}
