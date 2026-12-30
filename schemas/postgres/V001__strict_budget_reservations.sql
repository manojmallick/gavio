-- Gavio strict-budget reservation schema, shared by the Python, JavaScript,
-- and Java SDK adapters. Amount columns are integer multiples of 10^-12 USD.
-- Apply this migration before constructing a PostgresStrictBudgetStore.

CREATE TABLE IF NOT EXISTS gavio_strict_budget_totals (
    scope TEXT PRIMARY KEY CHECK (length(btrim(scope)) > 0),
    settled_units NUMERIC NOT NULL DEFAULT 0
        CHECK (settled_units >= 0 AND settled_units = trunc(settled_units)),
    reserved_units NUMERIC NOT NULL DEFAULT 0
        CHECK (reserved_units >= 0 AND reserved_units = trunc(reserved_units))
);

CREATE TABLE IF NOT EXISTS gavio_strict_budget_reservations (
    reservation_id TEXT PRIMARY KEY CHECK (length(btrim(reservation_id)) > 0),
    status TEXT NOT NULL CHECK (status IN ('reserved', 'settled', 'breached', 'released', 'denied')),
    request_upper_bound_units NUMERIC NOT NULL
        CHECK (request_upper_bound_units >= 0 AND request_upper_bound_units = trunc(request_upper_bound_units)),
    actual_units NUMERIC
        CHECK (actual_units IS NULL OR (actual_units >= 0 AND actual_units = trunc(actual_units))),
    reason TEXT,
    CHECK ((status IN ('settled', 'breached')) = (actual_units IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS gavio_strict_budget_reservation_scopes (
    reservation_id TEXT NOT NULL
        REFERENCES gavio_strict_budget_reservations (reservation_id) ON DELETE CASCADE,
    scope TEXT NOT NULL CHECK (length(btrim(scope)) > 0),
    cap_units NUMERIC NOT NULL CHECK (cap_units >= 0 AND cap_units = trunc(cap_units)),
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
    PRIMARY KEY (reservation_id, scope),
    UNIQUE (reservation_id, ordinal)
);

CREATE INDEX IF NOT EXISTS gavio_strict_budget_reservations_status_idx
    ON gavio_strict_budget_reservations (status);
