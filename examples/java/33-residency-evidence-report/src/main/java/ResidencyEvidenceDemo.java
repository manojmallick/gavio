import io.gavio.interceptors.audit.AuditRecord;
import io.gavio.interceptors.audit.ResidencyEvidenceReport;
import io.gavio.trust.ProductionTrust;
import io.gavio.trust.ProductionTrustVerification;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

public class ResidencyEvidenceDemo {
    public static void main(String[] args) {
        List<AuditRecord> records = new ArrayList<>();
        records.add(record("before-period", "2026-07-11T23:59:59Z", "", List.of(
                event("allow", List.of(region("eu-west-1", "eu"))))));
        records.add(record("at-period-start", "2026-07-12T00:00:00Z", records.get(0).contentHash(), List.of(
                event("allow", List.of(region("eu-west-1", "eu"))),
                event("would_block", List.of(region("us-east-1", "us"))))));
        records.add(record("during-period", "2026-07-12T12:00:00Z", records.get(1).contentHash(), List.of(
                event("deny", List.of(region("eu-west-1", "eu"), region("us-east-1", "us"))))));
        records.add(record("at-period-end", "2026-07-13T00:00:00Z", records.get(2).contentHash(), List.of(
                event("allow", List.of(region("eu-west-1", "eu"))))));

        Map<String, Object> report = ResidencyEvidenceReport.build(
                ProductionTrust.builder("residency-prod-2026-07-12")
                        .generatedAt("2026-07-13T01:00:00Z")
                        .release("4.0.0", "v4.0.0", "local-example")
                        .runtime("production", "project:prod", true, "metadata_only"),
                records,
                "2026-07-12T00:00:00Z",
                "2026-07-13T00:00:00Z");
        ProductionTrustVerification verification = ProductionTrust.verify(report);
        if (!verification.valid()) {
            throw new IllegalStateException("residency evidence did not verify: " + verification.errors());
        }

        @SuppressWarnings("unchecked")
        Map<String, Object> evidence = (Map<String, Object>) report.get("evidence");
        @SuppressWarnings("unchecked")
        Map<String, Object> period = (Map<String, Object>) evidence.get("residencyPeriod");
        System.out.println("valid: " + verification.valid());
        System.out.println("bundleHash: " + report.get("bundleHash"));
        System.out.println("source records: " + ((Map<?, ?>) evidence.get("auditChain")).get("recordCount"));
        System.out.println("period decisions: " + period.get("decisionCount"));
        System.out.println("outcomes: " + period.get("outcomeCounts"));
        System.out.println("regions: " + period.get("regions"));
    }

    private static AuditRecord record(
            String traceId,
            String timestamp,
            String previousHash,
            List<Map<String, Object>> residency) {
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
}
