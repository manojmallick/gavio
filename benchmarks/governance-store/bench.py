"""Measure in-memory and same-host journal reservation round trips."""

from __future__ import annotations

import argparse
import json
import random
import statistics
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

from gavio.interceptors.governance import (
    FileStrictBudgetStore,
    InMemoryStrictBudgetStore,
    StrictBudgetLimit,
)


def percentile(samples: list[float], quantile: float) -> float:
    ordered = sorted(samples)
    index = max(0, min(len(ordered) - 1, int((len(ordered) * quantile + 0.999999999) - 1)))
    return ordered[index]


def measure_pair(store: Any, reservation_id: str) -> tuple[float, bool, str | None]:
    start = time.perf_counter_ns()
    reserve = store.reserve(reservation_id, LIMITS, "0.01")
    settlement = store.settle(reservation_id, "0.005") if reserve.accepted else None
    elapsed_us = (time.perf_counter_ns() - start) / 1_000
    passed = bool(reserve.accepted and settlement is not None and settlement.status == "settled")
    failure = (
        None
        if passed
        else f"reserve={reserve.reason}, settlement={getattr(settlement, 'status', None)}"
    )
    return elapsed_us, passed, failure


LIMITS = (StrictBudgetLimit("tenant:governance-store-bench", "100000.00"),)


def run(args: argparse.Namespace) -> dict[str, Any]:
    if args.warmup < 0 or args.iterations < 1:
        raise ValueError("warmup must be non-negative and iterations must be positive")

    journal = Path(args.journal)
    journal.parent.mkdir(parents=True, exist_ok=True)
    memory = InMemoryStrictBudgetStore()
    durable = FileStrictBudgetStore(journal)
    randomizer = random.Random(args.seed + args.restart * 104729)
    samples = {"in-memory": [], "file-journal": []}
    checks = {"in-memory": 0, "file-journal": 0}
    failures: list[str] = []

    for pair_index in range(args.warmup + args.iterations):
        order = ["in-memory", "file-journal"]
        if randomizer.getrandbits(1):
            order.reverse()
        for variant in order:
            store = memory if variant == "in-memory" else durable
            elapsed_us, passed, failure = measure_pair(
                store, f"{variant}-{args.restart}-{pair_index}"
            )
            if not passed:
                failures.append(f"{variant} pair {pair_index}: {failure}")
                continue
            checks[variant] += 1
            if pair_index >= args.warmup:
                samples[variant].append(elapsed_us)

    expected_settled = f"{Decimal('0.005') * (args.warmup + args.iterations):.12f}"
    totals = {
        "in-memory": memory.totals(LIMITS[0].scope),
        "file-journal": durable.totals(LIMITS[0].scope),
    }
    for variant, value in totals.items():
        if value.settled_usd != expected_settled or value.reserved_usd != "0.000000000000":
            failures.append(
                f"{variant} totals mismatch: settled={value.settled_usd}, "
                f"reserved={value.reserved_usd}"
            )
        if len(samples[variant]) != args.iterations:
            failures.append(
                f"{variant} captured {len(samples[variant])} samples, expected {args.iterations}"
            )

    variants = []
    for name in ("in-memory", "file-journal"):
        values = samples[name]
        variants.append(
            {
                "variant": name,
                "samplesUs": values,
                "p50Us": percentile(values, 0.50),
                "p95Us": percentile(values, 0.95),
                "p99Us": percentile(values, 0.99),
                "medianThroughputPairsPerSecond": 1_000_000 / statistics.median(values),
                "checks": {
                    "successfulReservationSettlementPairs": checks[name],
                    "settledUsd": totals[name].settled_usd,
                    "reservedUsd": totals[name].reserved_usd,
                },
            }
        )

    return {
        "schemaVersion": 1,
        "benchmark": "governance-store-round-trip",
        "sdk": "python",
        "restart": args.restart,
        "seed": args.seed,
        "warmup": args.warmup,
        "iterations": args.iterations,
        "workload": {
            "scope": LIMITS[0].scope,
            "capUsd": LIMITS[0].cap_usd,
            "requestUpperBoundUsd": "0.01",
            "actualUsd": "0.005",
            "operation": "reserve plus settle",
            "providerDispatches": 0,
            "orderRandomizedWithinPairedBlocks": True,
            "journalGuarantee": "same-host local POSIX filesystem",
        },
        "variants": variants,
        "pass": not failures,
        "failures": failures,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--journal", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--warmup", type=int, default=100)
    parser.add_argument("--iterations", type=int, default=1_000)
    parser.add_argument("--seed", type=int, default=271828)
    parser.add_argument("--restart", type=int, required=True)
    args = parser.parse_args()
    result = run(args)
    Path(args.out).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if not result["pass"]:
        for failure in result["failures"]:
            print(failure)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
