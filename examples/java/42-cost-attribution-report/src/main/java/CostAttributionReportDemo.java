import io.gavio.inspector.CostAttributionReport;
import io.gavio.json.Json;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Offline persisted cost attribution and provider-fallback walkthrough. */
public final class CostAttributionReportDemo {
    public static void main(String[] args) throws IOException {
        Map<String, Object> fixture = readFixture();
        Map<String, Object> expected = map(fixture.get("expected"));
        Map<String, Object> report = CostAttributionReport.build(
                maps(fixture.get("events")), String.valueOf(fixture.get("groupBy")));
        for (String key : List.of("coverage", "requestCount", "requestsWithGroupValue",
                "requestsWithoutGroupValue", "attemptsWithGroupValue", "attemptsWithoutGroupValue",
                "providerAttempts", "retries", "knownModeledSubtotalByCurrency",
                "attributedKnownSubtotalByCurrency", "unassignedKnownSubtotalByCurrency")) {
            require(same(expected.get(key), report.get(key)), key + " differs from the shared vector");
        }
        List<Map<String, Object>> expectedGroups = maps(expected.get("groups"));
        List<Map<String, Object>> actualGroups = groups(report);
        for (int index = 0; index < expectedGroups.size(); index++) {
            for (String key : List.of("value", "requests", "providerAttempts", "retries",
                    "knownModeledSubtotalByCurrency")) {
                require(same(expectedGroups.get(index).get(key), actualGroups.get(index).get(key)),
                        "group " + key + " differs from the shared vector");
            }
        }
        require(expected.get("attempts").equals(report.get("attempts")),
                "attempt-level report differs from the shared vector");

        Map<String, Map<String, Object>> byProvider = new LinkedHashMap<>();
        for (Map<String, Object> group : actualGroups) byProvider.put(String.valueOf(group.get("value")), group);
        String primary = String.valueOf(map(byProvider.get("primary").get("knownModeledSubtotalByCurrency")).get("USD"));
        String backup = String.valueOf(map(byProvider.get("backup").get("knownModeledSubtotalByCurrency")).get("USD"));
        System.out.println("Synthetic persisted runtime events; no LLM provider was called.");
        System.out.println("Primary attempt: " + primary + " USD. Backup retry: " + backup + " USD.");
        System.out.println("Known modeled subtotal: " + report.get("knownModeledSubtotalUsd") + " USD; "
                + String.valueOf(report.get("coverage")).toUpperCase() + " coverage.");
        System.out.println("These modeled values cover this event window, not a provider invoice.");
    }

    private static Map<String, Object> readFixture() throws IOException {
        Path current = Path.of("").toAbsolutePath();
        while (current != null) {
            Path candidate = current.resolve("test-vectors/cost-governance/cost-attribution.json");
            if (Files.isRegularFile(candidate)) return Json.parseObject(Files.readString(candidate));
            current = current.getParent();
        }
        throw new IllegalStateException("shared cost attribution vector was not found");
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> map(Object value) {
        return (Map<String, Object>) value;
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> maps(Object value) {
        return ((List<Object>) value).stream().map(item -> (Map<String, Object>) item).toList();
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> groups(Map<String, Object> report) {
        return (List<Map<String, Object>>) report.get("groups");
    }

    private static void require(boolean valid, String message) {
        if (!valid) throw new IllegalStateException(message);
    }

    private static boolean same(Object expected, Object actual) {
        if (expected instanceof Number left && actual instanceof Number right) {
            return left.longValue() == right.longValue();
        }
        return java.util.Objects.equals(expected, actual);
    }
}
