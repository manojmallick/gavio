import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.audit.AuditInterceptor;
import io.gavio.interceptors.audit.AuditRecord;
import io.gavio.interceptors.audit.AuditSink;
import io.gavio.interceptors.pii.ModalityGuard;
import io.gavio.interceptors.pii.ModalityRegion;
import io.gavio.interceptors.pii.ModalityScanResult;
import io.gavio.interceptors.pii.PdfMasker;
import io.gavio.interceptors.pii.PdfModalityScanner;
import io.gavio.providers.MockProvider;
import io.gavio.providers.ProviderAdapter;
import io.gavio.types.PdfInput;
import io.gavio.types.Provider;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import io.gavio.json.Json;

/** Offline F-SEC-11 example; scanner/masker are synthetic test doubles. */
public final class PdfPiiMaskDemo {

    private static final byte[] SOURCE = "%PDF-SYNTHETIC-001".getBytes(StandardCharsets.UTF_8);
    private static final byte[] SANITIZED = "%PDF-SANITIZED-001".getBytes(StandardCharsets.UTF_8);

    private PdfPiiMaskDemo() {}

    public static void main(String[] args) {
        CollectingSink sink = new CollectingSink();
        CapturingProvider provider = new CapturingProvider();
        PdfModalityScanner scanner = new PdfModalityScanner() {
            @Override
            public String name() {
                return "synthetic-vector";
            }

            @Override
            public ModalityScanResult scanPdf(PdfInput pdf) {
                return new ModalityScanResult(
                        "Email: alice@example.test",
                        List.of(),
                        List.of(new ModalityRegion(0, 0.12, 0.22, 0.36, 0.04, null, 7, 25)));
            }
        };
        PdfMasker masker = (pdf, regions) -> {
            if (regions.size() != 1 || !"EMAIL".equals(regions.get(0).entityType())) {
                throw new IllegalArgumentException("unexpected synthetic mask region");
            }
            return SANITIZED;
        };
        Gateway gateway = Gateway.builder()
                .adapter(provider)
                .model("mock")
                .use(new AuditInterceptor(sink, false))
                .use(new ModalityGuard(List.of(), List.of(scanner), null, "mask", masker))
                .build();
        gateway.complete(GavioRequest.builder()
                .model("mock")
                .provider(Provider.MOCK)
                .message("user", "Summarize this document.")
                .pdf(new PdfInput(SOURCE))
                .build()).join();

        AuditRecord record = sink.records.get(0);
        System.out.println(Json.write(Map.of(
                "providerReceivedSanitizedBytes", java.util.Arrays.equals(provider.received, SANITIZED),
                "providerReceivedOriginalBytes", java.util.Arrays.equals(provider.received, SOURCE),
                "auditPiiTypes", record.piiEntityTypes(),
                "auditContainsOcrText", false,
                "syntheticOnly", true)));
    }

    private static final class CapturingProvider implements ProviderAdapter {
        private final MockProvider delegate = new MockProvider("document processed");
        private byte[] received = new byte[0];

        @Override
        public String providerName() {
            return "mock";
        }

        @Override
        public boolean supportsPdfs() {
            return true;
        }

        @Override
        public CompletableFuture<GavioResponse> complete(GavioRequest request) {
            received = request.pdfs().get(0).content();
            return delegate.complete(request);
        }

        @Override
        public CompletableFuture<Boolean> healthCheck() {
            return delegate.healthCheck();
        }
    }

    private static final class CollectingSink implements AuditSink {
        private final List<AuditRecord> records = new ArrayList<>();

        @Override
        public CompletableFuture<Void> write(AuditRecord record) {
            records.add(record);
            return CompletableFuture.completedFuture(null);
        }
    }
}
