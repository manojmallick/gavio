package io.gavio.interceptors.audit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import io.gavio.json.Json;
import io.gavio.trust.ProductionTrust;
import io.gavio.trust.ProductionTrustVerification;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

class ResidencyEvidenceReportTest {

    @Test
    @SuppressWarnings("unchecked")
    void buildsDeterministicPeriodReportFromCompleteChain() {
        List<AuditRecord> records = records();
        Map<String, Object> bundle = ResidencyEvidenceReport.build(
                baseBuilder(), records, "2026-07-12T00:00:00Z", "2026-07-13T00:00:00Z");

        Map<String, Object> evidence = (Map<String, Object>) bundle.get("evidence");
        Map<String, Object> period = (Map<String, Object>) evidence.get("residencyPeriod");
        assertEquals("2026-07-12T00:00:00Z", period.get("periodStart"));
        assertEquals("2026-07-13T00:00:00Z", period.get("periodEnd"));
        assertEquals(2, period.get("callsWithResidency"));
        assertEquals(3, period.get("decisionCount"));
        assertEquals(Map.of("allow", 1, "deny", 1, "would_block", 1), period.get("outcomeCounts"));
        assertEquals(List.of(
                Map.of(
                        "id", "eu-west-1",
                        "jurisdiction", "eu",
                        "decisionCount", 2,
                        "outcomeCounts", Map.of("allow", 1, "deny", 1, "would_block", 0)),
                Map.of(
                        "id", "us-east-1",
                        "jurisdiction", "us",
                        "decisionCount", 2,
                        "outcomeCounts", Map.of("allow", 0, "deny", 1, "would_block", 1))),
                period.get("regions"));
        try {
            Map<String, Object> vector = Json.parseObject(Files.readString(
                    repoRoot().resolve("test-vectors/trust/residency-period-report.json")));
            @SuppressWarnings("unchecked")
            Map<String, Object> vectorEvidence = (Map<String, Object>) vector.get("evidence");
            @SuppressWarnings("unchecked")
            Map<String, Object> vectorPeriod = (Map<String, Object>) vectorEvidence.get("residencyPeriod");
            assertEquals(Json.write(vectorPeriod), Json.write(period));
        } catch (java.io.IOException error) {
            throw new AssertionError("could not read shared residency report vector", error);
        }
        Map<String, Object> auditChain = (Map<String, Object>) evidence.get("auditChain");
        assertEquals(4, auditChain.get("recordCount"));
        assertTrue(ProductionTrust.verify(bundle).valid());

        Map<String, Object> repeat = ResidencyEvidenceReport.build(
                baseBuilder(), records, "2026-07-12T00:00:00Z", "2026-07-13T00:00:00Z");
        assertEquals(bundle, repeat);
    }

    @Test
    void rejectsInvalidPeriodAndIncompleteSourceChain() {
        List<AuditRecord> records = records();
        assertThrows(IllegalArgumentException.class, () -> ResidencyEvidenceReport.build(
                baseBuilder(), records, "2026-07-13T00:00:00Z", "2026-07-12T00:00:00Z"));
        assertThrows(IllegalArgumentException.class, () -> ResidencyEvidenceReport.build(
                baseBuilder(), records, "2026-07-12T00:00:00+00:00", "2026-07-13T00:00:00Z"));

        List<AuditRecord> broken = new ArrayList<>(records);
        broken.set(2, broken.get(2).withPreviousHash("bad-chain"));
        assertThrows(IllegalArgumentException.class, () -> ResidencyEvidenceReport.build(
                baseBuilder(), broken, "2026-07-12T00:00:00Z", "2026-07-13T00:00:00Z"));
    }

    @Test
    @SuppressWarnings("unchecked")
    void verifierRejectsTamperedOrMalformedReport() {
        Map<String, Object> bundle = ResidencyEvidenceReport.build(
                baseBuilder(), records(), "2026-07-12T00:00:00Z", "2026-07-13T00:00:00Z");
        Map<String, Object> evidence = (Map<String, Object>) bundle.get("evidence");
        Map<String, Object> period = (Map<String, Object>) evidence.get("residencyPeriod");

        period.put("decisionCount", 99);
        ProductionTrustVerification tampered = ProductionTrust.verify(bundle);
        assertFalse(tampered.valid());
        assertTrue(tampered.errors().contains("bundleHash does not match bundle content"));
        period.put("decisionCount", 3);

        Map<String, Object> outcomeCounts = (Map<String, Object>) period.get("outcomeCounts");
        outcomeCounts.put("allow", 9);
        bundle.put("bundleHash", ProductionTrust.hashBundle(bundle));
        ProductionTrustVerification malformed = ProductionTrust.verify(bundle);
        assertFalse(malformed.valid());
        assertTrue(malformed.errors().contains("evidence.residencyPeriod.outcomeCounts must sum to decisionCount"));
    }

    private static ProductionTrust.Builder baseBuilder() {
        return ProductionTrust.builder("residency-2026-07-12")
                .generatedAt("2026-07-13T01:00:00Z")
                .release("3.3.0", "v3.3.0", "test")
                .runtime("production", "project:prod", true, "metadata_only");
    }

    private static List<AuditRecord> records() {
        List<Map<String, Object>> outsideEvents = List.of(
                event("allow", List.of(region("eu-west-1", "eu"))),
                event("would_block", List.of(region("us-east-1", "us"))));
        List<Map<String, Object>> startEvents = List.of(
                event("allow", List.of(region("eu-west-1", "eu"))),
                event("would_block", List.of(region("us-east-1", "us"))));
        List<Map<String, Object>> middleEvents = List.of(event("deny", List.of(
                region("eu-west-1", "eu"), region("us-east-1", "us"))));
        List<AuditRecord> records = new ArrayList<>();
        records.add(record("residency-0", "2026-07-11T23:59:59Z", "", outsideEvents));
        records.add(record("residency-1", "2026-07-12T00:00:00Z", records.get(0).contentHash(), startEvents));
        records.add(record("residency-2", "2026-07-12T12:00:00Z", records.get(1).contentHash(), middleEvents));
        records.add(record("residency-3", "2026-07-13T00:00:00Z", records.get(2).contentHash(), List.of()));
        return records;
    }

    private static AuditRecord record(
            String traceId, String timestamp, String previousHash, List<Map<String, Object>> residency) {
        return AuditRecord.builder()
                .traceId(traceId)
                .provider("mock")
                .model("mock")
                .timestampUtc(timestamp)
                .previousHash(previousHash)
                .dataResidency(residency)
                .build();
    }

    private static Map<String, Object> event(String outcome, List<Map<String, Object>> endpoints) {
        Map<String, Object> event = new LinkedHashMap<>();
        event.put("requestedResidency", "eu");
        event.put("endpointRegions", endpoints);
        event.put("outcome", outcome);
        return event;
    }

    private static Map<String, Object> region(String id, String jurisdiction) {
        return Map.of("id", id, "jurisdiction", jurisdiction);
    }

    private static Path repoRoot() {
        Path cwd = Path.of("").toAbsolutePath();
        for (Path path = cwd; path != null; path = path.getParent()) {
            if (Files.isDirectory(path.resolve("test-vectors"))) return path;
        }
        throw new AssertionError("repository root not found from " + cwd);
    }
}
