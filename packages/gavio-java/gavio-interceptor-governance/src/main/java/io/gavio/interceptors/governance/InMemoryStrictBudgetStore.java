package io.gavio.interceptors.governance;

import java.math.BigInteger;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/** Atomic within one process. Reservations are lost when the process exits. */
public final class InMemoryStrictBudgetStore implements StrictBudgetStore {
    private static final BigInteger SCALE = BigInteger.TEN.pow(12);
    private static final Pattern USD = Pattern.compile("(?:0|[1-9][0-9]*)(?:\\.[0-9]{1,12})?");
    private final Map<String, ReservationRecord> records = new HashMap<>();
    private final Map<String, BigInteger> settled = new HashMap<>();
    private final Map<String, BigInteger> reserved = new HashMap<>();

    @Override
    public synchronized ReserveResult reserve(
            String reservationId, List<Limit> limits, String requestUpperBoundUsd) {
        if (records.containsKey(reservationId)) {
            return new ReserveResult(false, "reservation_id_reused", null);
        }
        BigInteger upperBound = parseUsd(requestUpperBoundUsd, "requestUpperBoundUsd");
        List<Limit> normalized = normalizeLimits(limits);
        for (Limit limit : normalized) {
            BigInteger current = settled.getOrDefault(limit.scope(), BigInteger.ZERO);
            BigInteger reserved = reservedFor(limit.scope());
            if (current.add(reserved).add(upperBound).compareTo(parseUsd(limit.capUsd(), "capUsd")) > 0) {
                records.put(reservationId, new ReservationRecord(
                        reservationId, "denied", formatUsd(upperBound), null, normalized, "cap_exceeded"));
                return new ReserveResult(false, "cap_exceeded", limit.scope());
            }
        }
        records.put(reservationId, new ReservationRecord(
                reservationId, "reserved", formatUsd(upperBound), null, normalized, null));
        for (Limit limit : normalized) {
            reserved.merge(limit.scope(), upperBound, BigInteger::add);
        }
        return new ReserveResult(true, "reserved", null);
    }

    @Override
    public synchronized boolean release(String reservationId) {
        ReservationRecord record = records.get(reservationId);
        if (record == null) return false;
        if ("released".equals(record.status())) return true;
        if (!"reserved".equals(record.status())) return false;
        removeHold(record);
        records.put(reservationId, new ReservationRecord(
                record.reservationId(), "released", record.requestUpperBoundUsd(), null,
                record.scopes(), "no-provider-dispatch"));
        return true;
    }

    @Override
    public synchronized SettlementResult settle(String reservationId, String actualUsd) {
        ReservationRecord record = records.get(reservationId);
        if (record == null) throw new IllegalArgumentException("unknown strict budget reservation " + reservationId);
        BigInteger actual = parseUsd(actualUsd, "actualUsd");
        BigInteger upperBound = parseUsd(record.requestUpperBoundUsd(), "requestUpperBoundUsd");
        if ("settled".equals(record.status()) || "breached".equals(record.status())) {
            if (!formatUsd(actual).equals(record.actualUsd())) {
                throw new IllegalArgumentException("conflicting settlement for reservation " + reservationId);
            }
            return new SettlementResult(
                    record.status(), record.requestUpperBoundUsd(), formatUsd(actual),
                    formatUsd(actual.subtract(upperBound).max(BigInteger.ZERO)), true);
        }
        if (!"reserved".equals(record.status())) {
            throw new IllegalStateException("reservation " + reservationId + " is " + record.status() + " and cannot settle");
        }
        removeHold(record);
        for (Limit limit : record.scopes()) {
            settled.merge(limit.scope(), actual, BigInteger::add);
        }
        boolean breached = actual.compareTo(upperBound) > 0;
        String status = breached ? "breached" : "settled";
        records.put(reservationId, new ReservationRecord(
                record.reservationId(), status, record.requestUpperBoundUsd(), formatUsd(actual),
                record.scopes(), breached ? "actual-exceeded-reservation" : null));
        return new SettlementResult(
                status, record.requestUpperBoundUsd(), formatUsd(actual),
                formatUsd(actual.subtract(upperBound).max(BigInteger.ZERO)), false);
    }

    @Override
    public synchronized Totals totals(String scope) {
        return new Totals(formatUsd(settled.getOrDefault(scope, BigInteger.ZERO)), formatUsd(reservedFor(scope)));
    }

    @Override
    public synchronized ReservationRecord reservation(String reservationId) {
        return records.get(reservationId);
    }

    private BigInteger reservedFor(String scope) {
        return reserved.getOrDefault(scope, BigInteger.ZERO);
    }

    private void removeHold(ReservationRecord record) {
        BigInteger upperBound = parseUsd(record.requestUpperBoundUsd(), "requestUpperBoundUsd");
        for (Limit limit : record.scopes()) {
            BigInteger remaining = reserved.getOrDefault(limit.scope(), BigInteger.ZERO).subtract(upperBound);
            if (remaining.signum() < 0) {
                throw new IllegalStateException("strict budget reservation hold underflow for " + limit.scope());
            }
            if (remaining.signum() == 0) reserved.remove(limit.scope());
            else reserved.put(limit.scope(), remaining);
        }
    }

    private static List<Limit> normalizeLimits(List<Limit> limits) {
        if (limits == null || limits.isEmpty()) throw new IllegalArgumentException("at least one strict budget limit is required");
        Set<String> seen = new HashSet<>();
        List<Limit> normalized = new ArrayList<>();
        for (Limit limit : limits) {
            if (limit == null || limit.scope() == null || limit.scope().isBlank()) {
                throw new IllegalArgumentException("limit scope must be a non-empty string");
            }
            String scope = limit.scope().trim();
            if (!seen.add(scope)) throw new IllegalArgumentException("duplicate strict budget scope " + scope);
            normalized.add(new Limit(scope, formatUsd(parseUsd(limit.capUsd(), "capUsd"))));
        }
        return List.copyOf(normalized);
    }

    static BigInteger parseUsd(String value, String label) {
        if (value == null || !USD.matcher(value).matches()) {
            throw new IllegalArgumentException(label + " must be a non-negative USD decimal string with at most 12 places");
        }
        int dot = value.indexOf('.');
        String whole = dot < 0 ? value : value.substring(0, dot);
        String fraction = dot < 0 ? "" : value.substring(dot + 1);
        String padded = (fraction + "000000000000").substring(0, 12);
        return new BigInteger(whole).multiply(SCALE).add(new BigInteger(padded));
    }

    static String formatUsd(BigInteger value) {
        BigInteger[] parts = value.divideAndRemainder(SCALE);
        return parts[0] + "." + String.format(Locale.ROOT, "%012d", parts[1]);
    }
}
