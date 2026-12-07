import io.gavio.platform.PlatformRuntime;
import io.gavio.platform.PlatformRuntimeVerification;
import java.util.List;
import java.util.Map;

/** Builds and verifies a metadata-only runtime readiness profile. */
public final class PlatformRuntimeDemo {
    public static void main(String[] args) {
        Map<String, Object> profile = PlatformRuntime.builder("platform-prod-support")
                .generatedAt("2026-07-12T12:00:00Z")
                .sdk("gavio", "3.2.2")
                .runtime(Map.of(
                        "environment", "production",
                        "provider", "openai",
                        "model", "gpt-4o",
                        "eventExportMode", "metadata_only",
                        "controlPlaneEnabled", true,
                        "policySource", "project:prod-support"))
                .surfaces(List.of(
                        "runtime_events", "audit_hashes", "policy_packs", "cost_governance",
                        "tool_runtime", "trust_evidence", "integration_catalog"))
                .exporters(List.of("jsonl", "otel"))
                .integrations(List.of("litellm", "openlit", "promptfoo"))
                .controls(List.of(
                        Map.of("id", "support-policy", "type", "policy_pack", "status", "pass",
                                "source", "policy-packs/support/manifest.json"),
                        Map.of("id", "monthly-budget", "type", "budget_policy", "status", "pass",
                                "source", "budgets/prod-support.json"),
                        Map.of("id", "tool-approval", "type", "tool_runtime", "status", "pass",
                                "source", "test-vectors/tool-runtime/permissions.json")))
                .evidence(Map.of(
                        "auditChain", Map.of("recordCount", 42, "verified", true),
                        "runtimeEvents", Map.of("eventCount", 168, "contentFree", true),
                        "trustBundle", Map.of("present", true, "verified", true)))
                .build();
        PlatformRuntimeVerification verification = PlatformRuntime.verify(profile);
        @SuppressWarnings("unchecked")
        Map<String, Object> readiness = (Map<String, Object>) profile.get("readiness");
        if (!verification.valid() || !Boolean.TRUE.equals(readiness.get("ready"))) {
            throw new IllegalStateException("profile verification failed: " + verification.errors());
        }
        System.out.printf("ready=%s score=%s hash=%s%n",
                readiness.get("ready"), readiness.get("score"), verification.computedHash());
    }
}
