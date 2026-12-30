package io.gavio.interceptors.governance;

import io.gavio.interceptors.governance.StrictBudgetStore.Limit;
import io.gavio.interceptors.governance.StrictBudgetStore.ReservationRecord;
import io.gavio.json.Json;
import java.io.BufferedWriter;
import java.math.BigDecimal;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

/** One Java SDK file-journal scaling condition. */
public final class JavaG5dScalingWorker {
    private static final String SCOPE = "tenant:g5d-journal-scaling";
    private static final String CAP_USD = "1000000000.000000000000";
    private static final String UPPER_USD = "0.010000000000";
    private static final String ACTUAL_USD = "0.005000000000";

    private JavaG5dScalingWorker() {}

    public static void main(String[] argv) {
        try {
            System.out.println(Json.write(run(parseArgs(argv))));
        } catch (Throwable error) {
            System.err.println("Java G5d scaling worker failed: " + message(error));
            System.exit(1);
        }
    }

    private static Map<String, String> parseArgs(String[] argv) {
        Map<String, String> result = new LinkedHashMap<>();
        for (int index = 0; index < argv.length; index += 2) {
            String option = argv[index];
            if (!option.startsWith("--") || index + 1 >= argv.length) {
                throw new IllegalArgumentException("invalid worker arguments near " + option);
            }
            result.put(option.substring(2), argv[index + 1]);
        }
        return result;
    }

    private static Map<String, Object> run(Map<String, String> args) throws Exception {
        int entries = integer(args, "entries");
        int workers = integer(args, "workers");
        int iterations = integer(args, "iterations");
        if (entries < 0 || workers < 1 || iterations < 1) {
            throw new IllegalArgumentException("entries must be >= 0 and workers/iterations must be positive");
        }
        Path runDir = Path.of(required(args, "run-dir")).toAbsolutePath();
        Files.createDirectories(runDir);
        Path journal = runDir.resolve("strict-budget.journal");
        seedJournal(journal, entries);
        long initialStorageBytes = Files.size(journal);

        ThreadLocal<List<Double>> lockWaitUs = ThreadLocal.withInitial(ArrayList::new);
        FileStrictBudgetStore store = new FileStrictBudgetStore(
                journal, 3_600_000, wait -> lockWaitUs.get().add(wait));
        long recoveryStarted = System.nanoTime();
        StrictBudgetStore.Totals recoveredTotals = store.totals(SCOPE);
        double recoveryUs = elapsedUs(recoveryStarted);
        if (!sameUsd(recoveredTotals.settledUsd(), formatUsd(usdUnits(ACTUAL_USD).multiply(BigInteger.valueOf(entries))))
                || !sameUsd(recoveredTotals.reservedUsd(), "0.000000000000")) {
            throw new IllegalStateException("recovered journal totals differ from the seeded fixture");
        }
        lockWaitUs.get().clear();

        CyclicBarrier barrier = new CyclicBarrier(workers);
        var executor = Executors.newFixedThreadPool(workers);
        long runStarted = System.nanoTime();
        List<FutureResult> workerResults = new ArrayList<>();
        try {
            List<Callable<ThreadSamples>> tasks = new ArrayList<>();
            for (int workerIndex = 0; workerIndex < workers; workerIndex++) {
                int currentWorker = workerIndex;
                tasks.add(() -> runWorker(store, barrier, lockWaitUs.get(), entries, workers, currentWorker, iterations));
            }
            for (var future : executor.invokeAll(tasks, 1, TimeUnit.HOURS)) {
                if (future.isCancelled()) throw new IllegalStateException("scaling worker exceeded one hour");
                workerResults.add(new FutureResult(future.get()));
            }
        } finally {
            executor.shutdownNow();
            executor.awaitTermination(30, TimeUnit.SECONDS);
        }
        double elapsedSeconds = (System.nanoTime() - runStarted) / 1_000_000_000.0;
        int sampleCount = workers * iterations;
        List<Double> lockSamples = new ArrayList<>(sampleCount * 2);
        List<Double> reserveSamples = new ArrayList<>(sampleCount);
        List<Double> settleSamples = new ArrayList<>(sampleCount);
        List<Double> tailSamples = new ArrayList<>(sampleCount);
        for (FutureResult result : workerResults) {
            lockSamples.addAll(result.samples().lockWaitUs());
            reserveSamples.addAll(result.samples().reserveUs());
            settleSamples.addAll(result.samples().settleUs());
            tailSamples.addAll(result.samples().tailLatencyUs());
        }

        StrictBudgetStore.Totals finalTotals = store.totals(SCOPE);
        String expectedAfter = formatUsd(
                usdUnits(ACTUAL_USD).multiply(BigInteger.valueOf((long) entries + sampleCount)));
        if (!sameUsd(finalTotals.settledUsd(), expectedAfter)
                || !sameUsd(finalTotals.reservedUsd(), "0.000000000000")) {
            throw new IllegalStateException("completed journal totals differ from the measured pairs");
        }
        long storageBytes = Files.size(journal);
        long storageGrowthBytes = storageBytes - initialStorageBytes;
        double throughput = elapsedSeconds > 0 ? sampleCount / elapsedSeconds : 0;
        Map<String, Object> samples = new LinkedHashMap<>();
        samples.put("lockWaitUs", lockSamples);
        samples.put("reserveUs", reserveSamples);
        samples.put("settleUs", settleSamples);
        samples.put("tailLatencyUs", tailSamples);
        samples.put("recoveryUs", recoveryUs);
        samples.put("storageBytes", storageBytes);
        samples.put("storageGrowthBytes", storageGrowthBytes);
        samples.put("throughputPerSecond", throughput);

        Map<String, Object> checks = new LinkedHashMap<>();
        checks.put("pass", true);
        checks.put("seedEntriesRecovered", entries);
        checks.put("completedPairs", sampleCount);
        checks.put("settledUsd", finalTotals.settledUsd());
        checks.put("reservedUsd", finalTotals.reservedUsd());
        checks.put("journalSha256", sha256(journal));

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("sdk", "java");
        result.put("journalEntries", entries);
        result.put("workers", workers);
        result.put("iterationsPerWorker", iterations);
        result.put("sampleCount", sampleCount);
        result.put("wallSeconds", elapsedSeconds);
        result.put("recoveryUs", recoveryUs);
        result.put("storageBytes", storageBytes);
        result.put("storageGrowthBytes", storageGrowthBytes);
        result.put("throughputPerSecond", throughput);
        result.put("samples", samples);
        result.put("checks", checks);
        return result;
    }

    private static ThreadSamples runWorker(
            FileStrictBudgetStore store,
            CyclicBarrier barrier,
            List<Double> lockWaitUs,
            int entries,
            int workers,
            int workerIndex,
            int iterations) throws Exception {
        List<Double> reserveSamples = new ArrayList<>(iterations);
        List<Double> settleSamples = new ArrayList<>(iterations);
        List<Double> tailSamples = new ArrayList<>(iterations);
        barrier.await(60, TimeUnit.SECONDS);
        for (int iteration = 0; iteration < iterations; iteration++) {
            String reservationId = "g5d-run-" + entries + "-" + workers + "-" + workerIndex + "-" + iteration;
            long pairStarted = System.nanoTime();
            int lockStart = lockWaitUs.size();
            long operationStarted = System.nanoTime();
            StrictBudgetStore.ReserveResult reserved = store.reserve(
                    reservationId, List.of(new Limit(SCOPE, CAP_USD)), UPPER_USD);
            double reserveElapsedUs = elapsedUs(operationStarted);
            if (!reserved.accepted() || lockWaitUs.size() != lockStart + 1) {
                throw new IllegalStateException("reservation failed or lock timing was absent for " + reservationId);
            }
            reserveSamples.add(Math.max(0, reserveElapsedUs - lockWaitUs.get(lockStart)));

            lockStart = lockWaitUs.size();
            operationStarted = System.nanoTime();
            StrictBudgetStore.SettlementResult settled = store.settle(reservationId, ACTUAL_USD);
            double settleElapsedUs = elapsedUs(operationStarted);
            if (!"settled".equals(settled.status()) || lockWaitUs.size() != lockStart + 1) {
                throw new IllegalStateException("settlement failed or lock timing was absent for " + reservationId);
            }
            settleSamples.add(Math.max(0, settleElapsedUs - lockWaitUs.get(lockStart)));
            tailSamples.add(elapsedUs(pairStarted));
        }
        List<Double> workerLockWaits = new ArrayList<>(lockWaitUs);
        lockWaitUs.clear();
        return new ThreadSamples(workerLockWaits, reserveSamples, settleSamples, tailSamples);
    }

    private static void seedJournal(Path journal, int entries) throws Exception {
        List<Limit> scopes = List.of(new Limit(SCOPE, CAP_USD));
        try (BufferedWriter writer = Files.newBufferedWriter(
                journal,
                StandardCharsets.UTF_8,
                StandardOpenOption.CREATE,
                StandardOpenOption.TRUNCATE_EXISTING,
                StandardOpenOption.WRITE)) {
            for (int index = 0; index < entries; index++) {
                String reservationId = String.format(java.util.Locale.ROOT, "g5d-seed-%06d", index);
                ReservationRecord reserved = new ReservationRecord(
                        reservationId, "reserved", UPPER_USD, null, scopes, null);
                ReservationRecord settled = new ReservationRecord(
                        reservationId, "settled", UPPER_USD, ACTUAL_USD, scopes, null);
                writer.write(FileStrictBudgetStore.encodeRecord(reserved));
                writer.newLine();
                writer.write(FileStrictBudgetStore.encodeRecord(settled));
                writer.newLine();
            }
        }
    }

    private static BigInteger usdUnits(String value) {
        return new BigDecimal(value).movePointRight(12).toBigIntegerExact();
    }

    private static String formatUsd(BigInteger units) {
        return new BigDecimal(units, 12).setScale(12).toPlainString();
    }

    private static boolean sameUsd(String left, String right) {
        return new BigDecimal(left).compareTo(new BigDecimal(right)) == 0;
    }

    private static double elapsedUs(long started) {
        return (System.nanoTime() - started) / 1_000.0;
    }

    private static String sha256(Path path) throws Exception {
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        try (var stream = Files.newInputStream(path)) {
            byte[] buffer = new byte[64 * 1024];
            int count;
            while ((count = stream.read(buffer)) >= 0) digest.update(buffer, 0, count);
        }
        return "sha256:" + java.util.HexFormat.of().formatHex(digest.digest());
    }

    private static int integer(Map<String, String> args, String key) {
        return Integer.parseInt(required(args, key));
    }

    private static String required(Map<String, String> args, String key) {
        String value = args.get(key);
        if (value == null || value.isBlank()) throw new IllegalArgumentException("--" + key + " is required");
        return value;
    }

    private static String message(Throwable error) {
        Throwable value = error;
        while (value.getCause() != null) value = value.getCause();
        return value.getMessage() == null ? value.getClass().getSimpleName() : value.getMessage();
    }

    private record ThreadSamples(
            List<Double> lockWaitUs,
            List<Double> reserveUs,
            List<Double> settleUs,
            List<Double> tailLatencyUs) {}

    private record FutureResult(ThreadSamples samples) {}
}
