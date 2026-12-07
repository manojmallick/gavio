import io.gavio.json.Json;
import io.gavio.platform.PlatformRuntime;
import io.gavio.platform.PlatformWorkflow;
import io.gavio.platform.PlatformWorkflowResult;
import io.gavio.trust.ProductionTrust;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;

/** Offline Platform Workflow Release example. */
public final class PlatformWorkflowReleaseDemo {
    private static final String GENERATED_AT = "2026-07-12T12:00:00Z";

    public static void main(String[] args) throws Exception {
        Map<String, Object> trust = ProductionTrust.builder("trust-platform-workflow")
                .generatedAt(GENERATED_AT)
                .release("3.2.2", "v3.2.2", "local-example")
                .runtime("production", "project:prod-support", true, "metadata_only")
                .auditChain(1, true, "release-head", "release-head")
                .runtimeEvents(2, true, List.of("provider.call.end", "trace.end"))
                .addControl("release_gate", "release-gate", "pass", "local-example")
                .build();
        write("trust.json", trust);

        Map<String, Object> profile = PlatformRuntime.builder("platform-prod-support")
                .generatedAt(GENERATED_AT)
                .sdk("gavio", "3.2.2")
                .runtime(Map.of(
                        "environment", "production",
                        "eventExportMode", "metadata_only",
                        "controlPlaneEnabled", true,
                        "policySource", "project:prod-support"))
                .surfaces(List.of(
                        "runtime_events", "audit_hashes", "policy_packs", "cost_governance",
                        "tool_runtime", "trust_evidence"))
                .controls(List.of(Map.of("id", "support-policy", "type", "policy_pack", "status", "pass")))
                .evidence(Map.of(
                        "auditChain", Map.of("recordCount", 1, "verified", true),
                        "runtimeEvents", Map.of("eventCount", 2, "contentFree", true)))
                .build();
        write("profile.json", profile);

        PlatformWorkflowResult result = PlatformWorkflow.runFile(Path.of("workflow.json"));
        write("workflow-release.json", result.artifact());
        if (!result.passed()) {
            throw new IllegalStateException("workflow failed: " + result.reasons());
        }
        System.out.printf("passed=%s workflowHash=%s%n", result.passed(), result.artifact().get("workflowHash"));
    }

    private static void write(String name, Object value) throws Exception {
        Files.writeString(Path.of(name), Json.write(value) + "\n");
    }
}
