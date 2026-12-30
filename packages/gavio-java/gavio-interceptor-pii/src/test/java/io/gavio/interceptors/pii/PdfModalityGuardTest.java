package io.gavio.interceptors.pii;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;

import io.gavio.Gateway;
import io.gavio.GavioException.ConfigurationException;
import io.gavio.GavioRequest;
import io.gavio.providers.MockProvider;
import io.gavio.providers.ProviderAdapter;
import io.gavio.types.PdfInput;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletionException;
import java.util.stream.Stream;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestFactory;

class PdfModalityGuardTest {

    private static final class CapturingProvider implements ProviderAdapter {
        private final MockProvider delegate = new MockProvider("ok");
        private final List<byte[]> received = new ArrayList<>();

        @Override
        public String providerName() {
            return "mock";
        }

        @Override
        public boolean supportsPdfs() {
            return true;
        }

        @Override
        public java.util.concurrent.CompletableFuture<io.gavio.GavioResponse> complete(GavioRequest request) {
            request.pdfs().forEach(pdf -> received.add(pdf.content()));
            return delegate.complete(request);
        }

        @Override
        public java.util.concurrent.CompletableFuture<Boolean> healthCheck() {
            return delegate.healthCheck();
        }
    }

    private static Path vectorFile() {
        return vectorFile("pdf-region-masking.json");
    }

    private static Path vectorFile(String fileName) {
        Path dir = Path.of("").toAbsolutePath();
        while (dir != null) {
            Path candidate = dir.resolve("test-vectors/pii").resolve(fileName);
            if (Files.isRegularFile(candidate)) return candidate;
            dir = dir.getParent();
        }
        throw new IllegalStateException("could not locate PDF modality vectors from working directory");
    }

    private static byte[] fromHex(String value) {
        byte[] bytes = new byte[value.length() / 2];
        for (int i = 0; i < bytes.length; i++) {
            bytes[i] = (byte) Integer.parseInt(value.substring(i * 2, i * 2 + 2), 16);
        }
        return bytes;
    }

    @SuppressWarnings("unchecked")
    private static ModalityScanResult result(Map<String, Object> vector) {
        List<String> entityTypes = ((List<Object>) vector.get("entityTypes"))
                .stream().map(Object::toString).toList();
        List<ModalityRegion> regions = new ArrayList<>();
        for (Object value : (List<Object>) vector.get("regions")) {
            Map<String, Object> item = (Map<String, Object>) value;
            regions.add(new ModalityRegion(
                    ((Number) item.get("pageIndex")).intValue(),
                    ((Number) item.get("x")).doubleValue(),
                    ((Number) item.get("y")).doubleValue(),
                    ((Number) item.get("width")).doubleValue(),
                    ((Number) item.get("height")).doubleValue(),
                    item.get("entityType") == null ? null : item.get("entityType").toString(),
                    item.get("textStart") == null ? null : ((Number) item.get("textStart")).intValue(),
                    item.get("textEnd") == null ? null : ((Number) item.get("textEnd")).intValue()));
        }
        return new ModalityScanResult(vector.get("ocrText").toString(), entityTypes, regions);
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> cases() throws IOException {
        return cases("pdf-region-masking.json");
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> cases(String fileName) throws IOException {
        Map<String, Object> payload = io.gavio.json.Json.parseObject(Files.readString(vectorFile(fileName)));
        return (List<Map<String, Object>>) (List<?>) payload.get("cases");
    }

    @SuppressWarnings("unchecked")
    @TestFactory
    Stream<DynamicTest> sharedPdfVectorsReachAdapterMasked() throws IOException {
        List<DynamicTest> tests = new ArrayList<>();
        for (Map<String, Object> vector : cases()) {
            String id = vector.get("id").toString();
            tests.add(DynamicTest.dynamicTest("pdf:" + id, () -> {
                byte[] source = fromHex(vector.get("inputBytesHex").toString());
                Object maskedValue = vector.get("maskedBytesHex");
                String maskedHex = maskedValue == null ? null : maskedValue.toString();
                String ocrText = vector.get("ocrText").toString();
                List<String> entityTypes = ((List<Object>) vector.get("entityTypes"))
                        .stream().map(Object::toString).toList();
                List<ModalityRegion> scannerRegions = result(vector).regions();
                PdfModalityScanner scanner = new PdfModalityScanner() {
                    @Override
                    public String name() {
                        return "vector-pdf";
                    }

                    @Override
                    public ModalityScanResult scanPdf(PdfInput pdf) {
                        return new ModalityScanResult(ocrText, entityTypes, scannerRegions);
                    }
                };
                List<ModalityRegion> maskedRegions = new ArrayList<>();
                PdfMasker masker = (pdf, regions) -> {
                    maskedRegions.addAll(regions);
                    return maskedHex == null ? pdf.content() : fromHex(maskedHex);
                };
                CapturingProvider provider = new CapturingProvider();
                Gateway gateway = Gateway.builder().adapter(provider).model("mock")
                        .use(new ModalityGuard(List.of(), List.of(scanner), null, "mask", masker))
                        .build();
                gateway.complete(GavioRequest.builder().model("mock").pdf(new PdfInput(source))
                        .message("user", "summarize the document").build()).join();

                assertEquals(1, provider.received.size());
                assertArrayEquals(fromHex(maskedHex == null ? vector.get("inputBytesHex").toString() : maskedHex),
                        provider.received.get(0));
                assertEquals(((List<Object>) vector.get("expectedRegions")).size(), maskedRegions.size());
                List<Map<String, Object>> expected = (List<Map<String, Object>>) (List<?>) vector.get("expectedRegions");
                for (int i = 0; i < expected.size(); i++) {
                    ModalityRegion actual = maskedRegions.get(i);
                    Map<String, Object> region = expected.get(i);
                    assertEquals(((Number) region.get("pageIndex")).intValue(), actual.pageIndex());
                    assertEquals(((Number) region.get("x")).doubleValue(), actual.x());
                    assertEquals(((Number) region.get("y")).doubleValue(), actual.y());
                    assertEquals(((Number) region.get("width")).doubleValue(), actual.width());
                    assertEquals(((Number) region.get("height")).doubleValue(), actual.height());
                    assertEquals(region.get("entityType").toString(), actual.entityType());
                }
            }));
        }
        return tests.stream();
    }

    @TestFactory
    Stream<DynamicTest> incompleteDetectionCoverageStopsBeforeMasking() throws IOException {
        List<DynamicTest> tests = new ArrayList<>();
        for (Map<String, Object> vector : cases("pdf-incomplete-region-coverage.json")) {
            String id = vector.get("id").toString();
            tests.add(DynamicTest.dynamicTest("incomplete:" + id, () -> {
                PdfModalityScanner scanner = scannerWith(result(vector));
                int[] maskCalls = {0};
                PdfMasker masker = (pdf, regions) -> {
                    maskCalls[0]++;
                    return new byte[] {9};
                };
                CapturingProvider provider = new CapturingProvider();
                Gateway gateway = Gateway.builder().adapter(provider).model("mock")
                        .use(new ModalityGuard(List.of(), List.of(scanner), null, "mask", masker))
                        .build();
                byte[] source = fromHex(vector.get("inputBytesHex").toString());
                CompletionException failure = assertThrows(CompletionException.class,
                        () -> gateway.complete(GavioRequest.builder().model("mock")
                                .pdf(new PdfInput(source)).message("user", "q").build()).join());
                assertInstanceOf(ModalitySecurityException.class, failure.getCause());
                assertEquals(0, maskCalls[0]);
                assertEquals(0, provider.received.size());
            }));
        }
        return tests.stream();
    }

    @Test
    void failuresStopBeforeAdapterDispatch() throws IOException {
        byte[] source = fromHex(cases().get(0).get("inputBytesHex").toString());
        assertThrows(ModalitySecurityException.class,
                () -> new ModalityGuard(List.of(), List.of(), null, "mask", null));

        CapturingProvider provider = new CapturingProvider();
        Gateway noScanner = Gateway.builder().adapter(provider).model("mock")
                .use(new ModalityGuard(List.of())).build();
        CompletionException missingScanner = assertThrows(CompletionException.class,
                () -> noScanner.complete(GavioRequest.builder().model("mock").pdf(new PdfInput(source))
                        .message("user", "q").build()).join());
        assertInstanceOf(ModalitySecurityException.class, missingScanner.getCause());
        assertEquals(0, provider.received.size());

        PdfModalityScanner invalidScanner = scannerWith(new ModalityScanResult(
                "contact alice@example.test",
                List.of(),
                List.of(new ModalityRegion(0, 1.2, 0.1, 0.2, 0.04, null, 8, 26))));
        assertFailsClosed(source, invalidScanner, (pdf, regions) -> new byte[] {1, 2, 3});

        PdfModalityScanner noRegionScanner = scannerWith(new ModalityScanResult("contact alice@example.test", List.of()));
        assertFailsClosed(source, noRegionScanner, (pdf, regions) -> new byte[] {1, 2, 3});

        PdfModalityScanner validScanner = scannerWith(new ModalityScanResult(
                "contact alice@example.test",
                List.of(),
                List.of(new ModalityRegion(0, 0.1, 0.2, 0.3, 0.04, null, 8, 26))));
        assertFailsClosed(source, validScanner, (pdf, regions) -> pdf.content());

        ModalityScanner imageScanner = new ModalityScanner() {
            @Override
            public String name() {
                return "image-pii";
            }

            @Override
            public ModalityScanResult scan(byte[] image) {
                return new ModalityScanResult("", List.of("EMAIL"));
            }
        };
        CapturingProvider imageProvider = new CapturingProvider();
        Gateway imageMask = Gateway.builder().adapter(imageProvider).model("mock")
                .use(new ModalityGuard(List.of(imageScanner), List.of(), null, "mask", (pdf, regions) -> new byte[] {1}))
                .build();
        CompletionException imageFailure = assertThrows(CompletionException.class,
                () -> imageMask.complete(GavioRequest.builder().model("mock")
                        .image(new byte[] {1, 2, 3}).message("user", "q").build()).join());
        assertInstanceOf(ModalitySecurityException.class, imageFailure.getCause());
        assertEquals(0, imageProvider.received.size());
    }

    @Test
    void providerMustDeclarePdfSupport() throws IOException {
        MockProvider provider = new MockProvider("ok");
        Gateway gateway = Gateway.builder().adapter(provider).model("mock").build();
        CompletionException failure = assertThrows(CompletionException.class,
                () -> gateway.complete(GavioRequest.builder().model("mock")
                        .pdf(new PdfInput(fromHex(cases().get(0).get("inputBytesHex").toString())))
                        .message("user", "q").build()).join());
        assertInstanceOf(ConfigurationException.class, failure.getCause());
    }

    private static PdfModalityScanner scannerWith(ModalityScanResult result) {
        return new PdfModalityScanner() {
            @Override
            public String name() {
                return "test";
            }

            @Override
            public ModalityScanResult scanPdf(PdfInput pdf) {
                return result;
            }
        };
    }

    private static void assertFailsClosed(byte[] source, PdfModalityScanner scanner, PdfMasker masker) {
        CapturingProvider provider = new CapturingProvider();
        Gateway gateway = Gateway.builder().adapter(provider).model("mock")
                .use(new ModalityGuard(List.of(), List.of(scanner), null, "mask", masker)).build();
        CompletionException failure = assertThrows(CompletionException.class,
                () -> gateway.complete(GavioRequest.builder().model("mock").pdf(new PdfInput(source))
                        .message("user", "q").build()).join());
        assertInstanceOf(ModalitySecurityException.class, failure.getCause());
        assertEquals(0, provider.received.size());
    }
}
