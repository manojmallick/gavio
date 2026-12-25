package io.gavio.interceptors.governance;

import java.util.List;

/** Atomic reservation storage contract. Implementations define their process and durability scope. */
public interface StrictBudgetStore {
    record Limit(String scope, String capUsd) {}

    record ReserveResult(boolean accepted, String reason, String scope) {}

    record SettlementResult(
            String status,
            String requestUpperBoundUsd,
            String actualUsd,
            String overageUsd,
            boolean replayed) {}

    record ReservationRecord(
            String reservationId,
            String status,
            String requestUpperBoundUsd,
            String actualUsd,
            List<Limit> scopes,
            String reason) {}

    record Totals(String settledUsd, String reservedUsd) {}

    ReserveResult reserve(String reservationId, List<Limit> limits, String requestUpperBoundUsd);

    boolean release(String reservationId);

    SettlementResult settle(String reservationId, String actualUsd);

    Totals totals(String scope);

    ReservationRecord reservation(String reservationId);
}
