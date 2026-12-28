package io.gavio.providers.selfhosted;

import io.gavio.PricingProvider;
import io.gavio.types.EndpointRegion;
import java.util.List;

/** OpenAI-compatible adapter for local or self-hosted Text Generation Inference. */
public final class TgiAdapter extends SelfHostedAdapter {

    private TgiAdapter(String apiKey, String baseUrl, double timeoutSeconds,
            List<EndpointRegion> endpointRegions, PricingProvider pricing) {
        super("tgi", "http://localhost:8080", apiKey, baseUrl, timeoutSeconds, endpointRegions, pricing);
    }

    public static Builder builder() { return new Builder(); }

    public static final class Builder {
        private String apiKey;
        private String baseUrl;
        private double timeoutSeconds = 30.0;
        private List<EndpointRegion> endpointRegions = List.of();
        private PricingProvider pricing;

        public Builder apiKey(String value) { apiKey = value; return this; }
        public Builder baseUrl(String value) { baseUrl = value; return this; }
        public Builder timeoutSeconds(double value) { timeoutSeconds = value; return this; }
        public Builder endpointRegions(List<EndpointRegion> value) { endpointRegions = value; return this; }
        public Builder pricing(PricingProvider value) { pricing = value; return this; }
        public TgiAdapter build() { return new TgiAdapter(apiKey, baseUrl, timeoutSeconds, endpointRegions, pricing); }
    }
}
