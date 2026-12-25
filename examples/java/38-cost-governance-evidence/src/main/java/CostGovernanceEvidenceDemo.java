import io.gavio.PricingProvider;
import io.gavio.inspector.CostReconciliationReport;
import io.gavio.json.Json;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/** Offline exact-pricing and task-reconciliation walkthrough. */
public final class CostGovernanceEvidenceDemo {
    public static void main(String[] args) throws IOException {
        Map<String, Object> fixture = readFixture();
        String taskId = String.valueOf(fixture.get("taskId"));
        List<Map<String, Object>> partialEvents = maps(fixture.get("partialEvents"));
        List<Map<String, Object>> finalEvents = new ArrayList<>(partialEvents);
        finalEvents.addAll(maps(fixture.get("lateEvents")));
        Map<String, Object> partial = CostReconciliationReport.build(partialEvents, taskId);
        Map<String, Object> complete = CostReconciliationReport.build(finalEvents, taskId);
        assertFields(partial, map(fixture.get("expectedPartial")));
        assertFields(complete, map(fixture.get("expectedFinal")));

        PricingProvider.RateCard demoCard = new PricingProvider.RateCard(
                "DEV-01", "dev-model", "2", "8", 1_000_000, "USD", null,
                "0.5", "4", null, null, "synthetic-test-fixture", "synthetic", false,
                List.of("dev-cache-model"), List.of("chat"));
        PricingProvider pricing = new PricingProvider(null, List.of(demoCard));
        PricingProvider.Assessment assessed = pricing.assess(
                "dev-model", new PricingProvider.UsageBreakdown(1000, 100), "mock-a", "chat", null, "dev-model");
        require("0.002800000000".equals(assessed.amount()), "unexpected exact pricing assessment");

        @SuppressWarnings("unchecked")
        List<Map<String, Object>> attempts = (List<Map<String, Object>>) complete.get("attempts");
        List<Map<String, Object>> retryAttempts = attempts.stream()
                .filter(item -> "trace-r3".equals(item.get("traceId"))).toList();
        System.out.println("Exact modeled usage: " + assessed.amount() + " " + assessed.currency() + " (synthetic card)");
        System.out.println("Pricing evidence: requested " + assessed.requestedModel() + " -> resolved " + assessed.model()
                + ", " + assessed.resolutionSource() + ", " + assessed.rateCardDigest());
        System.out.println("Rate components: " + assessed.rateComponents().stream()
                .map(part -> part.component() + "=" + part.tokens() + " @ " + part.ratePerUnit() + "/" + part.unitTokens())
                .collect(java.util.stream.Collectors.joining(", ")));
        System.out.println("Policy evidence: " + complete.get("deniedBeforeDispatch")
                + " request blocked before dispatch, therefore no provider attempt is charged for it");
        System.out.println("Routing evidence: " + retryAttempts.get(0).get("provider") + " "
                + retryAttempts.get(0).get("providerStatus") + " -> " + retryAttempts.get(1).get("provider")
                + " " + retryAttempts.get(1).get("providerStatus"));
        System.out.println("Observability: " + partial.get("coverage") + " at "
                + partial.get("knownModeledSubtotalUsd") + " USD -> " + complete.get("coverage") + " at "
                + complete.get("knownModeledSubtotalUsd") + " USD after late usage");
        System.out.println("Evidence limits: independent bill " + complete.get("independentBillStatus")
                + ", task correctness " + complete.get("taskCorrectness"));
    }

    private static void assertFields(Map<String, Object> actual, Map<String, Object> expected) {
        expected.forEach((key, value) -> {
            Object observed = actual.get(key);
            if (value instanceof Number left && observed instanceof Number right) {
                require(left.longValue() == right.longValue(), key + " mismatch");
            } else {
                require(value.equals(observed), key + " mismatch");
            }
        });
    }

    private static Map<String, Object> readFixture() throws IOException {
        Path current = Path.of("").toAbsolutePath();
        while (current != null) {
            Path candidate = current.resolve("test-vectors/cost-governance/task-reconciliation.json");
            if (Files.isRegularFile(candidate)) return Json.parseObject(Files.readString(candidate));
            current = current.getParent();
        }
        throw new IllegalStateException("shared reconciliation vector was not found from the repository root");
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> map(Object value) {
        return (Map<String, Object>) value;
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> maps(Object value) {
        return ((List<Object>) value).stream().map(item -> (Map<String, Object>) item).toList();
    }

    private static void require(boolean valid, String message) {
        if (!valid) throw new IllegalStateException(message);
    }
}
