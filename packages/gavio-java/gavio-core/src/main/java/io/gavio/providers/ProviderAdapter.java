package io.gavio.providers;

import io.gavio.GavioException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.types.EndpointRegion;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.Flow;

/** Adapter to one LLM provider. */
public interface ProviderAdapter {

    String providerName();

    /** Whether this adapter maps sanitized request PDFs to its provider wire format. */
    default boolean supportsPdfs() {
        return false;
    }

    /** Fail before dispatch when this adapter has not declared PDF wire support. */
    default void requirePdfSupport(GavioRequest request) {
        if (!request.pdfs().isEmpty() && !supportsPdfs()) {
            throw new GavioException.ConfigurationException(
                    providerName() + " does not declare PDF support; override supportsPdfs() to true");
        }
    }

    CompletableFuture<GavioResponse> complete(GavioRequest request);

    /** Embed the request's message contents (F-SEC-10). Optional per adapter. */
    default CompletableFuture<GavioResponse> embed(GavioRequest request) {
        return CompletableFuture.failedFuture(
                new GavioException.ProviderException(providerName() + " does not support embeddings"));
    }

    default Flow.Publisher<String> stream(GavioRequest request) {
        throw new GavioException.ProviderException(providerName() + " does not support streaming");
    }

    /** Build a response from a fully buffered stream (F-REL-06). */
    default GavioResponse buildStreamResponse(GavioRequest request, String content, long startedNanos) {
        throw new UnsupportedOperationException(providerName() + " does not support streaming");
    }

    CompletableFuture<Boolean> healthCheck();

    /** Endpoint locations this adapter may use; empty means unknown for residency-scoped calls. */
    default List<EndpointRegion> endpointRegions() {
        return List.of();
    }

    /** Optional request-specific endpoint locations for model-dependent routing. */
    default Optional<List<EndpointRegion>> requestEndpointRegions(GavioRequest request) {
        return Optional.empty();
    }

    default Optional<String> reportedModelVersion() {
        return Optional.empty();
    }
}
