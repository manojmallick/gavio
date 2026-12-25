import io.gavio.Gateway;
import io.gavio.GavioRequest;
import io.gavio.PricingProvider;
import io.gavio.interceptors.governance.InMemoryStrictBudgetStore;
import io.gavio.interceptors.governance.StrictBudgetPolicy;
import io.gavio.interceptors.governance.StrictBudgetStore;
import io.gavio.providers.MockProvider;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Offline process-local strict reservation example with a synthetic rate card. */
public final class StrictBudgetReservationsDemo {
    public static void main(String[] args) throws Exception {
        List<StrictBudgetStore.Limit> limits =
                List.of(new StrictBudgetStore.Limit("tenant:demo", "1.00"));
        InMemoryStrictBudgetStore store = new InMemoryStrictBudgetStore();
        ExecutorService workers = Executors.newFixedThreadPool(8);
        CountDownLatch start = new CountDownLatch(1);
        try {
            List<CompletableFuture<String>> attempts = new ArrayList<>();
            for (int index = 0; index < 8; index++) {
                final int attempt = index;
                attempts.add(CompletableFuture.supplyAsync(() -> {
                    try {
                        start.await();
                    } catch (InterruptedException error) {
                        Thread.currentThread().interrupt();
                        throw new RuntimeException(error);
                    }
                    String id = "race-" + attempt;
                    return store.reserve(id, limits, "0.30").accepted() ? id : null;
                }, workers));
            }
            start.countDown();
            List<String> accepted = attempts.stream().map(CompletableFuture::join)
                    .filter(value -> value != null).toList();
            require(accepted.size() == 3, "expected three admissions under USD 1.00");
            require("0.900000000000".equals(store.totals("tenant:demo").reservedUsd()), "bad hold total");
            for (String id : accepted) store.settle(id, "0.20");
            require("0.600000000000".equals(store.totals("tenant:demo").settledUsd()), "bad settled total");
            require(store.reserve("race-after-settlement", limits, "0.30").accepted(), "next request should fit");
        } finally {
            workers.shutdownNow();
        }

        PricingProvider pricing = new PricingProvider(null, List.of(new PricingProvider.RateCard(
                "DEV-STRICT-01", "bounded-chat", "1", "1", 1_000_000,
                "USD", null, null, null, null, null, "synthetic-test-fixture", "synthetic",
                false, List.of(), List.of("chat"))));
        InMemoryStrictBudgetStore gatewayStore = new InMemoryStrictBudgetStore();
        StrictBudgetPolicy strict = StrictBudgetPolicy.builder("strict-dev-01")
                .resolveAdmission((request, context) -> {
                    boolean fixedPrompt = request.messages().size() == 1
                            && "user".equals(request.messages().get(0).role())
                            && "bounded offline request".equals(request.messages().get(0).content());
                    if (!"bounded-chat".equals(request.model()) || !fixedPrompt
                            || !request.images().isEmpty() || request.maxTokens() > 1024 || request.hasTools()) {
                        throw new IllegalArgumentException("request falls outside the demonstrated bounded operation");
                    }
                    return new StrictBudgetPolicy.Admission(
                            List.of(new StrictBudgetStore.Limit("tenant:demo-gateway", "0.50")), "0.01");
                })
                .resolveActualUsd((request, response) -> {
                    // Fixed synthetic provider usage keeps output identical across SDK tokenizers.
                    PricingProvider.Assessment assessment = pricing.assess(
                            response.model(),
                            new PricingProvider.UsageBreakdown(10, 5),
                            response.provider(), "chat", null, request.model());
                    return "priced".equals(assessment.status()) || "free".equals(assessment.status())
                            ? assessment.amountUsd() : null;
                })
                .store(gatewayStore)
                .build();
        Gateway gateway = Gateway.builder()
                .adapter(new MockProvider(null, "mock-1", pricing))
                .model("bounded-chat")
                .use(strict)
                .build();
        GavioResponseView result = complete(gateway);
        StrictBudgetStore.Totals totals = gatewayStore.totals("tenant:demo-gateway");
        require("0.000000000000".equals(totals.reservedUsd()), "successful attempt was not settled");
        System.out.println("Concurrent admission: 3 of 8 attempts at USD 0.30");
        System.out.println("After settlement: USD " + store.totals("tenant:demo").settledUsd() + " settled");
        System.out.println("Gateway mock response: " + result.content());
        System.out.println("Modeled settlement: USD " + totals.settledUsd() + " from DEV-STRICT-01");
        System.out.println("Guarantee scope: one in-memory store instance, synthetic card, no provider bill");
    }

    private static GavioResponseView complete(Gateway gateway) {
        var response = gateway.complete(GavioRequest.builder()
                .message("user", "bounded offline request")
                .model("bounded-chat")
                .option("maxTokens", 1024)
                .build()).join();
        return new GavioResponseView(response.content());
    }

    private record GavioResponseView(String content) {}

    private static void require(boolean valid, String message) {
        if (!valid) throw new IllegalStateException(message);
    }
}
