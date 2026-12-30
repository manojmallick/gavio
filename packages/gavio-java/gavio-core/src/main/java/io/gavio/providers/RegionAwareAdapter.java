package io.gavio.providers;

import io.gavio.GavioException.ConfigurationException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.types.EndpointRegion;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.Flow;

/** Provider adapter wrapper declaring every endpoint region the adapter may use (F-RES-01). */
public final class RegionAwareAdapter implements ProviderAdapter {

    private final ProviderAdapter delegate;
    private final List<EndpointRegion> endpointRegions;

    private RegionAwareAdapter(ProviderAdapter delegate, List<EndpointRegion> endpointRegions) {
        if (delegate == null) {
            throw new ConfigurationException("region-aware adapter delegate must not be null");
        }
        if (endpointRegions == null || endpointRegions.isEmpty()) {
            throw new ConfigurationException("a region-aware adapter needs at least one endpoint region");
        }
        this.delegate = delegate;
        this.endpointRegions = List.copyOf(endpointRegions);
        if (this.endpointRegions.stream().map(EndpointRegion::id).distinct().count() != this.endpointRegions.size()) {
            throw new ConfigurationException("endpoint region ids must be unique");
        }
    }

    /** Wrap an adapter with explicit endpoint region and jurisdiction declarations. */
    public static RegionAwareAdapter withEndpointRegions(
            ProviderAdapter adapter, List<EndpointRegion> endpointRegions) {
        return new RegionAwareAdapter(adapter, endpointRegions);
    }

    @Override
    public String providerName() {
        return delegate.providerName();
    }

    @Override
    public boolean supportsPdfs() {
        return delegate.supportsPdfs();
    }

    @Override
    public CompletableFuture<GavioResponse> complete(GavioRequest request) {
        return delegate.complete(request);
    }

    @Override
    public CompletableFuture<GavioResponse> embed(GavioRequest request) {
        return delegate.embed(request);
    }

    @Override
    public Flow.Publisher<String> stream(GavioRequest request) {
        return delegate.stream(request);
    }

    @Override
    public GavioResponse buildStreamResponse(GavioRequest request, String content, long startedNanos) {
        return delegate.buildStreamResponse(request, content, startedNanos);
    }

    @Override
    public CompletableFuture<Boolean> healthCheck() {
        return delegate.healthCheck();
    }

    @Override
    public Optional<String> reportedModelVersion() {
        return delegate.reportedModelVersion();
    }

    @Override
    public List<EndpointRegion> endpointRegions() {
        return endpointRegions;
    }

    @Override
    public Optional<List<EndpointRegion>> requestEndpointRegions(GavioRequest request) {
        return delegate.requestEndpointRegions(request);
    }
}
