package io.gavio.interceptors.governance;

import io.gavio.GavioException.BudgetExceededException;
import io.gavio.GavioRequest;
import io.gavio.GavioResponse;
import io.gavio.interceptors.Executor;
import io.gavio.interceptors.ExecutorPolicy;
import io.gavio.interceptors.InterceptorContext;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;

/** Process-local, opt-in reservation gate around each provider attempt. */
public final class StrictBudgetPolicy implements ExecutorPolicy {
    private static final String DISPATCH_COUNT = "gavio:provider-dispatch-count";
    private static final String SEQUENCE_PREFIX = "strict-budget:sequence:";

    public record Admission(List<StrictBudgetStore.Limit> limits, String requestUpperBoundUsd) {
        public Admission {
            limits = limits == null ? List.of() : List.copyOf(limits);
        }
    }

    @FunctionalInterface
    public interface AdmissionResolver {
        Admission resolve(GavioRequest request, InterceptorContext context);
    }

    @FunctionalInterface
    public interface ActualUsdResolver {
        /** Return null while usage is unresolved. */
        String resolve(GavioRequest request, GavioResponse response);
    }

    private final String policyId;
    private final AdmissionResolver admissionResolver;
    private final ActualUsdResolver actualUsdResolver;
    private final StrictBudgetStore store;

    private StrictBudgetPolicy(Builder builder) {
        this.policyId = builder.policyId;
        this.admissionResolver = builder.admissionResolver;
        this.actualUsdResolver = builder.actualUsdResolver;
        this.store = builder.store;
    }

    public static Builder builder(String policyId) {
        return new Builder(policyId);
    }

    public StrictBudgetStore store() {
        return store;
    }

    @Override
    public String name() {
        return "strict_budget_reservation";
    }

    @Override
    public boolean strictReservationInnermost() {
        return true;
    }

    @Override
    public boolean dryRunSafe() {
        return true;
    }

    @Override
    public CompletableFuture<GavioResponse> around(
            GavioRequest request, InterceptorContext ctx, Executor callNext) {
        Admission admission;
        try {
            admission = admissionResolver.resolve(request, ctx);
            validate(admission);
        } catch (Throwable error) {
            record(ctx, Map.of("status", "blocked", "reason", message(error)));
            return CompletableFuture.failedFuture(
                    new BudgetExceededException("strict budget admission unavailable: " + message(error)));
        }

        String sequenceKey = SEQUENCE_PREFIX + policyId;
        Object previous = ctx.state().get(sequenceKey);
        int attempt = (previous instanceof Number number ? number.intValue() : 0) + 1;
        ctx.state().put(sequenceKey, attempt);
        String reservationId = policyId + ":" + ctx.traceId() + ":" + attempt;
        StrictBudgetStore.ReserveResult result;
        try {
            result = store.reserve(reservationId, admission.limits(), admission.requestUpperBoundUsd());
        } catch (Throwable error) {
            record(ctx, Map.of(
                    "reservationId", reservationId,
                    "status", "blocked",
                    "reason", "reservation-store-unavailable: " + message(error)));
            return CompletableFuture.failedFuture(new BudgetExceededException(
                    "strict budget reservation store unavailable: " + message(error)));
        }
        if (!result.accepted()) {
            Map<String, Object> details = new LinkedHashMap<>();
            details.put("reservationId", reservationId);
            details.put("status", "blocked");
            details.put("reason", result.reason());
            details.put("scope", result.scope());
            record(ctx, details);
            return CompletableFuture.failedFuture(new BudgetExceededException(
                    "strict budget admission blocked for "
                            + (result.scope() == null ? "reservation" : result.scope())
                            + ": " + result.reason()));
        }

        int dispatchBefore = dispatchCount(ctx);
        CompletableFuture<GavioResponse> future;
        try {
            future = callNext.execute(request);
        } catch (Throwable error) {
            finishFailure(ctx, reservationId, dispatchBefore, error);
            return CompletableFuture.failedFuture(error);
        }
        return future.handle((response, error) -> {
            if (error != null) {
                finishFailure(ctx, reservationId, dispatchBefore, error);
                throw error instanceof CompletionException ce ? ce : new CompletionException(error);
            }
            if (dispatchCount(ctx) <= dispatchBefore) {
                try {
                    store.release(reservationId);
                    record(ctx, Map.of(
                            "reservationId", reservationId,
                            "status", "released",
                            "reason", "no-provider-dispatch"));
                } catch (Throwable releaseError) {
                    record(ctx, Map.of(
                            "reservationId", reservationId,
                            "status", "pending",
                            "reason", "reservation-release-store-unavailable: " + message(releaseError)));
                }
                return response;
            }
            String actualUsd;
            try {
                actualUsd = actualUsdResolver.resolve(request, response);
                if (actualUsd != null) InMemoryStrictBudgetStore.parseUsd(actualUsd, "actualUsd");
            } catch (Throwable assessmentError) {
                record(ctx, Map.of(
                        "reservationId", reservationId,
                        "status", "pending",
                        "reason", "settlement-assessment-failed: " + message(assessmentError)));
                return response;
            }
            if (actualUsd == null) {
                record(ctx, Map.of(
                        "reservationId", reservationId,
                        "status", "pending",
                        "reason", "actual-usage-unavailable"));
                return response;
            }
            StrictBudgetStore.SettlementResult settlement;
            try {
                settlement = store.settle(reservationId, actualUsd);
            } catch (Throwable settlementError) {
                record(ctx, Map.of(
                        "reservationId", reservationId,
                        "status", "pending",
                        "reason", "settlement-store-unavailable: " + message(settlementError)));
                return response;
            }
            Map<String, Object> details = new LinkedHashMap<>();
            details.put("reservationId", reservationId);
            details.put("status", settlement.status());
            details.put("requestUpperBoundUsd", settlement.requestUpperBoundUsd());
            details.put("actualUsd", settlement.actualUsd());
            details.put("overageUsd", settlement.overageUsd());
            details.put("replayed", settlement.replayed());
            record(ctx, details);
            return response;
        });
    }

    private void finishFailure(
            InterceptorContext ctx, String reservationId, int dispatchBefore, Throwable error) {
        if (dispatchCount(ctx) <= dispatchBefore) {
            try {
                store.release(reservationId);
                record(ctx, Map.of(
                        "reservationId", reservationId,
                        "status", "released",
                        "reason", "provider-not-dispatched"));
            } catch (Throwable releaseError) {
                record(ctx, Map.of(
                        "reservationId", reservationId,
                        "status", "pending",
                        "reason", "reservation-release-store-unavailable: " + message(releaseError)));
            }
        } else {
            record(ctx, Map.of(
                    "reservationId", reservationId,
                    "status", "pending",
                    "reason", "provider-outcome-unknown: " + message(error)));
        }
    }

    private void record(InterceptorContext ctx, Map<String, Object> details) {
        Map<String, Object> event = new LinkedHashMap<>();
        event.put("kind", "strict_budget");
        event.put("policyId", policyId);
        event.putAll(details);
        ctx.inspect("strict_budget_decision", event);
        ctx.recordGovernanceEvent(event);
    }

    private static int dispatchCount(InterceptorContext ctx) {
        Object value = ctx.state().get(DISPATCH_COUNT);
        return value instanceof Number number ? number.intValue() : 0;
    }

    private static void validate(Admission admission) {
        if (admission == null || admission.limits().isEmpty()) {
            throw new IllegalArgumentException("at least one strict budget limit is required");
        }
        InMemoryStrictBudgetStore.parseUsd(admission.requestUpperBoundUsd(), "requestUpperBoundUsd");
        SetCheck.check(admission.limits());
    }

    private static String message(Throwable error) {
        return error.getMessage() == null ? error.getClass().getSimpleName() : error.getMessage();
    }

    private static final class SetCheck {
        private static void check(List<StrictBudgetStore.Limit> limits) {
            java.util.HashSet<String> seen = new java.util.HashSet<>();
            for (StrictBudgetStore.Limit limit : limits) {
                if (limit == null || limit.scope() == null || limit.scope().isBlank()) {
                    throw new IllegalArgumentException("limit scope must be a non-empty string");
                }
                if (!seen.add(limit.scope().trim())) {
                    throw new IllegalArgumentException("duplicate strict budget scope " + limit.scope());
                }
                InMemoryStrictBudgetStore.parseUsd(limit.capUsd(), "capUsd");
            }
        }
    }

    /** Builder for {@link StrictBudgetPolicy}. */
    public static final class Builder {
        private final String policyId;
        private AdmissionResolver admissionResolver;
        private ActualUsdResolver actualUsdResolver;
        private StrictBudgetStore store = new InMemoryStrictBudgetStore();

        private Builder(String policyId) {
            if (policyId == null || policyId.isBlank()) throw new IllegalArgumentException("policyId must be non-empty");
            this.policyId = policyId.trim();
        }

        public Builder resolveAdmission(AdmissionResolver value) {
            this.admissionResolver = value;
            return this;
        }

        public Builder resolveActualUsd(ActualUsdResolver value) {
            this.actualUsdResolver = value;
            return this;
        }

        public Builder store(StrictBudgetStore value) {
            this.store = value;
            return this;
        }

        public StrictBudgetPolicy build() {
            if (admissionResolver == null) throw new IllegalStateException("resolveAdmission is required");
            if (actualUsdResolver == null) throw new IllegalStateException("resolveActualUsd is required");
            if (store == null) throw new IllegalStateException("store cannot be null");
            return new StrictBudgetPolicy(this);
        }
    }
}
