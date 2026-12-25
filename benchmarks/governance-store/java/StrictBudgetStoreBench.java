import io.gavio.interceptors.governance.FileStrictBudgetStore;
import io.gavio.interceptors.governance.InMemoryStrictBudgetStore;
import io.gavio.interceptors.governance.StrictBudgetStore;
import io.gavio.json.Json;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;

/** Local store-only benchmark. It makes no provider calls. */
public final class StrictBudgetStoreBench {
    private static final String SCOPE = "tenant:governance-store-bench";
    private static final List<StrictBudgetStore.Limit> LIMITS =
            List.of(new StrictBudgetStore.Limit(SCOPE, "100000.00"));

    private record TimedPair(double micros, boolean passed, String failure) {}

    private StrictBudgetStoreBench() {}

    public static void main(String[] args) throws IOException {
        Map<String, String> options = parseArgs(args);
        Path journal = Path.of(required(options, "journal")).toAbsolutePath().normalize();
        Path outputPath = Path.of(required(options, "out")).toAbsolutePath().normalize();
        Files.createDirectories(journal.getParent());
        Files.createDirectories(outputPath.getParent());
        int warmup = integer(options, "warmup", 100);
        int iterations = integer(options, "iterations", 1000);
        int seed = integer(options, "seed", 271828);
        int restart = integer(options, "restart", -1);
        if (warmup < 0 || iterations < 1 || restart < 0) {
            throw new IllegalArgumentException("warmup, iterations, and restart are out of range");
        }

        InMemoryStrictBudgetStore memory = new InMemoryStrictBudgetStore();
        FileStrictBudgetStore durable = new FileStrictBudgetStore(journal);
        Random random = new Random((long) seed + (long) restart * 104729L);
        List<Double> memorySamples = new ArrayList<>();
        List<Double> durableSamples = new ArrayList<>();
        int memorySuccesses = 0;
        int durableSuccesses = 0;
        List<String> failures = new ArrayList<>();

        for (int pairIndex = 0; pairIndex < warmup + iterations; pairIndex++) {
            boolean memoryFirst = random.nextBoolean();
            TimedPair first = memoryFirst
                    ? measurePair(memory, "in-memory", restart, pairIndex)
                    : measurePair(durable, "file-journal", restart, pairIndex);
            TimedPair second = memoryFirst
                    ? measurePair(durable, "file-journal", restart, pairIndex)
                    : measurePair(memory, "in-memory", restart, pairIndex);
            TimedPair memoryResult = memoryFirst ? first : second;
            TimedPair durableResult = memoryFirst ? second : first;
            if (!memoryResult.passed()) failures.add("in-memory pair " + pairIndex + ": " + memoryResult.failure());
            if (!durableResult.passed()) failures.add("file-journal pair " + pairIndex + ": " + durableResult.failure());
            if (memoryResult.passed()) {
                memorySuccesses++;
                if (pairIndex >= warmup) memorySamples.add(memoryResult.micros());
            }
            if (durableResult.passed()) {
                durableSuccesses++;
                if (pairIndex >= warmup) durableSamples.add(durableResult.micros());
            }
        }

        String expectedSettled = java.math.BigDecimal.valueOf(warmup + iterations)
                .multiply(new java.math.BigDecimal("0.005")).setScale(12).toPlainString();
        StrictBudgetStore.Totals memoryTotals = memory.totals(SCOPE);
        StrictBudgetStore.Totals durableTotals = durable.totals(SCOPE);
        checkTotals("in-memory", memoryTotals, expectedSettled, iterations, memorySamples, failures);
        checkTotals("file-journal", durableTotals, expectedSettled, iterations, durableSamples, failures);

        List<Map<String, Object>> variants = List.of(
                variant("in-memory", memorySamples, memorySuccesses, memoryTotals),
                variant("file-journal", durableSamples, durableSuccesses, durableTotals));
        Map<String, Object> workload = new LinkedHashMap<>();
        workload.put("scope", SCOPE);
        workload.put("capUsd", "100000.00");
        workload.put("requestUpperBoundUsd", "0.01");
        workload.put("actualUsd", "0.005");
        workload.put("operation", "reserve plus settle");
        workload.put("providerDispatches", 0);
        workload.put("orderRandomizedWithinPairedBlocks", true);
        workload.put("journalGuarantee", "same-host local POSIX filesystem");

        Map<String, Object> report = new LinkedHashMap<>();
        report.put("schemaVersion", 1);
        report.put("benchmark", "governance-store-round-trip");
        report.put("sdk", "java");
        report.put("restart", restart);
        report.put("seed", seed);
        report.put("warmup", warmup);
        report.put("iterations", iterations);
        report.put("workload", workload);
        report.put("variants", variants);
        report.put("pass", failures.isEmpty());
        report.put("failures", failures);
        Files.writeString(outputPath, Json.write(report) + "\n");
        if (!failures.isEmpty()) throw new IllegalStateException(String.join("\n", failures));
    }

    private static TimedPair measurePair(StrictBudgetStore store, String variant, int restart, int pairIndex) {
        String reservationId = variant + "-" + restart + "-" + pairIndex;
        long start = System.nanoTime();
        StrictBudgetStore.ReserveResult reserve = store.reserve(reservationId, LIMITS, "0.01");
        StrictBudgetStore.SettlementResult settlement = reserve.accepted()
                ? store.settle(reservationId, "0.005")
                : null;
        double micros = (System.nanoTime() - start) / 1_000.0;
        boolean passed = reserve.accepted() && settlement != null && "settled".equals(settlement.status());
        String failure = passed ? null : "reserve=" + reserve.reason()
                + ", settlement=" + (settlement == null ? null : settlement.status());
        return new TimedPair(micros, passed, failure);
    }

    private static void checkTotals(
            String variant,
            StrictBudgetStore.Totals totals,
            String expectedSettled,
            int iterations,
            List<Double> samples,
            List<String> failures) {
        if (!expectedSettled.equals(totals.settledUsd()) || !"0.000000000000".equals(totals.reservedUsd())) {
            failures.add(variant + " totals mismatch: settled=" + totals.settledUsd()
                    + ", reserved=" + totals.reservedUsd());
        }
        if (samples.size() != iterations) {
            failures.add(variant + " captured " + samples.size() + " samples, expected " + iterations);
        }
    }

    private static Map<String, Object> variant(
            String name, List<Double> samples, int successfulPairs, StrictBudgetStore.Totals totals) {
        double median = percentile(samples, 0.50);
        Map<String, Object> checks = new LinkedHashMap<>();
        checks.put("successfulReservationSettlementPairs", successfulPairs);
        checks.put("settledUsd", totals.settledUsd());
        checks.put("reservedUsd", totals.reservedUsd());
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("variant", name);
        result.put("samplesUs", samples);
        result.put("p50Us", median);
        result.put("p95Us", percentile(samples, 0.95));
        result.put("p99Us", percentile(samples, 0.99));
        result.put("medianThroughputPairsPerSecond", 1_000_000.0 / median);
        result.put("checks", checks);
        return result;
    }

    private static double percentile(List<Double> samples, double quantile) {
        if (samples.isEmpty()) throw new IllegalArgumentException("cannot summarize an empty sample set");
        List<Double> sorted = new ArrayList<>(samples);
        Collections.sort(sorted);
        int index = Math.max(0, Math.min(sorted.size() - 1, (int) Math.ceil(sorted.size() * quantile) - 1));
        return sorted.get(index);
    }

    private static Map<String, String> parseArgs(String[] args) {
        if (args.length % 2 != 0) throw new IllegalArgumentException("arguments must be flag/value pairs");
        Map<String, String> result = new LinkedHashMap<>();
        for (int index = 0; index < args.length; index += 2) {
            if (!args[index].startsWith("--")) throw new IllegalArgumentException("unexpected flag " + args[index]);
            result.put(args[index].substring(2), args[index + 1]);
        }
        return result;
    }

    private static String required(Map<String, String> options, String key) {
        String value = options.get(key);
        if (value == null || value.isBlank()) throw new IllegalArgumentException("missing --" + key);
        return value;
    }

    private static int integer(Map<String, String> options, String key, int fallback) {
        String value = options.get(key);
        return value == null ? fallback : Integer.parseInt(value);
    }
}
