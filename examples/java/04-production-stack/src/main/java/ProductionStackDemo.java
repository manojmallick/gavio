import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.audit.AuditChain;
import io.gavio.interceptors.audit.AuditInterceptor;
import io.gavio.interceptors.audit.AuditRecord;
import io.gavio.interceptors.audit.AuditSink;
import io.gavio.interceptors.cache.HashingEmbedder;
import io.gavio.interceptors.cache.SemanticCache;
import io.gavio.interceptors.governance.RateLimiter;
import io.gavio.interceptors.guardrails.GuardrailsInterceptor;
import io.gavio.interceptors.guardrails.RegexDenylistValidator;
import io.gavio.interceptors.pii.PiiGuard;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;

/** Hash-chain audit, PII, rate limit, guardrails, and semantic cache together. */
public final class ProductionStackDemo {
    public static void main(String[] args) {
        List<AuditRecord> records = new ArrayList<>();
        AuditSink sink = record -> {
            records.add(record);
            return CompletableFuture.completedFuture(null);
        };
        Gateway gateway = Gateway.builder()
                .devMode(true)
                .use(AuditInterceptor.builder().sink(sink).hashChain(true).build())
                .use(PiiGuard.builder().build())
                .use(RateLimiter.builder().maxRequestsPerMinute(60).build())
                .use(GuardrailsInterceptor.builder()
                        .validator(RegexDenylistValidator.of("(?i)forbidden"))
                        .onFailure(GuardrailsInterceptor.OnFailure.WARN)
                        .build())
                .use(SemanticCache.builder().embedder(new HashingEmbedder()).build())
                .build();

        GavioRequest request = GavioRequest.builder()
                .message("user", "Summarise the account for jan@example.com")
                .agentId("demo")
                .build();
        GavioResponse first = gateway.complete(request).join();
        GavioResponse second = gateway.complete(request).join();
        boolean chainValid = AuditChain.verifyChain(records);
        if (!second.cacheHit() || !chainValid) {
            throw new IllegalStateException("cache or audit-chain check failed");
        }
        AuditRecord audit = (AuditRecord) first.audit();
        System.out.println("first : cache_hit=" + first.cacheHit());
        System.out.println("second: cache_hit=" + second.cacheHit() + " (" + second.cacheType().value() + ")");
        System.out.println("pii   : " + audit.piiEntityTypes() + "; guardrail=" + audit.guardrailOutcome());
        System.out.println("audit records=" + records.size() + " chain_valid=" + chainValid);
    }
}
