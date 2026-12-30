package io.gavio.g5d;

import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.audit.AuditInterceptor;
import io.gavio.interceptors.audit.sinks.JsonlSink;
import io.gavio.interceptors.governance.PostgresStrictBudgetStore;
import io.gavio.interceptors.governance.StrictBudgetPolicy;
import io.gavio.interceptors.governance.StrictBudgetStore;
import io.gavio.interceptors.governance.StrictBudgetStore.Limit;
import io.gavio.json.Json;
import io.gavio.providers.MockProvider;
import io.gavio.providers.ProviderAdapter;
import io.gavio.types.Message;
import io.gavio.types.Provider;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.lang.management.ManagementFactory;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.math.BigDecimal;
import java.net.URI;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Flow;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import javax.sql.DataSource;
import org.postgresql.ds.PGSimpleDataSource;

/** One isolated process sample for the G5d Java adapter. */
public final class JavaG5dWorker {
    private static final String FIXTURE_MODEL = "gpt-4o-mini";
    private static final String FIXTURE_INPUT = "g5d fixed input";
    private static final String FIXTURE_RESPONSE = "g5d fixed response";
    private static final String UPPER_BOUND_USD = "0.000100000000";
    private static final String ACTUAL_USD = "0.000010000000";
    private static final String SCOPE_CAP_USD = "1000.000000000000";
    private static final Set<String> VARIANTS = Set.of(
            "direct-mock",
            "existing-stable-build",
            "candidate-metadata-only",
            "candidate-durable-local-audit",
            "candidate-shared-budget",
            "candidate-streaming");

    private JavaG5dWorker() {}

    public static void main(String[] argv) {
        try {
            System.out.println(Json.write(run(parseArgs(argv))));
        } catch (Throwable error) {
            System.err.println("G5d Java worker failed: " + message(error));
            System.exit(1);
        }
    }

    private static Map<String, Object> run(Map<String, String> args) throws Exception {
        String variant = required(args, "variant");
        if (!VARIANTS.contains(variant)) throw new IllegalArgumentException("unsupported variant " + variant);
        int warmup = integer(args, "warmup", -1);
        int observations = integer(args, "observations", -1);
        if (warmup < 0 || observations < 1) throw new IllegalArgumentException("invalid warmup or observation count");
        Path runDir = Path.of(required(args, "run-dir")).toAbsolutePath();
        Files.createDirectories(runDir);

        TrackingProvider provider = new TrackingProvider(
                new MockProvider(FIXTURE_RESPONSE, FIXTURE_MODEL, null));
        Gateway gateway = null;
        JsonlSink auditSink = null;
        TimedStore budgetStore = null;
        DataSource budgetDataSource = null;
        StrictBudgetStore.Totals initialTotals = null;
        String scope = null;
        double recoveryUs = 0;
        List<Double> lockWaitUs = new ArrayList<>();

        if (!"direct-mock".equals(variant)) {
            var builder = Gateway.builder().adapter(provider).model(FIXTURE_MODEL);
            if ("candidate-durable-local-audit".equals(variant)) {
                auditSink = new JsonlSink(runDir.resolve("audit.jsonl"), true);
                builder.use(new AuditInterceptor(auditSink));
            } else if ("candidate-shared-budget".equals(variant)) {
                String databaseUrl = requiredEnv("GAVIO_TEST_DATABASE_URL");
                String schema = requiredEnv("GAVIO_TEST_POSTGRES_SCHEMA");
                if (!schema.matches("[A-Za-z_][A-Za-z0-9_]*")) {
                    throw new IllegalArgumentException("GAVIO_TEST_POSTGRES_SCHEMA must be a simple SQL identifier");
                }
                scope = required(args, "scope");
                int previousCalls = integer(args, "previous-calls", 0);
                if (previousCalls < 0) throw new IllegalArgumentException("previous-calls cannot be negative");
                PGSimpleDataSource postgres = createDataSource(databaseUrl, schema);
                budgetDataSource = timedDataSource(postgres, lockWaitUs);
                budgetStore = new TimedStore(new PostgresStrictBudgetStore(budgetDataSource));
                long recoveryStarted = System.nanoTime();
                initialTotals = budgetStore.totals(scope);
                recoveryUs = elapsedUs(recoveryStarted);
                String finalScope = scope;
                builder.use(StrictBudgetPolicy.builder(scope)
                        .resolveAdmission((request, context) -> new StrictBudgetPolicy.Admission(
                                List.of(new Limit(finalScope, SCOPE_CAP_USD)), UPPER_BOUND_USD))
                        .resolveActualUsd((request, response) -> ACTUAL_USD)
                        .store(budgetStore)
                        .build());
            }
            gateway = builder.build();
        }

        int callCount = warmup + observations;
        List<Double> latencyUs = new ArrayList<>(observations);
        List<Double> streamFirstChunkUs = new ArrayList<>(observations);
        List<Double> firstCallerEventUs = new ArrayList<>(observations);
        List<Double> streamCompletionUs = new ArrayList<>(observations);
        List<Double> requestLockWaitUs = new ArrayList<>(observations);
        List<Double> reserveUs = new ArrayList<>(observations);
        List<Double> settleUs = new ArrayList<>(observations);
        var digest = java.security.MessageDigest.getInstance("SHA-256");
        long cpuStarted = processCpuNanos();
        long measurementStarted = 0;

        for (int index = 0; index < callCount; index++) {
            long callStarted = System.nanoTime();
            if (index == warmup) measurementStarted = callStarted;
            provider.startCall(callStarted);
            int lockStart = lockWaitUs.size();
            int reserveStart = budgetStore == null ? 0 : budgetStore.reserveUs().size();
            int settleStart = budgetStore == null ? 0 : budgetStore.settleUs().size();
            Invocation invocation = invoke(variant, gateway, provider, callStarted);
            double elapsed = elapsedUs(callStarted);
            if (index >= warmup) {
                latencyUs.add(elapsed);
                digest.update((invocation.content() + "\n").getBytes(StandardCharsets.UTF_8));
                if ("candidate-streaming".equals(variant)) {
                    streamFirstChunkUs.add(provider.lastFirstChunkUs());
                    firstCallerEventUs.add(invocation.firstCallerEventUs());
                    streamCompletionUs.add(invocation.streamCompletionUs());
                }
                if (budgetStore != null) {
                    requestLockWaitUs.add(sum(lockWaitUs.subList(lockStart, lockWaitUs.size())));
                    reserveUs.add(sum(budgetStore.reserveUs().subList(reserveStart, budgetStore.reserveUs().size())));
                    settleUs.add(sum(budgetStore.settleUs().subList(settleStart, budgetStore.settleUs().size())));
                }
            }
        }

        double measurementSeconds = (System.nanoTime() - measurementStarted) / 1_000_000_000.0;
        long cpuUs = Math.max(0, processCpuNanos() - cpuStarted) / 1_000L;
        Map<String, Object> samples = new LinkedHashMap<>();
        samples.put("latencyUs", latencyUs);
        samples.put("throughputPerSecond", observations / measurementSeconds);
        samples.put("peakRssBytes", peakRssBytes());
        samples.put("cpuTimeUs", cpuUs);
        samples.put("errorCount", 0);

        if ("candidate-durable-local-audit".equals(variant)) {
            List<String> records = Files.readAllLines(runDir.resolve("audit.jsonl"), StandardCharsets.UTF_8)
                    .stream().filter(line -> !line.isBlank()).toList();
            if (records.size() != callCount) throw new IllegalStateException("audit record count differs from calls");
            for (String line : records) {
                if (!"ok".equals(Json.parseObject(line).get("status"))) {
                    throw new IllegalStateException("durable audit output contains a non-ok record");
                }
            }
            samples.put("auditRecords", records.size());
            samples.put("droppedAuditEvents", 0);
            samples.put("queueBacklogMax", 0);
            // JsonlSink force(true) completes before the synchronous audit future resolves.
            samples.put("shutdownDrainUs", 0.0);
            samples.put("fsyncEnabled", true);
        }
        if ("candidate-streaming".equals(variant)) {
            samples.put("providerFirstChunkUs", streamFirstChunkUs);
            samples.put("firstCallerEventUs", firstCallerEventUs);
            samples.put("streamCompletionUs", streamCompletionUs);
        }

        boolean budgetPassed = true;
        Map<String, Object> checks = new LinkedHashMap<>();
        if (budgetStore != null) {
            int previousCalls = integer(args, "previous-calls", 0);
            StrictBudgetStore.Totals finalTotals = budgetStore.totals(scope);
            String expectedBefore = money(new BigDecimal(ACTUAL_USD).multiply(BigDecimal.valueOf(previousCalls)));
            String expectedAfter = money(new BigDecimal(ACTUAL_USD).multiply(BigDecimal.valueOf(previousCalls + callCount)));
            budgetPassed = initialTotals != null
                    && sameMoney(initialTotals.settledUsd(), expectedBefore)
                    && sameMoney(initialTotals.reservedUsd(), "0")
                    && sameMoney(finalTotals.settledUsd(), expectedAfter)
                    && sameMoney(finalTotals.reservedUsd(), "0")
                    && budgetStore.reserveCount() == callCount
                    && budgetStore.settleCount() == callCount;
            samples.put("lockWaitUs", requestLockWaitUs);
            samples.put("reserveUs", reserveUs);
            samples.put("settleUs", settleUs);
            samples.put("recoveryUs", recoveryUs);
            samples.put("storageBytes", postgresStorageBytes(budgetDataSource));
            checks.put("reservations", budgetStore.reserveCount());
            checks.put("settlements", budgetStore.settleCount());
            checks.put("persistedSettledUsdBefore", initialTotals.settledUsd());
            checks.put("persistedSettledUsdAfter", finalTotals.settledUsd());
        }

        checks.put("pass", latencyUs.size() == observations
                && provider.dispatchCount() == callCount
                && budgetPassed);
        checks.put("callCount", callCount);
        checks.put("providerDispatches", provider.dispatchCount());
        checks.put("outputDigest", "sha256:" + java.util.HexFormat.of().formatHex(digest.digest()));
        if (!Boolean.TRUE.equals(checks.get("pass"))) throw new IllegalStateException("worker correctness self-check failed");

        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("sdk", "java");
        payload.put("variant", variant);
        payload.put("samples", samples);
        payload.put("checks", checks);
        return payload;
    }

    private static Invocation invoke(String variant, Gateway gateway, TrackingProvider provider, long started)
            throws Exception {
        if ("direct-mock".equals(variant)) {
            GavioResponse response = provider.complete(request(provider)).get(30, TimeUnit.SECONDS);
            return new Invocation(response.content(), null, null);
        }
        if (!"candidate-streaming".equals(variant)) {
            GavioResponse response = gateway.complete(request(provider)).get(30, TimeUnit.SECONDS);
            return new Invocation(response.content(), null, null);
        }

        StringBuffer output = new StringBuffer();
        AtomicReference<Double> firstCallerEventUs = new AtomicReference<>();
        AtomicReference<Throwable> error = new AtomicReference<>();
        CountDownLatch completed = new CountDownLatch(1);
        gateway.stream(request(provider)).subscribe(new Flow.Subscriber<>() {
            @Override
            public void onSubscribe(Flow.Subscription subscription) {
                subscription.request(Long.MAX_VALUE);
            }

            @Override
            public void onNext(String item) {
                firstCallerEventUs.compareAndSet(null, elapsedUs(started));
                output.append(item);
            }

            @Override
            public void onError(Throwable failure) {
                error.set(failure);
                completed.countDown();
            }

            @Override
            public void onComplete() {
                completed.countDown();
            }
        });
        if (!completed.await(30, TimeUnit.SECONDS)) throw new IllegalStateException("Gateway stream timed out");
        if (error.get() != null) throw new IllegalStateException("Gateway stream failed", error.get());
        if (firstCallerEventUs.get() == null || provider.lastFirstChunkUs() == null) {
            throw new IllegalStateException("stream did not produce provider and caller events");
        }
        return new Invocation(output.toString(), firstCallerEventUs.get(), elapsedUs(started));
    }

    private static GavioRequest request(ProviderAdapter provider) {
        return GavioRequest.builder()
                .message("user", FIXTURE_INPUT)
                .model(FIXTURE_MODEL)
                .provider(Provider.coerce(provider.providerName()))
                .build();
    }

    private static Map<String, String> parseArgs(String[] argv) {
        Map<String, String> result = new LinkedHashMap<>();
        for (int index = 0; index < argv.length; index += 2) {
            String name = argv[index];
            if (!name.startsWith("--") || index + 1 >= argv.length) {
                throw new IllegalArgumentException("invalid worker arguments near " + name);
            }
            result.put(name.substring(2), argv[index + 1]);
        }
        return result;
    }

    private static int integer(Map<String, String> args, String key, int fallback) {
        String value = args.get(key);
        return value == null ? fallback : Integer.parseInt(value);
    }

    private static String required(Map<String, String> args, String key) {
        String value = args.get(key);
        if (value == null || value.isBlank()) throw new IllegalArgumentException("--" + key + " is required");
        return value;
    }

    private static String requiredEnv(String key) {
        String value = System.getenv(key);
        if (value == null || value.isBlank()) throw new IllegalArgumentException(key + " is required");
        return value;
    }

    private static PGSimpleDataSource createDataSource(String rawUrl, String schema) {
        PGSimpleDataSource source = new PGSimpleDataSource();
        if (rawUrl.startsWith("jdbc:")) {
            source.setURL(rawUrl);
        } else {
            URI parsed = URI.create(rawUrl);
            if (!"postgresql".equals(parsed.getScheme())) throw new IllegalArgumentException("PostgreSQL URL is invalid");
            source.setServerNames(new String[] {parsed.getHost()});
            source.setPortNumbers(new int[] {parsed.getPort() < 0 ? 5432 : parsed.getPort()});
            source.setDatabaseName(parsed.getPath().replaceFirst("^/", ""));
            if (parsed.getUserInfo() != null) {
                String[] credentials = parsed.getUserInfo().split(":", 2);
                source.setUser(URLDecoder.decode(credentials[0], StandardCharsets.UTF_8));
                if (credentials.length == 2) source.setPassword(URLDecoder.decode(credentials[1], StandardCharsets.UTF_8));
            }
        }
        source.setOptions("-c search_path=" + schema);
        return source;
    }

    private static DataSource timedDataSource(DataSource source, List<Double> lockWaitUs) {
        return (DataSource) Proxy.newProxyInstance(
                JavaG5dWorker.class.getClassLoader(), new Class<?>[] {DataSource.class}, (proxy, method, args) -> {
                    if ("getConnection".equals(method.getName())) {
                        Connection connection = (Connection) invokeMethod(method, source, args);
                        return timedConnection(connection, lockWaitUs);
                    }
                    return invokeMethod(method, source, args);
                });
    }

    private static Connection timedConnection(Connection connection, List<Double> lockWaitUs) {
        return (Connection) Proxy.newProxyInstance(
                JavaG5dWorker.class.getClassLoader(), new Class<?>[] {Connection.class}, (proxy, method, args) -> {
                    if ("prepareStatement".equals(method.getName())
                            && args != null && args.length > 0 && args[0] instanceof String sql) {
                        PreparedStatement statement = (PreparedStatement) invokeMethod(method, connection, args);
                        return timedStatement(statement, sql, lockWaitUs);
                    }
                    return invokeMethod(method, connection, args);
                });
    }

    private static PreparedStatement timedStatement(
            PreparedStatement statement, String sql, List<Double> lockWaitUs) {
        boolean locking = sql.toUpperCase(java.util.Locale.ROOT).contains("FOR UPDATE");
        return (PreparedStatement) Proxy.newProxyInstance(
                JavaG5dWorker.class.getClassLoader(), new Class<?>[] {PreparedStatement.class}, (proxy, method, args) -> {
                    if (locking && method.getName().startsWith("execute")) {
                        long started = System.nanoTime();
                        try {
                            return invokeMethod(method, statement, args);
                        } finally {
                            lockWaitUs.add(elapsedUs(started));
                        }
                    }
                    return invokeMethod(method, statement, args);
                });
    }

    private static Object invokeMethod(Method method, Object target, Object[] args) throws Throwable {
        try {
            return method.invoke(target, args);
        } catch (InvocationTargetException error) {
            throw error.getCause();
        }
    }

    private static long postgresStorageBytes(DataSource source) throws Exception {
        String sql = "SELECT COALESCE(SUM(pg_total_relation_size((current_schema() || '.' || table_name)::regclass)), 0)::bigint "
                + "FROM unnest(ARRAY['gavio_strict_budget_reservations','gavio_strict_budget_reservation_scopes',"
                + "'gavio_strict_budget_totals']::text[]) AS relations(table_name)";
        try (Connection connection = source.getConnection();
                Statement statement = connection.createStatement();
                ResultSet result = statement.executeQuery(sql)) {
            return result.next() ? result.getLong(1) : 0;
        }
    }

    private static long processCpuNanos() {
        Object bean = ManagementFactory.getOperatingSystemMXBean();
        if (bean instanceof com.sun.management.OperatingSystemMXBean extended) {
            return Math.max(0, extended.getProcessCpuTime());
        }
        return 0;
    }

    private static long peakRssBytes() {
        Path status = Path.of("/proc/self/status");
        try {
            for (String line : Files.readAllLines(status, StandardCharsets.UTF_8)) {
                if (line.startsWith("VmHWM:")) {
                    String digits = line.replaceAll("[^0-9]", "");
                    return Long.parseLong(digits) * 1024;
                }
            }
        } catch (Exception ignored) {
            // macOS and other non-procfs systems use a current RSS fallback below.
        }
        try {
            String pid = ManagementFactory.getRuntimeMXBean().getName().split("@", 2)[0];
            Process process = new ProcessBuilder("ps", "-o", "rss=", "-p", pid).start();
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(process.getInputStream(), StandardCharsets.UTF_8))) {
                String value = reader.readLine();
                if (process.waitFor(5, TimeUnit.SECONDS) && value != null) return Long.parseLong(value.trim()) * 1024;
            }
        } catch (Exception ignored) {
            // Keep the worker's correctness result available if OS RSS cannot be queried.
        }
        return Runtime.getRuntime().totalMemory();
    }

    private static double elapsedUs(long startedNanos) {
        return (System.nanoTime() - startedNanos) / 1_000.0;
    }

    private static double sum(List<Double> values) {
        return values.stream().mapToDouble(Double::doubleValue).sum();
    }

    private static String money(BigDecimal amount) {
        return amount.setScale(12, java.math.RoundingMode.UNNECESSARY).toPlainString();
    }

    private static boolean sameMoney(String left, String right) {
        return new BigDecimal(left).compareTo(new BigDecimal(right)) == 0;
    }

    private static String message(Throwable error) {
        Throwable value = error;
        while (value.getCause() != null && value instanceof java.util.concurrent.CompletionException) value = value.getCause();
        return value.getMessage() == null ? value.getClass().getSimpleName() : value.getMessage();
    }

    private record Invocation(String content, Double firstCallerEventUs, Double streamCompletionUs) {}

    private static final class TrackingProvider implements ProviderAdapter {
        private final MockProvider delegate;
        private int dispatchCount;
        private long callStartedNanos;
        private Double firstChunkUs;

        TrackingProvider(MockProvider delegate) {
            this.delegate = delegate;
        }

        void startCall(long started) {
            callStartedNanos = started;
            firstChunkUs = null;
        }

        int dispatchCount() {
            return dispatchCount;
        }

        Double lastFirstChunkUs() {
            return firstChunkUs;
        }

        @Override
        public String providerName() {
            return delegate.providerName();
        }

        @Override
        public CompletableFuture<GavioResponse> complete(GavioRequest request) {
            dispatchCount++;
            return delegate.complete(request);
        }

        @Override
        public Flow.Publisher<String> stream(GavioRequest request) {
            dispatchCount++;
            List<String> chunks = new ArrayList<>();
            String[] words = FIXTURE_RESPONSE.split(" ");
            for (int index = 0; index < words.length; index++) {
                chunks.add(words[index] + (index + 1 < words.length ? " " : ""));
            }
            return subscriber -> subscriber.onSubscribe(new Flow.Subscription() {
                private int index;
                private boolean cancelled;

                @Override
                public void request(long amount) {
                    if (cancelled || amount <= 0) return;
                    long emitted = 0;
                    while (emitted < amount && index < chunks.size() && !cancelled) {
                        if (firstChunkUs == null) firstChunkUs = elapsedUs(callStartedNanos);
                        subscriber.onNext(chunks.get(index++));
                        emitted++;
                    }
                    if (index >= chunks.size() && !cancelled) {
                        cancelled = true;
                        subscriber.onComplete();
                    }
                }

                @Override
                public void cancel() {
                    cancelled = true;
                }
            });
        }

        @Override
        public GavioResponse buildStreamResponse(GavioRequest request, String content, long startedNanos) {
            return delegate.buildStreamResponse(request, content, startedNanos);
        }

        @Override
        public CompletableFuture<Boolean> healthCheck() {
            return delegate.healthCheck();
        }

        @Override
        public java.util.Optional<String> reportedModelVersion() {
            return delegate.reportedModelVersion();
        }
    }

    private static final class TimedStore implements StrictBudgetStore {
        private final StrictBudgetStore delegate;
        private final List<Double> reserveUs = new ArrayList<>();
        private final List<Double> settleUs = new ArrayList<>();
        private int reserveCount;
        private int settleCount;

        TimedStore(StrictBudgetStore delegate) {
            this.delegate = delegate;
        }

        @Override
        public ReserveResult reserve(String reservationId, List<Limit> limits, String upper) {
            long started = System.nanoTime();
            reserveCount++;
            try {
                return delegate.reserve(reservationId, limits, upper);
            } finally {
                reserveUs.add(elapsedUs(started));
            }
        }

        @Override
        public boolean release(String reservationId) {
            return delegate.release(reservationId);
        }

        @Override
        public SettlementResult settle(String reservationId, String actual) {
            long started = System.nanoTime();
            settleCount++;
            try {
                return delegate.settle(reservationId, actual);
            } finally {
                settleUs.add(elapsedUs(started));
            }
        }

        @Override
        public Totals totals(String scope) {
            return delegate.totals(scope);
        }

        @Override
        public ReservationRecord reservation(String reservationId) {
            return delegate.reservation(reservationId);
        }

        List<Double> reserveUs() { return reserveUs; }
        List<Double> settleUs() { return settleUs; }
        int reserveCount() { return reserveCount; }
        int settleCount() { return settleCount; }
    }
}
