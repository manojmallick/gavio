"""Offline same-host strict-budget journal demonstration."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

from gavio.interceptors.governance import FileStrictBudgetStore, StrictBudgetLimit

LIMITS = (
    StrictBudgetLimit("tenant:shared-demo", "1.00"),
    StrictBudgetLimit("feature:shared-demo", "1.00"),
    StrictBudgetLimit("task:shared-demo", "1.00"),
)


def reserve(file_path: Path, reservation_id: str) -> str:
    result = FileStrictBudgetStore(file_path).reserve(reservation_id, LIMITS, "0.30")
    if not result.accepted:
        raise RuntimeError(f"reservation was not admitted: {result.reason}")
    return FileStrictBudgetStore(file_path).totals("tenant:shared-demo").reserved_usd


def settle(file_path: Path, reservation_id: str) -> tuple[str, str]:
    store = FileStrictBudgetStore(file_path)
    record = store.reservation(reservation_id)
    if record is None or record.status != "reserved":
        raise RuntimeError(f"reservation {reservation_id} is not outstanding")
    result = store.settle(reservation_id, "0.20")
    if result.status != "settled":
        raise RuntimeError(f"unexpected settlement status {result.status}")
    totals = FileStrictBudgetStore(file_path).totals("tenant:shared-demo")
    return totals.settled_usd, totals.reserved_usd


def wait_for_gate(gate_path: Path, ready_path: Path) -> None:
    ready_path.touch()
    deadline = time.monotonic() + 10
    while not gate_path.exists():
        if time.monotonic() >= deadline:
            raise TimeoutError("timed out waiting for the local test schedule")
        time.sleep(0.005)


def run_batch(directory: Path, worker_id: str) -> None:
    schedule_count = int(os.environ.get("GAVIO_DEMO_BATCH_SCHEDULES", "0"))
    if schedule_count < 1:
        raise ValueError("GAVIO_DEMO_BATCH_SCHEDULES must be a positive integer")
    for schedule in range(schedule_count):
        gate = directory / f"schedule-{schedule}.gate"
        wait_for_gate(gate, Path(f"{gate}.ready-{os.getpid()}"))
        limits = (
            StrictBudgetLimit(f"tenant:shared-demo|{schedule}", "1.00"),
            StrictBudgetLimit(f"feature:shared-demo|{schedule}", "1.00"),
            StrictBudgetLimit(f"task:shared-demo|{schedule}", "1.00"),
        )
        result = FileStrictBudgetStore(directory / f"schedule-{schedule}.journal").reserve(
            f"{worker_id}-{schedule}", limits, "0.30"
        )
        Path(f"{gate}.done-{os.getpid()}").touch()
        outcome = "accepted" if result.accepted else f"blocked ({result.reason})"
        print(f"schedule-{schedule}: Admission: {outcome}")


def main(args: list[str]) -> None:
    start_gate = os.environ.get("GAVIO_DEMO_START_GATE")
    if start_gate:
        Path(f"{start_gate}.ready-{os.getpid()}").touch()
        deadline = time.monotonic() + 10
        while not Path(start_gate).exists():
            if time.monotonic() >= deadline:
                raise TimeoutError("timed out waiting for the local test start gate")
            time.sleep(0.01)
    if len(args) == 3:
        file_path = Path(args[0]).expanduser().resolve()
        reservation_id, phase = args[1:]
        if phase == "batch":
            run_batch(file_path, reservation_id)
        elif phase == "reserve":
            print(
                f"Reserved USD {reserve(file_path, reservation_id)} for {reservation_id}"
            )
        elif phase == "try-reserve":
            result = FileStrictBudgetStore(file_path).reserve(
                reservation_id, LIMITS, "0.30"
            )
            outcome = "accepted" if result.accepted else f"blocked ({result.reason})"
            print(f"Admission: {outcome}")
        elif phase == "settle":
            settled, _reserved = settle(file_path, reservation_id)
            print(f"Settled USD {settled} for {reservation_id}")
        elif phase == "status":
            store = FileStrictBudgetStore(file_path)
            record = store.reservation(reservation_id)
            if record is None:
                raise RuntimeError(f"reservation {reservation_id} was not found")
            totals = store.totals("tenant:shared-demo")
            print(f"Journal status: {record.status}")
            print(
                f"Settled USD {totals.settled_usd}, reserved USD {totals.reserved_usd}"
            )
        else:
            raise ValueError("phase must be reserve, try-reserve, settle, or status")
        return
    if args:
        raise ValueError("usage: script [journal-path reservation-id reserve|settle]")

    directory = Path(tempfile.mkdtemp(prefix="gavio-budget-journal-"))
    try:
        path = directory / "budget.journal"
        held = reserve(path, "shared-demo-1")
        print(f"Reopened journal hold: USD {held}")
        settled, reserved = settle(path, "shared-demo-1")
        print(f"Reopened journal settlement: USD {settled}")
        print(f"Reopened journal remaining hold: USD {reserved}")
        print(
            "Guarantee scope: shared SDK file format, same-host local POSIX filesystem, synthetic amounts"
        )
    finally:
        shutil.rmtree(directory, ignore_errors=True)


if __name__ == "__main__":
    main(sys.argv[1:])
