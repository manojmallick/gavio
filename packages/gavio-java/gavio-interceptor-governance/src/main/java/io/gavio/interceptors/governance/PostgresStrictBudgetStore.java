package io.gavio.interceptors.governance;

import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import javax.sql.DataSource;

/** Shared, restart-safe strict-budget store using an injected JDBC DataSource. */
public final class PostgresStrictBudgetStore implements StrictBudgetStore {
    private final DataSource dataSource;

    public PostgresStrictBudgetStore(DataSource dataSource) {
        if (dataSource == null) throw new IllegalArgumentException("dataSource cannot be null");
        this.dataSource = dataSource;
    }

    @Override
    public ReserveResult reserve(String reservationId, List<Limit> limits, String requestUpperBoundUsd) {
        java.math.BigInteger upperUnits = InMemoryStrictBudgetStore.parseUsd(
                requestUpperBoundUsd, "requestUpperBoundUsd");
        List<Limit> normalized = normalize(limits);
        return transaction(connection -> {
            try (PreparedStatement statement = connection.prepareStatement(
                    """
INSERT INTO gavio_strict_budget_reservations
                           (reservation_id, status, request_upper_bound_units, actual_units, reason)
                       VALUES (?, 'reserved', CAST(? AS NUMERIC), NULL, NULL)
                       ON CONFLICT (reservation_id) DO NOTHING
                       RETURNING reservation_id""")) {
                statement.setString(1, reservationId);
                statement.setString(2, upperUnits.toString());
                try (ResultSet result = statement.executeQuery()) {
                    if (!result.next()) return new ReserveResult(false, "reservation_id_reused", null);
                }
            }

            Map<String, Amounts> locked = lockTotals(connection, normalized);
            for (Limit limit : normalized) {
                Amounts amounts = locked.get(limit.scope());
                java.math.BigInteger cap = InMemoryStrictBudgetStore.parseUsd(limit.capUsd(), "capUsd");
                if (amounts.settled().add(amounts.reserved()).add(upperUnits).compareTo(cap) > 0) {
                    insertScopes(connection, reservationId, normalized);
                    try (PreparedStatement statement = connection.prepareStatement(
                            "UPDATE gavio_strict_budget_reservations "
                                    + "SET status = 'denied', reason = 'cap_exceeded' WHERE reservation_id = ?")) {
                        statement.setString(1, reservationId);
                        statement.executeUpdate();
                    }
                    return new ReserveResult(false, "cap_exceeded", limit.scope());
                }
            }

            for (Limit limit : normalized) {
                try (PreparedStatement statement = connection.prepareStatement(
                        "UPDATE gavio_strict_budget_totals "
                                + "SET reserved_units = reserved_units + CAST(? AS NUMERIC) WHERE scope = ?")) {
                    statement.setString(1, upperUnits.toString());
                    statement.setString(2, limit.scope());
                    if (statement.executeUpdate() != 1) {
                        throw new IllegalStateException("strict budget totals row missing for " + limit.scope());
                    }
                }
            }
            insertScopes(connection, reservationId, normalized);
            return new ReserveResult(true, "reserved", null);
        });
    }

    @Override
    public boolean release(String reservationId) {
        return transaction(connection -> {
            String status;
            java.math.BigInteger upperUnits;
            try (PreparedStatement statement = connection.prepareStatement(
                    """
SELECT status, request_upper_bound_units::text
                       FROM gavio_strict_budget_reservations
                       WHERE reservation_id = ? FOR UPDATE""")) {
                statement.setString(1, reservationId);
                try (ResultSet result = statement.executeQuery()) {
                    if (!result.next()) return false;
                    status = result.getString(1);
                    upperUnits = new java.math.BigInteger(result.getString(2));
                }
            }
            if ("released".equals(status)) return true;
            if (!"reserved".equals(status)) return false;
            List<Limit> scopes = readScopes(connection, reservationId);
            lockTotals(connection, scopes);
            for (Limit limit : scopes) {
                try (PreparedStatement statement = connection.prepareStatement(
                        """
UPDATE gavio_strict_budget_totals
                           SET reserved_units = reserved_units - CAST(? AS NUMERIC)
                           WHERE scope = ? AND reserved_units >= CAST(? AS NUMERIC)
                           RETURNING scope""")) {
                    statement.setString(1, upperUnits.toString());
                    statement.setString(2, limit.scope());
                    statement.setString(3, upperUnits.toString());
                    try (ResultSet result = statement.executeQuery()) {
                        if (!result.next()) {
                            throw new IllegalStateException(
                                    "strict budget reservation hold underflow for " + limit.scope());
                        }
                    }
                }
            }
            try (PreparedStatement statement = connection.prepareStatement(
                    """
UPDATE gavio_strict_budget_reservations
                       SET status = 'released', reason = 'no-provider-dispatch'
                       WHERE reservation_id = ?""")) {
                statement.setString(1, reservationId);
                statement.executeUpdate();
            }
            return true;
        });
    }

    @Override
    public SettlementResult settle(String reservationId, String actualUsd) {
        java.math.BigInteger actualUnits = InMemoryStrictBudgetStore.parseUsd(actualUsd, "actualUsd");
        return transaction(connection -> {
            String status;
            String recordedActual;
            java.math.BigInteger upperUnits;
            try (PreparedStatement statement = connection.prepareStatement(
                    """
SELECT status, request_upper_bound_units::text, actual_units::text
                       FROM gavio_strict_budget_reservations
                       WHERE reservation_id = ? FOR UPDATE""")) {
                statement.setString(1, reservationId);
                try (ResultSet result = statement.executeQuery()) {
                    if (!result.next()) {
                        throw new IllegalArgumentException(
                                "unknown strict budget reservation " + reservationId);
                    }
                    status = result.getString(1);
                    upperUnits = new java.math.BigInteger(result.getString(2));
                    recordedActual = result.getString(3);
                }
            }
            if ("settled".equals(status) || "breached".equals(status)) {
                if (recordedActual == null || !new java.math.BigInteger(recordedActual).equals(actualUnits)) {
                    throw new IllegalArgumentException("conflicting settlement for reservation " + reservationId);
                }
                return settlement(status, upperUnits, actualUnits, true);
            }
            if (!"reserved".equals(status)) {
                throw new IllegalStateException(
                        "reservation " + reservationId + " is " + status + " and cannot settle");
            }

            List<Limit> scopes = readScopes(connection, reservationId);
            lockTotals(connection, scopes);
            for (Limit limit : scopes) {
                try (PreparedStatement statement = connection.prepareStatement(
                        """
UPDATE gavio_strict_budget_totals
                           SET reserved_units = reserved_units - CAST(? AS NUMERIC),
                               settled_units = settled_units + CAST(? AS NUMERIC)
                           WHERE scope = ? AND reserved_units >= CAST(? AS NUMERIC)
                           RETURNING scope""")) {
                    statement.setString(1, upperUnits.toString());
                    statement.setString(2, actualUnits.toString());
                    statement.setString(3, limit.scope());
                    statement.setString(4, upperUnits.toString());
                    try (ResultSet result = statement.executeQuery()) {
                        if (!result.next()) {
                            throw new IllegalStateException(
                                    "strict budget reservation hold underflow for " + limit.scope());
                        }
                    }
                }
            }
            String settledStatus = actualUnits.compareTo(upperUnits) > 0 ? "breached" : "settled";
            String reason = "breached".equals(settledStatus) ? "actual-exceeded-reservation" : null;
            try (PreparedStatement statement = connection.prepareStatement(
                    """
UPDATE gavio_strict_budget_reservations
                       SET status = ?, actual_units = CAST(? AS NUMERIC), reason = ?
                       WHERE reservation_id = ?""")) {
                statement.setString(1, settledStatus);
                statement.setString(2, actualUnits.toString());
                statement.setString(3, reason);
                statement.setString(4, reservationId);
                statement.executeUpdate();
            }
            return settlement(settledStatus, upperUnits, actualUnits, false);
        });
    }

    @Override
    public Totals totals(String scope) {
        try (Connection connection = dataSource.getConnection();
                PreparedStatement statement = connection.prepareStatement(
                        """
SELECT settled_units::text, reserved_units::text
                           FROM gavio_strict_budget_totals WHERE scope = ?""")) {
            statement.setString(1, scope);
            try (ResultSet result = statement.executeQuery()) {
                if (!result.next()) return new Totals(InMemoryStrictBudgetStore.formatUsd(java.math.BigInteger.ZERO),
                        InMemoryStrictBudgetStore.formatUsd(java.math.BigInteger.ZERO));
                return new Totals(
                        InMemoryStrictBudgetStore.formatUsd(new java.math.BigInteger(result.getString(1))),
                        InMemoryStrictBudgetStore.formatUsd(new java.math.BigInteger(result.getString(2))));
            }
        } catch (SQLException error) {
            throw databaseError(error);
        }
    }

    @Override
    public ReservationRecord reservation(String reservationId) {
        try (Connection connection = dataSource.getConnection();
                PreparedStatement statement = connection.prepareStatement(
                        """
SELECT status, request_upper_bound_units::text, actual_units::text, reason
                           FROM gavio_strict_budget_reservations WHERE reservation_id = ?""")) {
            statement.setString(1, reservationId);
            try (ResultSet result = statement.executeQuery()) {
                if (!result.next()) return null;
                String status = result.getString(1);
                String upper = result.getString(2);
                String actual = result.getString(3);
                String reason = result.getString(4);
                List<Limit> scopes = readScopes(connection, reservationId);
                return new ReservationRecord(
                        reservationId,
                        status,
                        InMemoryStrictBudgetStore.formatUsd(new java.math.BigInteger(upper)),
                        actual == null ? null : InMemoryStrictBudgetStore.formatUsd(new java.math.BigInteger(actual)),
                        scopes,
                        reason);
            }
        } catch (SQLException error) {
            throw databaseError(error);
        }
    }

    private Map<String, Amounts> lockTotals(Connection connection, List<Limit> limits) throws SQLException {
        List<String> scopes = limits.stream().map(Limit::scope).distinct().sorted().toList();
        Map<String, Amounts> result = new HashMap<>();
        for (String scope : scopes) {
            try (PreparedStatement insert = connection.prepareStatement(
                    """
INSERT INTO gavio_strict_budget_totals
                           (scope, settled_units, reserved_units) VALUES (?, 0, 0)
                       ON CONFLICT (scope) DO NOTHING""")) {
                insert.setString(1, scope);
                insert.executeUpdate();
            }
            try (PreparedStatement select = connection.prepareStatement(
                    """
SELECT settled_units::text, reserved_units::text
                       FROM gavio_strict_budget_totals WHERE scope = ? FOR UPDATE""")) {
                select.setString(1, scope);
                try (ResultSet rows = select.executeQuery()) {
                    if (!rows.next()) throw new IllegalStateException("could not lock strict budget totals for " + scope);
                    result.put(scope, new Amounts(
                            new java.math.BigInteger(rows.getString(1)),
                            new java.math.BigInteger(rows.getString(2))));
                }
            }
        }
        return result;
    }

    private static void insertScopes(Connection connection, String reservationId, List<Limit> limits)
            throws SQLException {
        for (int ordinal = 0; ordinal < limits.size(); ordinal++) {
            Limit limit = limits.get(ordinal);
            try (PreparedStatement statement = connection.prepareStatement(
                    """
INSERT INTO gavio_strict_budget_reservation_scopes
                           (reservation_id, scope, cap_units, ordinal)
                       VALUES (?, ?, CAST(? AS NUMERIC), ?)""")) {
                statement.setString(1, reservationId);
                statement.setString(2, limit.scope());
                statement.setString(3, InMemoryStrictBudgetStore.parseUsd(limit.capUsd(), "capUsd").toString());
                statement.setInt(4, ordinal);
                statement.executeUpdate();
            }
        }
    }

    private static List<Limit> readScopes(Connection connection, String reservationId) throws SQLException {
        List<Limit> scopes = new ArrayList<>();
        try (PreparedStatement statement = connection.prepareStatement(
                """
SELECT scope, cap_units::text
                   FROM gavio_strict_budget_reservation_scopes
                   WHERE reservation_id = ? ORDER BY ordinal""")) {
            statement.setString(1, reservationId);
            try (ResultSet result = statement.executeQuery()) {
                while (result.next()) {
                    scopes.add(new Limit(
                            result.getString(1),
                            InMemoryStrictBudgetStore.formatUsd(new java.math.BigInteger(result.getString(2)))));
                }
            }
        }
        return List.copyOf(scopes);
    }

    private static List<Limit> normalize(List<Limit> limits) {
        if (limits == null || limits.isEmpty()) {
            throw new IllegalArgumentException("at least one strict budget limit is required");
        }
        Set<String> seen = new HashSet<>();
        List<Limit> normalized = new ArrayList<>();
        for (Limit limit : limits) {
            if (limit == null || limit.scope() == null || limit.scope().isBlank()) {
                throw new IllegalArgumentException("limit scope must be a non-empty string");
            }
            String scope = limit.scope().trim();
            if (!seen.add(scope)) throw new IllegalArgumentException("duplicate strict budget scope " + scope);
            normalized.add(new Limit(
                    scope,
                    InMemoryStrictBudgetStore.formatUsd(
                            InMemoryStrictBudgetStore.parseUsd(limit.capUsd(), "capUsd"))));
        }
        return List.copyOf(normalized);
    }

    private static SettlementResult settlement(
            String status,
            java.math.BigInteger upperUnits,
            java.math.BigInteger actualUnits,
            boolean replayed) {
        return new SettlementResult(
                status,
                InMemoryStrictBudgetStore.formatUsd(upperUnits),
                InMemoryStrictBudgetStore.formatUsd(actualUnits),
                InMemoryStrictBudgetStore.formatUsd(actualUnits.subtract(upperUnits).max(java.math.BigInteger.ZERO)),
                replayed);
    }

    private <T> T transaction(SqlWork<T> operation) {
        try (Connection connection = dataSource.getConnection()) {
            boolean previousAutoCommit = connection.getAutoCommit();
            if (!previousAutoCommit) {
                throw new IllegalStateException(
                        "PostgreSQL strict budget store requires auto-commit connections from its DataSource");
            }
            Throwable transactionFailure = null;
            try {
                connection.setAutoCommit(false);
                T result = operation.run(connection);
                connection.commit();
                return result;
            } catch (SQLException | RuntimeException | Error error) {
                transactionFailure = error;
                try {
                    connection.rollback();
                } catch (SQLException rollbackError) {
                    error.addSuppressed(rollbackError);
                }
                if (error instanceof RuntimeException runtime) throw runtime;
                if (error instanceof Error fatal) throw fatal;
                throw databaseError((SQLException) error);
            } finally {
                try {
                    connection.setAutoCommit(previousAutoCommit);
                } catch (SQLException resetError) {
                    if (transactionFailure != null) transactionFailure.addSuppressed(resetError);
                    else throw databaseError(resetError);
                }
            }
        } catch (SQLException error) {
            throw databaseError(error);
        }
    }

    private static IllegalStateException databaseError(SQLException error) {
        return new IllegalStateException("PostgreSQL strict budget store operation failed", error);
    }

    @FunctionalInterface
    private interface SqlWork<T> {
        T run(Connection connection) throws SQLException;
    }

    private record Amounts(java.math.BigInteger settled, java.math.BigInteger reserved) {}
}
