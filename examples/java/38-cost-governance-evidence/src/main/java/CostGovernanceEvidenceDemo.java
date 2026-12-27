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
        List<Map<String, Object>> replayedEvents = new ArrayList<>(finalEvents);
        replayedEvents.addAll(maps(fixture.get("lateEvents")));
        Map<String, Object> partial = CostReconciliationReport.build(partialEvents, taskId);
        Map<String, Object> complete = CostReconciliationReport.build(finalEvents, taskId);
        Map<String, Object> replayed = CostReconciliationReport.build(replayedEvents, taskId);
        assertFields(partial, map(fixture.get("expectedPartial")));
        assertFields(complete, map(fixture.get("expectedFinal")));
        assertFields(replayed, map(fixture.get("expectedFinal")));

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
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> partialAttempts = (List<Map<String, Object>>) partial.get("attempts");
        Map<String, Object> unresolved = partialAttempts.stream()
                .filter(item -> "trace-r6:1".equals(item.get("attemptId"))).findFirst()
                .orElseThrow(() -> new IllegalStateException("A5 unresolved attempt was not reported"));
        require("unknown".equals(unresolved.get("status")) && unresolved.get("amount") == null,
                "A5 must remain visibly unresolved before correction");
        require(complete.get("knownModeledSubtotalUsd").equals(replayed.get("knownModeledSubtotalUsd")),
                "replaying the late A5 event changed the known subtotal");
        List<Map<String, Object>> retryAttempts = attempts.stream()
                .filter(item -> "trace-r3".equals(item.get("traceId"))).toList();
        System.out.println("DEV-01 rates are fictional USD per 1M tokens. Uncached input 2, cache reads 0.5, cache writes 4, output 8.");
        System.out.println("These values are invented for this deterministic example.");
        System.out.println("Before correction, " + partial.get("requestCount") + " requests, "
                + partial.get("providerAttempts") + " provider attempts, " + partial.get("retries") + " retry, "
                + partial.get("localCacheHits") + " local cache hit, and " + partial.get("deniedBeforeDispatch")
                + " refusal before dispatch.");
        System.out.println("Known modeled subtotal is " + partial.get("knownModeledSubtotalUsd") + " USD with "
                + String.valueOf(partial.get("coverage")).toUpperCase() + " coverage.");
        System.out.println("Unresolved attempt " + unresolved.get("attemptId") + " is A5. Reason "
                + unresolved.get("reason") + ".");
        System.out.println("R5 was refused because unlisted-model has no rate entry. It caused no provider dispatch or charge. Model price remains unresolved.");
        System.out.println("Retry attempt " + retryAttempts.get(0).get("attemptId") + " ended with "
                + retryAttempts.get(0).get("providerStatus") + " at " + retryAttempts.get(0).get("amount")
                + " USD. Attempt " + retryAttempts.get(1).get("attemptId") + " succeeded at "
                + retryAttempts.get(1).get("amount") + " USD.");
        System.out.println("Late A5 usage adds 0.000280000000 USD for 100 uncached input tokens and 10 output tokens.");
        System.out.println("Corrected modeled subtotal is " + complete.get("knownModeledSubtotalUsd") + " USD with "
                + String.valueOf(complete.get("coverage")).toUpperCase() + " coverage.");
        System.out.println("Replaying the same late event keeps the total at " + replayed.get("knownModeledSubtotalUsd")
                + " USD.");
        System.out.println("Evidence boundaries remain. Independent provider bill status is " + complete.get("independentBillStatus")
                + " and task correctness is " + complete.get("taskCorrectness") + ".");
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
