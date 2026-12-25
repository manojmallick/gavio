import io.gavio.interceptors.governance.FileStrictBudgetStore;
import io.gavio.interceptors.governance.StrictBudgetStore;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

/** Offline same-host strict-budget journal demonstration. */
public final class SharedBudgetJournalDemo {
    private static final List<StrictBudgetStore.Limit> LIMITS =
            List.of(
                    new StrictBudgetStore.Limit("tenant:shared-demo", "1.00"),
                    new StrictBudgetStore.Limit("feature:shared-demo", "1.00"),
                    new StrictBudgetStore.Limit("task:shared-demo", "1.00"));

    public static void main(String[] args) throws Exception {
        String startGate = System.getenv("GAVIO_DEMO_START_GATE");
        if (startGate != null && !startGate.isBlank()) {
            long deadline = System.nanoTime() + java.util.concurrent.TimeUnit.SECONDS.toNanos(10);
            Path gatePath = Path.of(startGate);
            Files.createFile(Path.of(startGate + ".ready-" + ProcessHandle.current().pid()));
            while (!Files.exists(gatePath)) {
                if (System.nanoTime() >= deadline) {
                    throw new IllegalStateException("timed out waiting for the local test start gate");
                }
                Thread.sleep(10);
            }
        }
        if (args.length == 3) {
            Path filePath = Path.of(args[0]).toAbsolutePath().normalize();
            String reservationId = args[1];
            if ("batch".equals(args[2])) {
                runBatch(filePath, reservationId);
            } else if ("reserve".equals(args[2])) {
                System.out.println("Reserved USD " + reserve(filePath, reservationId) + " for " + reservationId);
            } else if ("try-reserve".equals(args[2])) {
                StrictBudgetStore.ReserveResult result = new FileStrictBudgetStore(filePath)
                        .reserve(reservationId, LIMITS, "0.30");
                System.out.println("Admission: " + (result.accepted() ? "accepted" : "blocked (" + result.reason() + ")"));
            } else if ("settle".equals(args[2])) {
                System.out.println("Settled USD " + settle(filePath, reservationId) + " for " + reservationId);
            } else if ("status".equals(args[2])) {
                StrictBudgetStore store = new FileStrictBudgetStore(filePath);
                StrictBudgetStore.ReservationRecord record = store.reservation(reservationId);
                if (record == null) throw new IllegalStateException("reservation " + reservationId + " was not found");
                StrictBudgetStore.Totals totals = store.totals("tenant:shared-demo");
                System.out.println("Journal status: " + record.status());
                System.out.println("Settled USD " + totals.settledUsd() + ", reserved USD " + totals.reservedUsd());
            } else {
                throw new IllegalArgumentException("phase must be reserve, try-reserve, settle, or status");
            }
            return;
        }
        if (args.length != 0) throw new IllegalArgumentException("usage: script [journal-path reservation-id reserve|settle]");

        Path directory = Files.createTempDirectory("gavio-budget-journal-");
        Path filePath = directory.resolve("budget.journal");
        try {
            String held = reserve(filePath, "shared-demo-1");
            System.out.println("Reopened journal hold: USD " + held);
            String settled = settle(filePath, "shared-demo-1");
            System.out.println("Reopened journal settlement: USD " + settled);
            System.out.println("Reopened journal remaining hold: USD "
                    + new FileStrictBudgetStore(filePath).totals("tenant:shared-demo").reservedUsd());
            System.out.println("Guarantee scope: shared SDK file format, same-host local POSIX filesystem, synthetic amounts");
        } finally {
            Files.deleteIfExists(filePath);
            Files.deleteIfExists(Path.of(filePath + ".lock"));
            Files.deleteIfExists(directory);
        }
    }

    private static String reserve(Path filePath, String reservationId) {
        StrictBudgetStore store = new FileStrictBudgetStore(filePath);
        StrictBudgetStore.ReserveResult result = store.reserve(reservationId, LIMITS, "0.30");
        if (!result.accepted()) throw new IllegalStateException("reservation was not admitted: " + result.reason());
        return new FileStrictBudgetStore(filePath).totals("tenant:shared-demo").reservedUsd();
    }

    private static String settle(Path filePath, String reservationId) {
        StrictBudgetStore store = new FileStrictBudgetStore(filePath);
        StrictBudgetStore.ReservationRecord record = store.reservation(reservationId);
        if (record == null || !"reserved".equals(record.status())) {
            throw new IllegalStateException("reservation " + reservationId + " is not outstanding");
        }
        StrictBudgetStore.SettlementResult result = store.settle(reservationId, "0.20");
        if (!"settled".equals(result.status())) throw new IllegalStateException("unexpected settlement status");
        return new FileStrictBudgetStore(filePath).totals("tenant:shared-demo").settledUsd();
    }

    private static void runBatch(Path directory, String workerId) throws Exception {
        int schedules = Integer.parseInt(System.getenv().getOrDefault("GAVIO_DEMO_BATCH_SCHEDULES", "0"));
        if (schedules < 1) throw new IllegalArgumentException("GAVIO_DEMO_BATCH_SCHEDULES must be positive");
        long processId = ProcessHandle.current().pid();
        for (int schedule = 0; schedule < schedules; schedule++) {
            Path gate = directory.resolve("schedule-" + schedule + ".gate");
            Path ready = Path.of(gate + ".ready-" + processId);
            Path done = Path.of(gate + ".done-" + processId);
            Files.createFile(ready);
            long deadline = System.nanoTime() + java.util.concurrent.TimeUnit.SECONDS.toNanos(10);
            while (!Files.exists(gate)) {
                if (System.nanoTime() >= deadline) throw new IllegalStateException("timed out waiting for local test schedule");
                Thread.sleep(5);
            }
            List<StrictBudgetStore.Limit> limits = new ArrayList<>();
            limits.add(new StrictBudgetStore.Limit("tenant:shared-demo|" + schedule, "1.00"));
            limits.add(new StrictBudgetStore.Limit("feature:shared-demo|" + schedule, "1.00"));
            limits.add(new StrictBudgetStore.Limit("task:shared-demo|" + schedule, "1.00"));
            StrictBudgetStore.ReserveResult result = new FileStrictBudgetStore(
                    directory.resolve("schedule-" + schedule + ".journal"))
                    .reserve(workerId + "-" + schedule, limits, "0.30");
            Files.createFile(done);
            String outcome = result.accepted() ? "accepted" : "blocked (" + result.reason() + ")";
            System.out.println("schedule-" + schedule + ": Admission: " + outcome);
        }
    }
}
