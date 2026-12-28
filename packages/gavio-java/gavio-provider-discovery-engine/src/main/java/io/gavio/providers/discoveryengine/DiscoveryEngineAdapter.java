package io.gavio.providers.discoveryengine;

import io.gavio.GavioException.ConfigurationException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.PricingProvider;
import io.gavio.providers.AbstractProviderAdapter;
import io.gavio.toolcalling.ProviderCompletion;
import io.gavio.types.FinishReason;
import io.gavio.types.Message;
import io.gavio.types.TokenUsage;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.function.Supplier;

/** Google Cloud Discovery Engine and Vertex AI Search adapter. */
public final class DiscoveryEngineAdapter extends AbstractProviderAdapter {

    private static final String DEFAULT_BASE_URL = "https://discoveryengine.googleapis.com";

    private final String projectId;
    private final String engineId;
    private final String location;
    private final String collection;
    private final String servingConfig;
    private final String mode;
    private final String accessToken;
    private final Supplier<String> tokenProvider;
    private final String baseUrl;
    private final double timeoutSeconds;
    private final boolean includeCitations;
    private final boolean ignoreAdversarialQuery;
    private final int pageSize;

    public DiscoveryEngineAdapter() {
        this(new Builder());
    }

    private DiscoveryEngineAdapter(Builder options) {
        super(options.pricing);
        projectId = options.projectId;
        engineId = options.engineId;
        location = options.location;
        collection = options.collection;
        servingConfig = options.servingConfig;
        mode = options.mode;
        accessToken = options.accessToken;
        tokenProvider = options.tokenProvider;
        baseUrl = stripTrailingSlash(options.baseUrl);
        timeoutSeconds = options.timeoutSeconds;
        includeCitations = options.includeCitations;
        ignoreAdversarialQuery = options.ignoreAdversarialQuery;
        pageSize = options.pageSize;
    }

    @Override
    public String providerName() {
        return "discovery_engine";
    }

    public String url() {
        return url(mode);
    }

    public String url(String targetMode) {
        return baseUrl + "/v1/projects/" + projectId
                + "/locations/" + location
                + "/collections/" + collection
                + "/engines/" + engineId
                + "/servingConfigs/" + servingConfig + ":" + targetMode;
    }

    public Map<String, String> headers() {
        String token = resolveToken();
        Map<String, String> headers = new LinkedHashMap<>();
        headers.put("Authorization", "Bearer " + token);
        if (projectId != null && !projectId.isBlank()) {
            headers.put("X-Goog-User-Project", projectId);
        }
        return headers;
    }

    public static Map<String, Object> toProviderPayload(GavioRequest request) {
        return toProviderPayload(request, "answer", true, true, 5);
    }

    /** Build the answer or search request body without network access. */
    public static Map<String, Object> toProviderPayload(
            GavioRequest request,
            String mode,
            boolean includeCitations,
            boolean ignoreAdversarialQuery,
            int pageSize) {
        PromptParts parts = extractPromptParts(request.messages());
        Map<String, Object> payload = new LinkedHashMap<>();
        if ("search".equals(mode)) {
            payload.put("query", parts.query());
            payload.put("pageSize", pageSize);
            Map<String, Object> snippet = new LinkedHashMap<>();
            snippet.put("returnSnippet", true);
            Map<String, Object> summary = new LinkedHashMap<>();
            summary.put("summaryResultCount", pageSize);
            summary.put("includeCitations", includeCitations);
            summary.put("ignoreAdversarialQuery", ignoreAdversarialQuery);
            Map<String, Object> contentSearch = new LinkedHashMap<>();
            contentSearch.put("snippetSpec", snippet);
            contentSearch.put("summarySpec", summary);
            payload.put("contentSearchSpec", contentSearch);
            return payload;
        }
        if (!"answer".equals(mode)) {
            throw new IllegalArgumentException("mode must be answer or search");
        }

        Map<String, Object> query = new LinkedHashMap<>();
        query.put("text", parts.query());
        payload.put("query", query);
        Map<String, Object> answerSpec = new LinkedHashMap<>();
        answerSpec.put("includeCitations", includeCitations);
        answerSpec.put("ignoreAdversarialQuery", ignoreAdversarialQuery);
        if (parts.preamble() != null) {
            Map<String, Object> promptSpec = new LinkedHashMap<>();
            promptSpec.put("preamble", parts.preamble());
            answerSpec.put("promptSpec", promptSpec);
        }
        payload.put("answerGenerationSpec", answerSpec);
        return payload;
    }

    /** Extract citation counts and source references from either API response. */
    public static Map<String, Object> extractGroundingMetadata(Map<String, Object> payload) {
        Map<?, ?> answer = asMap(payload.get("answer"));
        if (!answer.isEmpty()) {
            List<?> rawReferences = asList(answer.get("references"));
            List<Map<String, Object>> references = new ArrayList<>();
            for (Object rawReference : rawReferences) {
                Map<?, ?> reference = asMap(rawReference);
                Map<?, ?> chunk = asMap(reference.get("chunkInfo"));
                Map<?, ?> documentMetadata = asMap(chunk.get("documentMetadata"));
                Map<?, ?> structured = asMap(reference.get("structuredDocumentInfo"));
                Map<?, ?> structuredData = asMap(structured.get("structData"));
                Map<String, Object> item = new LinkedHashMap<>();
                item.put("document", firstString(
                        documentMetadata.get("document"), structured.get("document")));
                item.put("title", firstString(
                        documentMetadata.get("title"),
                        structuredData.get("title"),
                        structured.get("title")));
                item.put("uri", firstString(
                        documentMetadata.get("uri"),
                        structuredData.get("uri"),
                        structured.get("uri")));
                references.add(item);
            }
            return grounding(
                    "answer",
                    stringOrNull(answer.get("state")),
                    asList(answer.get("citations")).size(),
                    references);
        }

        Map<?, ?> summary = asMap(payload.get("summary"));
        Map<?, ?> withMetadata = asMap(summary.get("summaryWithMetadata"));
        Map<?, ?> citationMetadata = asMap(withMetadata.get("citationMetadata"));
        List<Map<String, Object>> references = new ArrayList<>();
        for (Object rawResult : asList(payload.get("results"))) {
            Map<?, ?> result = asMap(rawResult);
            Map<?, ?> document = asMap(result.get("document"));
            Map<?, ?> structured = asMap(document.get("structData"));
            Map<?, ?> derived = asMap(document.get("derivedStructData"));
            Map<String, Object> item = new LinkedHashMap<>();
            item.put("document", firstString(document.get("name"), document.get("id")));
            item.put("title", firstString(structured.get("title"), derived.get("title")));
            item.put("uri", firstString(
                    structured.get("uri"), derived.get("uri"), derived.get("link")));
            references.add(item);
        }
        return grounding(
                "search",
                null,
                asList(citationMetadata.get("citations")).size(),
                references);
    }

    /** Parse response text and estimate token usage; response metadata carries grounding. */
    public static ProviderCompletion fromProviderResponse(
            Map<String, Object> payload, String promptText) {
        Map<?, ?> answer = asMap(payload.get("answer"));
        Map<?, ?> summary = asMap(payload.get("summary"));
        String content = firstString(answer.get("answerText"), summary.get("summaryText"));
        String prompt = promptText == null ? "" : promptText;
        return new ProviderCompletion(
                content,
                List.of(),
                FinishReason.STOP,
                new TokenUsage(
                        PricingProvider.estimateTokens(prompt),
                        PricingProvider.estimateTokens(content)),
                null,
                payload.get("__gavioProviderRequestId") instanceof String requestId ? requestId : null,
                payload.get("__gavioProviderStatusCode") instanceof Number status ? status.intValue() : null,
                "estimated-from-text");
    }

    @Override
    public CompletableFuture<GavioResponse> complete(GavioRequest request) {
        if (projectId == null || projectId.isBlank() || engineId == null || engineId.isBlank()) {
            throw new ConfigurationException(
                    "DiscoveryEngineAdapter requires projectId and engineId");
        }
        Map<String, Object> payload = toProviderPayload(
                request, mode, includeCitations, ignoreAdversarialQuery, pageSize);
        Map<String, String> requestHeaders = headers();
        long started = System.nanoTime();
        return HttpJson.postJson(url(mode), payload, requestHeaders, timeoutSeconds,
                        request.cancellationToken())
                .thenApply(data -> {
                    GavioResponse response = buildCompletionResponse(
                            request,
                            fromProviderResponse(data, request.promptText()),
                            started);
                    Map<String, Object> metadata = new LinkedHashMap<>(response.metadata());
                    metadata.put("grounding", extractGroundingMetadata(data));
                    return new GavioResponse(
                            response.traceId(),
                            response.content(),
                            response.model(),
                            response.provider(),
                            response.modelVersion(),
                            response.usage(),
                            response.costUsd(),
                            response.latencyMs(),
                            response.cacheHit(),
                            response.cacheType(),
                            response.interceptorsFired(),
                            response.audit(),
                            metadata,
                            response.embeddings(),
                            response.toolCalls(),
                            response.finishReason());
                });
    }

    @Override
    public CompletableFuture<Boolean> healthCheck() {
        boolean configured = projectId != null && !projectId.isBlank()
                && engineId != null && !engineId.isBlank()
                && ((accessToken != null && !accessToken.isBlank()) || tokenProvider != null);
        return CompletableFuture.completedFuture(configured);
    }

    private String resolveToken() {
        if (tokenProvider != null) {
            String provided = tokenProvider.get();
            if (provided != null && !provided.isBlank()) {
                return provided;
            }
        }
        if (accessToken != null && !accessToken.isBlank()) {
            return accessToken;
        }
        throw new ConfigurationException(
                "DiscoveryEngineAdapter requires accessToken, tokenProvider, or "
                        + "DISCOVERY_ENGINE_ACCESS_TOKEN");
    }

    private static PromptParts extractPromptParts(List<Message> messages) {
        List<String> systems = new ArrayList<>();
        List<String> fallback = new ArrayList<>();
        String lastUser = "";
        for (Message message : messages) {
            String content = message.content();
            if (!content.isEmpty()) {
                fallback.add(content);
            }
            if ("system".equals(message.role()) && !content.isEmpty()) {
                systems.add(content);
            } else if ("user".equals(message.role())) {
                lastUser = content;
            }
        }
        String query = !lastUser.isEmpty() ? lastUser : String.join("\n", fallback);
        String preamble = systems.isEmpty() ? null : String.join("\n", systems);
        return new PromptParts(query, preamble);
    }

    private static Map<String, Object> grounding(
            String mode, String state, int citationCount, List<Map<String, Object>> references) {
        Map<String, Object> grounding = new LinkedHashMap<>();
        grounding.put("mode", mode);
        grounding.put("state", state);
        grounding.put("citationCount", citationCount);
        grounding.put("referenceCount", references.size());
        grounding.put("references", references);
        return grounding;
    }

    private static Map<?, ?> asMap(Object value) {
        return value instanceof Map<?, ?> map ? map : Map.of();
    }

    private static List<?> asList(Object value) {
        return value instanceof List<?> list ? list : List.of();
    }

    private static String stringOrNull(Object value) {
        return value == null ? null : String.valueOf(value);
    }

    private static String firstString(Object... values) {
        for (Object value : values) {
            if (value != null) {
                return String.valueOf(value);
            }
        }
        return null;
    }

    private static String stripTrailingSlash(String value) {
        String result = firstNonBlank(value, DEFAULT_BASE_URL);
        while (result.endsWith("/")) {
            result = result.substring(0, result.length() - 1);
        }
        return result;
    }

    private static String firstNonBlank(String... values) {
        for (String value : values) {
            if (value != null && !value.isBlank()) {
                return value;
            }
        }
        return null;
    }

    private record PromptParts(String query, String preamble) {
    }

    public static Builder builder() {
        return new Builder();
    }

    /** Fluent configuration for Discovery Engine. */
    public static final class Builder {
        private String projectId = firstNonBlank(
                System.getenv("DISCOVERY_ENGINE_PROJECT_ID"),
                System.getenv("GOOGLE_CLOUD_PROJECT"));
        private String engineId = System.getenv("DISCOVERY_ENGINE_ENGINE_ID");
        private String location = "global";
        private String collection = "default_collection";
        private String servingConfig = "default_search";
        private String mode = "answer";
        private String accessToken = firstNonBlank(
                System.getenv("DISCOVERY_ENGINE_ACCESS_TOKEN"),
                System.getenv("GOOGLE_OAUTH_ACCESS_TOKEN"));
        private Supplier<String> tokenProvider;
        private String baseUrl = DEFAULT_BASE_URL;
        private double timeoutSeconds = 30.0;
        private boolean includeCitations = true;
        private boolean ignoreAdversarialQuery = true;
        private int pageSize = 5;
        private PricingProvider pricing;

        public Builder projectId(String projectId) {
            this.projectId = projectId;
            return this;
        }

        public Builder engineId(String engineId) {
            this.engineId = engineId;
            return this;
        }

        public Builder location(String location) {
            this.location = location;
            return this;
        }

        public Builder collection(String collection) {
            this.collection = collection;
            return this;
        }

        public Builder servingConfig(String servingConfig) {
            this.servingConfig = servingConfig;
            return this;
        }

        public Builder mode(String mode) {
            this.mode = mode;
            return this;
        }

        public Builder accessToken(String accessToken) {
            this.accessToken = accessToken;
            return this;
        }

        public Builder tokenProvider(Supplier<String> tokenProvider) {
            this.tokenProvider = tokenProvider;
            return this;
        }

        public Builder baseUrl(String baseUrl) {
            this.baseUrl = baseUrl;
            return this;
        }

        public Builder timeoutSeconds(double timeoutSeconds) {
            this.timeoutSeconds = timeoutSeconds;
            return this;
        }

        public Builder includeCitations(boolean includeCitations) {
            this.includeCitations = includeCitations;
            return this;
        }

        public Builder ignoreAdversarialQuery(boolean ignoreAdversarialQuery) {
            this.ignoreAdversarialQuery = ignoreAdversarialQuery;
            return this;
        }

        public Builder pageSize(int pageSize) {
            this.pageSize = pageSize;
            return this;
        }

        public Builder pricing(PricingProvider pricing) {
            this.pricing = pricing;
            return this;
        }

        public DiscoveryEngineAdapter build() {
            return new DiscoveryEngineAdapter(this);
        }
    }
}
