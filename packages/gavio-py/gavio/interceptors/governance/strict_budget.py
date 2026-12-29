"""Atomic reservation gates for bounded provider attempts.

The in-memory store is process-local. The optional file store shares a journal
among same-host processes on a local POSIX filesystem. Applications supply a
defensible upper bound and an actual-cost resolver. Missing usage keeps a hold
outstanding for later reconciliation.
"""

from __future__ import annotations

import asyncio
import base64
import inspect
import os
import re
import time
from collections.abc import Awaitable, Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from threading import RLock
from typing import Any, Protocol, TypeVar

from ...context import InterceptorContext
from ...exceptions import BudgetExceededError
from ...request import GavioRequest
from ...response import GavioResponse
from ..chain import Executor
from ..executor import ExecutorPolicy

_SCALE = 10**12
_DISPATCH_COUNT = "gavio:provider-dispatch-count"
_SEQUENCE_PREFIX = "strict-budget:sequence:"
_USD_RE = re.compile(r"^(?:0|[1-9][0-9]*)(?:\.[0-9]{1,12})?$")


@dataclass(frozen=True)
class StrictBudgetLimit:
    scope: str
    cap_usd: str


@dataclass(frozen=True)
class StrictBudgetAdmission:
    limits: tuple[StrictBudgetLimit, ...]
    request_upper_bound_usd: str


@dataclass(frozen=True)
class StrictBudgetReservationRecord:
    reservation_id: str
    status: str
    request_upper_bound_usd: str
    actual_usd: str | None
    scopes: tuple[StrictBudgetLimit, ...]
    reason: str | None


@dataclass(frozen=True)
class StrictBudgetTotals:
    settled_usd: str
    reserved_usd: str


@dataclass(frozen=True)
class StrictBudgetReserveResult:
    accepted: bool
    reason: str
    scope: str | None = None


@dataclass(frozen=True)
class StrictBudgetSettlementResult:
    status: str
    request_upper_bound_usd: str
    actual_usd: str
    overage_usd: str
    replayed: bool


class StrictBudgetStore(Protocol):
    def reserve(
        self, reservation_id: str, limits: Sequence[StrictBudgetLimit], request_upper_bound_usd: str
    ) -> StrictBudgetReserveResult | Awaitable[StrictBudgetReserveResult]: ...

    def release(self, reservation_id: str) -> bool | Awaitable[bool]: ...

    def settle(
        self, reservation_id: str, actual_usd: str
    ) -> StrictBudgetSettlementResult | Awaitable[StrictBudgetSettlementResult]: ...

    def totals(self, scope: str) -> StrictBudgetTotals | Awaitable[StrictBudgetTotals]: ...

    def reservation(
        self, reservation_id: str
    ) -> StrictBudgetReservationRecord | None | Awaitable[StrictBudgetReservationRecord | None]: ...


class InMemoryStrictBudgetStore:
    """Atomic within one process. State is intentionally non-durable."""

    def __init__(self) -> None:
        self._records: dict[str, StrictBudgetReservationRecord] = {}
        self._settled: dict[str, int] = {}
        self._reserved: dict[str, int] = {}
        self._lock = RLock()

    def reserve(
        self, reservation_id: str, limits: Sequence[StrictBudgetLimit], request_upper_bound_usd: str
    ) -> StrictBudgetReserveResult:
        with self._lock:
            if reservation_id in self._records:
                return StrictBudgetReserveResult(False, "reservation_id_reused")
            upper_bound = _parse_usd(request_upper_bound_usd, "requestUpperBoundUsd")
            normalized = _normalize_limits(limits)
            for limit in normalized:
                current = self._settled.get(limit.scope, 0)
                reserved = self._reserved_for(limit.scope)
                if current + reserved + upper_bound > _parse_usd(limit.cap_usd, "capUsd"):
                    self._records[reservation_id] = StrictBudgetReservationRecord(
                        reservation_id,
                        "denied",
                        _format_usd(upper_bound),
                        None,
                        normalized,
                        "cap_exceeded",
                    )
                    return StrictBudgetReserveResult(False, "cap_exceeded", limit.scope)
            self._records[reservation_id] = StrictBudgetReservationRecord(
                reservation_id, "reserved", _format_usd(upper_bound), None, normalized, None
            )
            for limit in normalized:
                self._reserved[limit.scope] = self._reserved.get(limit.scope, 0) + upper_bound
            return StrictBudgetReserveResult(True, "reserved")

    def release(self, reservation_id: str) -> bool:
        with self._lock:
            record = self._records.get(reservation_id)
            if record is None:
                return False
            if record.status == "released":
                return True
            if record.status != "reserved":
                return False
            self._remove_hold(record)
            self._records[reservation_id] = replace(
                record, status="released", reason="no-provider-dispatch"
            )
            return True

    def settle(self, reservation_id: str, actual_usd: str) -> StrictBudgetSettlementResult:
        with self._lock:
            record = self._records.get(reservation_id)
            if record is None:
                raise ValueError(f"unknown strict budget reservation {reservation_id}")
            actual = _parse_usd(actual_usd, "actualUsd")
            upper_bound = _parse_usd(record.request_upper_bound_usd, "requestUpperBoundUsd")
            if record.status in ("settled", "breached"):
                if record.actual_usd != _format_usd(actual):
                    raise ValueError(f"conflicting settlement for reservation {reservation_id}")
                return StrictBudgetSettlementResult(
                    record.status,
                    record.request_upper_bound_usd,
                    _format_usd(actual),
                    _format_usd(max(actual - upper_bound, 0)),
                    True,
                )
            if record.status != "reserved":
                raise ValueError(
                    f"reservation {reservation_id} is {record.status} and cannot settle"
                )
            self._remove_hold(record)
            for limit in record.scopes:
                self._settled[limit.scope] = self._settled.get(limit.scope, 0) + actual
            breached = actual > upper_bound
            status = "breached" if breached else "settled"
            self._records[reservation_id] = replace(
                record,
                status=status,
                actual_usd=_format_usd(actual),
                reason="actual-exceeded-reservation" if breached else None,
            )
            return StrictBudgetSettlementResult(
                status,
                record.request_upper_bound_usd,
                _format_usd(actual),
                _format_usd(max(actual - upper_bound, 0)),
                False,
            )

    def totals(self, scope: str) -> StrictBudgetTotals:
        with self._lock:
            return StrictBudgetTotals(
                _format_usd(self._settled.get(scope, 0)), _format_usd(self._reserved_for(scope))
            )

    def reservation(self, reservation_id: str) -> StrictBudgetReservationRecord | None:
        with self._lock:
            return self._records.get(reservation_id)

    def _reserved_for(self, scope: str) -> int:
        return self._reserved.get(scope, 0)

    def _remove_hold(self, record: StrictBudgetReservationRecord) -> None:
        upper_bound = _parse_usd(record.request_upper_bound_usd, "requestUpperBoundUsd")
        for limit in record.scopes:
            remaining = self._reserved.get(limit.scope, 0) - upper_bound
            if remaining < 0:
                raise RuntimeError(f"strict budget reservation hold underflow for {limit.scope}")
            if remaining == 0:
                self._reserved.pop(limit.scope, None)
            else:
                self._reserved[limit.scope] = remaining


_JOURNAL_MAGIC = "GAVIO-STRICT-BUDGET"
_JOURNAL_VERSION = "1"
_DEFAULT_LOCK_TIMEOUT_SECONDS = 5.0
_T = TypeVar("_T")


async def _maybe_await(value: _T | Awaitable[_T]) -> _T:
    if inspect.isawaitable(value):
        return await value
    return value


class FileStrictBudgetStore:
    """Restart-safe store shared by SDKs using one same-host local journal path.

    The atomic directory lock is intended for a local POSIX filesystem. A stale
    lock fails closed and must only be removed after confirming its owner exited.
    """

    def __init__(
        self, file_path: str | Path, *, lock_timeout_seconds: float = _DEFAULT_LOCK_TIMEOUT_SECONDS
    ) -> None:
        if not str(file_path).strip():
            raise ValueError("file_path must be a non-empty path")
        if lock_timeout_seconds <= 0:
            raise ValueError("lock_timeout_seconds must be positive")
        self.file_path = Path(file_path).expanduser().resolve()
        self._lock_path = Path(f"{self.file_path}.lock")
        self._lock_timeout_seconds = lock_timeout_seconds

    def reserve(
        self, reservation_id: str, limits: Sequence[StrictBudgetLimit], request_upper_bound_usd: str
    ) -> StrictBudgetReserveResult:
        def reserve_in_store(store: InMemoryStrictBudgetStore) -> StrictBudgetReserveResult:
            before = store.reservation(reservation_id)
            result = store.reserve(reservation_id, limits, request_upper_bound_usd)
            after = store.reservation(reservation_id)
            if before is None and after is not None:
                self._append(after)
            return result

        return self._with_store(reserve_in_store)

    def release(self, reservation_id: str) -> bool:
        def release_in_store(store: InMemoryStrictBudgetStore) -> bool:
            before = store.reservation(reservation_id)
            released = store.release(reservation_id)
            after = store.reservation(reservation_id)
            if (
                before is not None
                and before.status == "reserved"
                and after is not None
                and after.status == "released"
            ):
                self._append(after)
            return released

        return self._with_store(release_in_store)

    def settle(self, reservation_id: str, actual_usd: str) -> StrictBudgetSettlementResult:
        def settle_in_store(store: InMemoryStrictBudgetStore) -> StrictBudgetSettlementResult:
            result = store.settle(reservation_id, actual_usd)
            if not result.replayed:
                record = store.reservation(reservation_id)
                if record is None:
                    raise RuntimeError(f"settled reservation {reservation_id} disappeared")
                self._append(record)
            return result

        return self._with_store(settle_in_store)

    def totals(self, scope: str) -> StrictBudgetTotals:
        return self._with_store(lambda store: store.totals(scope))

    def reservation(self, reservation_id: str) -> StrictBudgetReservationRecord | None:
        return self._with_store(lambda store: store.reservation(reservation_id))

    def _with_store(self, operation: Callable[[InMemoryStrictBudgetStore], _T]) -> _T:
        with self._lock():
            store = _restore_store(self._read_records())
            return operation(store)

    @contextmanager
    def _lock(self) -> Iterator[None]:
        deadline = time.monotonic() + self._lock_timeout_seconds
        while True:
            try:
                os.mkdir(self._lock_path, 0o700)
                break
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        f"strict budget journal lock timed out at {self._lock_path}; "
                        "verify no owner is active before removing a stale lock"
                    ) from None
                time.sleep(0.01)
        try:
            yield
        finally:
            os.rmdir(self._lock_path)

    def _read_records(self) -> list[StrictBudgetReservationRecord]:
        try:
            data = self.file_path.read_bytes()
        except FileNotFoundError:
            return []
        if not data:
            return []
        last_newline = data.rfind(b"\n")
        if last_newline != len(data) - 1:
            descriptor = os.open(self.file_path, os.O_RDWR)
            try:
                os.ftruncate(descriptor, last_newline + 1)
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            data = data[: last_newline + 1]
        lines = data.decode("utf-8").split("\n")[:-1]
        return [_decode_record(line, number) for number, line in enumerate(lines, start=1)]

    def _append(self, record: StrictBudgetReservationRecord) -> None:
        encoded = (_encode_record(record) + "\n").encode("utf-8")
        descriptor = os.open(self.file_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            offset = 0
            while offset < len(encoded):
                written = os.write(descriptor, encoded[offset:])
                if written <= 0:
                    raise OSError("strict budget journal append made no progress")
                offset += written
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def _restore_store(records: Sequence[StrictBudgetReservationRecord]) -> InMemoryStrictBudgetStore:
    store = InMemoryStrictBudgetStore()
    for record in records:
        before = store.reservation(record.reservation_id)
        if before is None:
            if record.status not in ("reserved", "denied"):
                raise ValueError(
                    f"invalid first journal state {record.status} for {record.reservation_id}"
                )
            result = store.reserve(
                record.reservation_id, record.scopes, record.request_upper_bound_usd
            )
            restored = store.reservation(record.reservation_id)
            if (
                restored != record
                or (record.status == "reserved" and not result.accepted)
                or (
                    record.status == "denied"
                    and (result.accepted or result.reason != "cap_exceeded")
                )
            ):
                raise ValueError(
                    f"strict budget journal admission replay failed for {record.reservation_id}"
                )
            continue
        if (
            before.status != "reserved"
            or before.request_upper_bound_usd != record.request_upper_bound_usd
            or before.scopes != record.scopes
        ):
            raise ValueError(
                f"invalid strict budget journal transition for {record.reservation_id}"
            )
        if record.status == "released":
            store.release(record.reservation_id)
        elif record.status in ("settled", "breached") and record.actual_usd is not None:
            store.settle(record.reservation_id, record.actual_usd)
        else:
            raise ValueError(
                "invalid strict budget journal transition "
                f"{record.status} for {record.reservation_id}"
            )
        if store.reservation(record.reservation_id) != record:
            raise ValueError(f"strict budget journal replay differs for {record.reservation_id}")
    return store


class _SyncPostgresStrictBudgetStore:
    """Synchronous PostgreSQL implementation used by the async public adapter.

    The application owns the pool lifecycle. Store operations are run off the
    caller's event loop by :class:`PostgresStrictBudgetStore`.
    """

    def __init__(self, pool: Any) -> None:
        if pool is None or not callable(getattr(pool, "connection", None)):
            raise TypeError("pool must provide connection()")
        self._pool = pool

    def reserve(
        self, reservation_id: str, limits: Sequence[StrictBudgetLimit], request_upper_bound_usd: str
    ) -> StrictBudgetReserveResult:
        upper_units = _parse_usd(request_upper_bound_usd, "requestUpperBoundUsd")
        normalized = _normalize_limits(limits)
        with self._transaction() as connection:
            inserted = self._fetchone(
                connection,
                """INSERT INTO gavio_strict_budget_reservations
                       (reservation_id, status, request_upper_bound_units, actual_units, reason)
                   VALUES (%s, 'reserved', %s::numeric, NULL, NULL)
                   ON CONFLICT (reservation_id) DO NOTHING
                   RETURNING reservation_id""",
                (reservation_id, str(upper_units)),
            )
            if inserted is None:
                return StrictBudgetReserveResult(False, "reservation_id_reused")

            totals = self._lock_totals(connection, tuple(limit.scope for limit in normalized))
            for limit in normalized:
                settled, reserved = totals[limit.scope]
                if settled + reserved + upper_units > _parse_usd(limit.cap_usd, "capUsd"):
                    self._insert_scopes(connection, reservation_id, normalized)
                    self._execute(
                        connection,
                        """UPDATE gavio_strict_budget_reservations
                           SET status = 'denied', reason = 'cap_exceeded'
                           WHERE reservation_id = %s""",
                        (reservation_id,),
                    )
                    return StrictBudgetReserveResult(False, "cap_exceeded", limit.scope)

            for limit in normalized:
                self._execute(
                    connection,
                    """UPDATE gavio_strict_budget_totals
                       SET reserved_units = reserved_units + %s::numeric WHERE scope = %s""",
                    (str(upper_units), limit.scope),
                )
            self._insert_scopes(connection, reservation_id, normalized)
            return StrictBudgetReserveResult(True, "reserved")

    def release(self, reservation_id: str) -> bool:
        with self._transaction() as connection:
            row = self._fetchone(
                connection,
                """SELECT status, request_upper_bound_units::text
                   FROM gavio_strict_budget_reservations
                   WHERE reservation_id = %s FOR UPDATE""",
                (reservation_id,),
            )
            if row is None:
                return False
            status, upper_text = row
            if status == "released":
                return True
            if status != "reserved":
                return False
            upper_units = int(upper_text)
            scopes = self._read_scopes(connection, reservation_id)
            self._lock_totals(connection, tuple(limit.scope for limit in scopes))
            for limit in scopes:
                updated = self._fetchone(
                    connection,
                    """UPDATE gavio_strict_budget_totals
                       SET reserved_units = reserved_units - %s::numeric
                       WHERE scope = %s AND reserved_units >= %s::numeric
                       RETURNING scope""",
                    (str(upper_units), limit.scope, str(upper_units)),
                )
                if updated is None:
                    raise RuntimeError(
                        f"strict budget reservation hold underflow for {limit.scope}"
                    )
            self._execute(
                connection,
                """UPDATE gavio_strict_budget_reservations
                   SET status = 'released', reason = 'no-provider-dispatch'
                   WHERE reservation_id = %s""",
                (reservation_id,),
            )
            return True

    def settle(self, reservation_id: str, actual_usd: str) -> StrictBudgetSettlementResult:
        actual_units = _parse_usd(actual_usd, "actualUsd")
        with self._transaction() as connection:
            row = self._fetchone(
                connection,
                """SELECT status, request_upper_bound_units::text, actual_units::text
                   FROM gavio_strict_budget_reservations
                   WHERE reservation_id = %s FOR UPDATE""",
                (reservation_id,),
            )
            if row is None:
                raise ValueError(f"unknown strict budget reservation {reservation_id}")
            status, upper_text, actual_text = row
            upper_units = int(upper_text)
            if status in ("settled", "breached"):
                if actual_text is None or int(actual_text) != actual_units:
                    raise ValueError(f"conflicting settlement for reservation {reservation_id}")
                return self._settlement(status, upper_units, actual_units, True)
            if status != "reserved":
                raise ValueError(
                    f"reservation {reservation_id} is {status} and cannot settle"
                )

            scopes = self._read_scopes(connection, reservation_id)
            self._lock_totals(connection, tuple(limit.scope for limit in scopes))
            for limit in scopes:
                updated = self._fetchone(
                    connection,
                    """UPDATE gavio_strict_budget_totals
                       SET reserved_units = reserved_units - %s::numeric,
                           settled_units = settled_units + %s::numeric
                       WHERE scope = %s AND reserved_units >= %s::numeric
                       RETURNING scope""",
                    (str(upper_units), str(actual_units), limit.scope, str(upper_units)),
                )
                if updated is None:
                    raise RuntimeError(
                        f"strict budget reservation hold underflow for {limit.scope}"
                    )
            status = "breached" if actual_units > upper_units else "settled"
            reason = "actual-exceeded-reservation" if status == "breached" else None
            self._execute(
                connection,
                """UPDATE gavio_strict_budget_reservations
                   SET status = %s, actual_units = %s::numeric, reason = %s
                   WHERE reservation_id = %s""",
                (status, str(actual_units), reason, reservation_id),
            )
            return self._settlement(status, upper_units, actual_units, False)

    def totals(self, scope: str) -> StrictBudgetTotals:
        with self._connection() as connection:
            row = self._fetchone(
                connection,
                """SELECT settled_units::text, reserved_units::text
                   FROM gavio_strict_budget_totals WHERE scope = %s""",
                (scope,),
            )
        if row is None:
            return StrictBudgetTotals(_format_usd(0), _format_usd(0))
        return StrictBudgetTotals(_format_usd(int(row[0])), _format_usd(int(row[1])))

    def reservation(self, reservation_id: str) -> StrictBudgetReservationRecord | None:
        with self._connection() as connection:
            row = self._fetchone(
                connection,
                """SELECT status, request_upper_bound_units::text,
                          actual_units::text, reason
                   FROM gavio_strict_budget_reservations WHERE reservation_id = %s""",
                (reservation_id,),
            )
            if row is None:
                return None
            scopes = self._read_scopes(connection, reservation_id)
        status, upper_text, actual_text, reason = row
        return StrictBudgetReservationRecord(
            reservation_id,
            str(status),
            _format_usd(int(upper_text)),
            None if actual_text is None else _format_usd(int(actual_text)),
            tuple(scopes),
            reason,
        )

    @contextmanager
    def _connection(self) -> Iterator[Any]:
        with self._pool.connection() as connection:
            yield connection

    @contextmanager
    def _transaction(self) -> Iterator[Any]:
        with self._connection() as connection:
            with connection.transaction():
                yield connection

    @classmethod
    def _fetchone(cls, connection: Any, query: str, parameters: tuple[Any, ...]) -> Any:
        with connection.cursor() as cursor:
            cursor.execute(query, parameters)
            return cursor.fetchone()

    @classmethod
    def _execute(cls, connection: Any, query: str, parameters: tuple[Any, ...]) -> None:
        with connection.cursor() as cursor:
            cursor.execute(query, parameters)

    def _lock_totals(
        self, connection: Any, scopes: Sequence[str]
    ) -> dict[str, tuple[int, int]]:
        totals: dict[str, tuple[int, int]] = {}
        for scope in sorted(set(scopes)):
            self._execute(
                connection,
                """INSERT INTO gavio_strict_budget_totals
                       (scope, settled_units, reserved_units)
                   VALUES (%s, 0, 0) ON CONFLICT (scope) DO NOTHING""",
                (scope,),
            )
            row = self._fetchone(
                connection,
                """SELECT settled_units::text, reserved_units::text
                   FROM gavio_strict_budget_totals WHERE scope = %s FOR UPDATE""",
                (scope,),
            )
            if row is None:
                raise RuntimeError(f"could not lock strict budget totals for {scope}")
            totals[scope] = (int(row[0]), int(row[1]))
        return totals

    @classmethod
    def _insert_scopes(
        cls, connection: Any, reservation_id: str, limits: Sequence[StrictBudgetLimit]
    ) -> None:
        for ordinal, limit in enumerate(limits):
            cls._execute(
                connection,
                """INSERT INTO gavio_strict_budget_reservation_scopes
                       (reservation_id, scope, cap_units, ordinal)
                   VALUES (%s, %s, %s::numeric, %s)""",
                (reservation_id, limit.scope, str(_parse_usd(limit.cap_usd, "capUsd")), ordinal),
            )

    @classmethod
    def _read_scopes(cls, connection: Any, reservation_id: str) -> list[StrictBudgetLimit]:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT scope, cap_units::text
                   FROM gavio_strict_budget_reservation_scopes
                   WHERE reservation_id = %s ORDER BY ordinal""",
                (reservation_id,),
            )
            return [
                StrictBudgetLimit(str(scope), _format_usd(int(cap_units)))
                for scope, cap_units in cursor.fetchall()
            ]

    @staticmethod
    def _settlement(
        status: str, upper_units: int, actual_units: int, replayed: bool
    ) -> StrictBudgetSettlementResult:
        return StrictBudgetSettlementResult(
            status,
            _format_usd(upper_units),
            _format_usd(actual_units),
            _format_usd(max(actual_units - upper_units, 0)),
            replayed,
        )


class PostgresStrictBudgetStore:
    """Async-safe shared PostgreSQL store using an injected psycopg pool.

    Install ``gavio[postgres]`` for psycopg 3 and psycopg_pool, apply the
    repository migration first, and pass an open synchronous ConnectionPool.
    Database operations run in worker threads so network waits do not block the
    SDK's asyncio loop. The application owns the pool lifecycle.
    """

    def __init__(self, pool: Any) -> None:
        self._store = _SyncPostgresStrictBudgetStore(pool)

    async def reserve(
        self, reservation_id: str, limits: Sequence[StrictBudgetLimit], request_upper_bound_usd: str
    ) -> StrictBudgetReserveResult:
        return await asyncio.to_thread(
            self._store.reserve, reservation_id, limits, request_upper_bound_usd
        )

    async def release(self, reservation_id: str) -> bool:
        return await asyncio.to_thread(self._store.release, reservation_id)

    async def settle(self, reservation_id: str, actual_usd: str) -> StrictBudgetSettlementResult:
        return await asyncio.to_thread(self._store.settle, reservation_id, actual_usd)

    async def totals(self, scope: str) -> StrictBudgetTotals:
        return await asyncio.to_thread(self._store.totals, scope)

    async def reservation(self, reservation_id: str) -> StrictBudgetReservationRecord | None:
        return await asyncio.to_thread(self._store.reservation, reservation_id)


def _encode_record(record: StrictBudgetReservationRecord) -> str:
    fields = [
        _JOURNAL_MAGIC,
        _JOURNAL_VERSION,
        record.status,
        _encode_text(record.reservation_id),
        record.request_upper_bound_usd,
        record.actual_usd if record.actual_usd is not None else "-",
        _encode_text(record.reason) if record.reason is not None else "-",
        str(len(record.scopes)),
    ]
    for scope in record.scopes:
        fields.extend((_encode_text(scope.scope), scope.cap_usd))
    return "\t".join(fields)


def _decode_record(line: str, line_number: int) -> StrictBudgetReservationRecord:
    fields = line.split("\t")
    try:
        count = int(fields[7])
    except (IndexError, ValueError) as error:
        raise ValueError(f"invalid strict budget journal record at line {line_number}") from error
    if (
        len(fields) != 8 + count * 2
        or fields[0] != _JOURNAL_MAGIC
        or fields[1] != _JOURNAL_VERSION
        or count < 0
    ):
        raise ValueError(f"invalid strict budget journal record at line {line_number}")
    status = fields[2]
    if status not in ("reserved", "settled", "breached", "released", "denied"):
        raise ValueError(f"invalid strict budget journal status at line {line_number}")
    upper = fields[4]
    _validate_journal_usd(upper, line_number)
    actual = None if fields[5] == "-" else fields[5]
    if actual is not None:
        _validate_journal_usd(actual, line_number)
    scopes = []
    for index in range(count):
        scope = _decode_text(fields[8 + index * 2], line_number)
        cap = fields[9 + index * 2]
        _validate_journal_usd(cap, line_number)
        scopes.append(StrictBudgetLimit(scope, cap))
    return StrictBudgetReservationRecord(
        _decode_text(fields[3], line_number),
        status,
        upper,
        actual,
        tuple(scopes),
        None if fields[6] == "-" else _decode_text(fields[6], line_number),
    )


def _encode_text(value: str) -> str:
    return base64.urlsafe_b64encode(value.encode("utf-8")).decode("ascii").rstrip("=")


def _decode_text(value: str, line_number: int) -> str:
    try:
        decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode("utf-8")
        if _encode_text(decoded) != value:
            raise ValueError("non-canonical base64url")
        return decoded
    except (UnicodeDecodeError, ValueError) as error:
        raise ValueError(
            f"invalid encoded text at strict budget journal line {line_number}"
        ) from error


def _validate_journal_usd(value: str, line_number: int) -> None:
    if not _USD_RE.fullmatch(value):
        raise ValueError(f"invalid USD amount at strict budget journal line {line_number}")


AdmissionResolver = Callable[[GavioRequest, InterceptorContext], StrictBudgetAdmission]
ActualUsdResolver = Callable[[GavioRequest, GavioResponse], str | None]


class StrictBudgetPolicy(ExecutorPolicy):
    """Reserve per attempt after routing. Registering order is normalized by Gateway."""

    name = "strict_budget_reservation"
    strict_reservation_innermost = True
    dry_run_safe = True

    def __init__(
        self,
        policy_id: str,
        *,
        resolve_admission: AdmissionResolver,
        resolve_actual_usd: ActualUsdResolver,
        store: StrictBudgetStore | None = None,
    ) -> None:
        if not policy_id.strip():
            raise ValueError("policy_id must be non-empty")
        self.policy_id = policy_id
        self.resolve_admission = resolve_admission
        self.resolve_actual_usd = resolve_actual_usd
        self.store = store or InMemoryStrictBudgetStore()

    async def around(
        self, request: GavioRequest, ctx: InterceptorContext, call_next: Executor
    ) -> GavioResponse:
        try:
            admission = self.resolve_admission(request, ctx)
            _validate_admission(admission)
        except Exception as error:
            reason = str(error)
            self._record(ctx, {"status": "blocked", "reason": reason})
            raise BudgetExceededError(f"strict budget admission unavailable: {reason}") from error

        sequence_key = f"{_SEQUENCE_PREFIX}{self.policy_id}"
        attempt = int(ctx.state.get(sequence_key, 0)) + 1
        ctx.state[sequence_key] = attempt
        reservation_id = f"{self.policy_id}:{ctx.trace_id}:{attempt}"
        try:
            result = await _maybe_await(
                self.store.reserve(
                    reservation_id, admission.limits, admission.request_upper_bound_usd
                )
            )
        except Exception as error:
            reason = str(error)
            self._record(
                ctx,
                {
                    "reservationId": reservation_id,
                    "status": "blocked",
                    "reason": f"reservation-store-unavailable: {reason}",
                },
            )
            raise BudgetExceededError(
                f"strict budget reservation store unavailable: {reason}"
            ) from error
        if not result.accepted:
            details = {
                "reservationId": reservation_id,
                "status": "blocked",
                "reason": result.reason,
                "scope": result.scope,
            }
            self._record(ctx, details)
            scope = result.scope or "reservation"
            raise BudgetExceededError(
                f"strict budget admission blocked for {scope}: {result.reason}"
            )

        dispatch_before = int(ctx.state.get(_DISPATCH_COUNT, 0))
        try:
            response = await call_next(request)
            dispatched = int(ctx.state.get(_DISPATCH_COUNT, 0)) > dispatch_before
            if not dispatched:
                try:
                    await _maybe_await(self.store.release(reservation_id))
                    self._record(
                        ctx,
                        {
                            "reservationId": reservation_id,
                            "status": "released",
                            "reason": "no-provider-dispatch",
                        },
                    )
                except Exception as error:
                    self._record(
                        ctx,
                        {
                            "reservationId": reservation_id,
                            "status": "pending",
                            "reason": f"reservation-release-store-unavailable: {error}",
                        },
                    )
                return response
            try:
                actual = self.resolve_actual_usd(request, response)
                if actual is not None:
                    _parse_usd(actual, "actualUsd")
            except Exception as error:
                self._record(
                    ctx,
                    {
                        "reservationId": reservation_id,
                        "status": "pending",
                        "reason": f"settlement-assessment-failed: {error}",
                    },
                )
                return response
            if actual is None:
                self._record(
                    ctx,
                    {
                        "reservationId": reservation_id,
                        "status": "pending",
                        "reason": "actual-usage-unavailable",
                    },
                )
                return response
            try:
                settlement = await _maybe_await(self.store.settle(reservation_id, actual))
            except Exception as error:
                self._record(
                    ctx,
                    {
                        "reservationId": reservation_id,
                        "status": "pending",
                        "reason": f"settlement-store-unavailable: {error}",
                    },
                )
                return response
            self._record(
                ctx,
                {
                    "reservationId": reservation_id,
                    "status": settlement.status,
                    "requestUpperBoundUsd": settlement.request_upper_bound_usd,
                    "actualUsd": settlement.actual_usd,
                    "overageUsd": settlement.overage_usd,
                    "replayed": settlement.replayed,
                },
            )
            return response
        except BaseException:
            dispatched = int(ctx.state.get(_DISPATCH_COUNT, 0)) > dispatch_before
            if not dispatched:
                try:
                    await _maybe_await(self.store.release(reservation_id))
                    self._record(
                        ctx,
                        {
                            "reservationId": reservation_id,
                            "status": "released",
                            "reason": "provider-not-dispatched",
                        },
                    )
                except Exception as release_error:
                    self._record(
                        ctx,
                        {
                            "reservationId": reservation_id,
                            "status": "pending",
                            "reason": f"reservation-release-store-unavailable: {release_error}",
                        },
                    )
            else:
                self._record(
                    ctx,
                    {
                        "reservationId": reservation_id,
                        "status": "pending",
                        "reason": "provider-outcome-unknown",
                    },
                )
            raise

    def _record(self, ctx: InterceptorContext, details: dict[str, Any]) -> None:
        event = {"kind": "strict_budget", "policyId": self.policy_id, **details}
        ctx.inspect("strict_budget_decision", event)
        ctx.record_governance_event(event)


def _validate_admission(admission: StrictBudgetAdmission) -> None:
    if not isinstance(admission, StrictBudgetAdmission):
        raise TypeError("resolve_admission must return StrictBudgetAdmission")
    _parse_usd(admission.request_upper_bound_usd, "requestUpperBoundUsd")
    _normalize_limits(admission.limits)


def _normalize_limits(limits: Sequence[StrictBudgetLimit]) -> tuple[StrictBudgetLimit, ...]:
    if not isinstance(limits, Sequence) or isinstance(limits, (str, bytes)) or not limits:
        raise TypeError("at least one strict budget limit is required")
    seen: set[str] = set()
    normalized: list[StrictBudgetLimit] = []
    for item in limits:
        if not isinstance(item, StrictBudgetLimit) or not item.scope.strip():
            raise TypeError("each limit requires a non-empty scope")
        scope = item.scope.strip()
        if scope in seen:
            raise TypeError(f"duplicate strict budget scope {scope}")
        seen.add(scope)
        normalized.append(StrictBudgetLimit(scope, _format_usd(_parse_usd(item.cap_usd, "capUsd"))))
    return tuple(normalized)


def _parse_usd(value: str, label: str) -> int:
    if not isinstance(value, str) or not _USD_RE.fullmatch(value):
        raise TypeError(f"{label} must be a non-negative USD decimal string with at most 12 places")
    whole, _, fraction = value.partition(".")
    return int(whole) * _SCALE + int((fraction + "0" * 12)[:12] or "0")


def _format_usd(value: int) -> str:
    return f"{value // _SCALE}.{value % _SCALE:012d}"
