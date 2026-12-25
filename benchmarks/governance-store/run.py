"""Run paired store benchmarks across the three local SDK implementations."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "benchmarks" / "governance-store"


def command_version(command: list[str]) -> str:
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True)
    return (result.stdout + result.stderr).strip().splitlines()[0]


def workspace_digest() -> tuple[str, str]:
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    digest = hashlib.sha256()
    tracked = subprocess.run(
        ["git", "diff", "--binary", "HEAD"], cwd=ROOT, capture_output=True, check=True
    ).stdout
    digest.update(tracked)
    untracked = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout
    for raw_path in sorted(path for path in untracked.split(b"\0") if path):
        path = ROOT / os.fsdecode(raw_path)
        if path.is_file():
            digest.update(raw_path)
            digest.update(path.read_bytes())
    return revision, digest.hexdigest()


def java_classpath() -> str:
    modules = [
        ROOT / "packages/gavio-java/gavio-core/target/classes",
        ROOT / "packages/gavio-java/gavio-interceptor-governance/target/classes",
    ]
    missing = [str(path) for path in modules if not path.is_dir()]
    if missing:
        raise RuntimeError(
            "Java governance classes are missing. "
            "Build the local modules offline before benchmarking. " + ", ".join(missing)
        )
    return os.pathsep.join(str(path) for path in modules)


def check_local_prerequisites() -> str:
    for command in ("node", "java", "javac"):
        if subprocess.run(["which", command], capture_output=True, text=True).returncode != 0:
            raise RuntimeError(f"required local command is unavailable: {command}")
    js_entry = ROOT / "packages/gavio-js/dist/esm/interceptors/governance/index.js"
    if not js_entry.is_file():
        raise RuntimeError(
            "the local JavaScript dist is missing. "
            "Run the existing package build without installing dependencies."
        )
    return java_classpath()


def compile_java(classes: Path, classpath: str) -> str:
    classes.mkdir(parents=True, exist_ok=True)
    source = BENCH / "java/StrictBudgetStoreBench.java"
    subprocess.run(
        ["javac", "-cp", classpath, "-d", str(classes), str(source)],
        cwd=ROOT,
        check=True,
    )
    return os.pathsep.join((str(classes), classpath))


def launch_args(
    sdk: str,
    restart: int,
    journal: Path,
    output: Path,
    warmup: int,
    iterations: int,
    seed: int,
    java_cp: str,
) -> list[str]:
    common = [
        "--journal",
        str(journal),
        "--out",
        str(output),
        "--warmup",
        str(warmup),
        "--iterations",
        str(iterations),
        "--seed",
        str(seed),
        "--restart",
        str(restart),
    ]
    if sdk == "python":
        return [sys.executable, "-B", str(BENCH / "bench.py"), *common]
    if sdk == "javascript":
        return ["node", str(BENCH / "bench.mjs"), *common]
    if sdk == "java":
        return ["java", "-cp", java_cp, "StrictBudgetStoreBench", *common]
    raise ValueError(f"unsupported SDK {sdk}")


def run_one(
    sdk: str,
    restart: int,
    out: Path,
    warmup: int,
    iterations: int,
    seed: int,
    java_cp: str,
) -> dict[str, Any]:
    runs_dir = out / "runs"
    journal_dir = out / "journals"
    runs_dir.mkdir(exist_ok=True)
    journal_dir.mkdir(exist_ok=True)
    journal = journal_dir / f"{sdk}-restart-{restart:02d}.journal"
    run_path = runs_dir / f"{sdk}-restart-{restart:02d}.json"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "packages/gavio-py")
    subprocess.run(
        launch_args(sdk, restart, journal, run_path, warmup, iterations, seed, java_cp),
        cwd=ROOT,
        env=env,
        check=True,
    )
    result = json.loads(run_path.read_text(encoding="utf-8"))
    if result.get("pass") is not True:
        raise RuntimeError(f"{sdk} restart {restart} reported a failed self-check")
    if result.get("iterations") != iterations or result.get("warmup") != warmup:
        raise RuntimeError(f"{sdk} restart {restart} has different sample counts")
    if result.get("workload", {}).get("providerDispatches") != 0:
        raise RuntimeError(f"{sdk} restart {restart} reported a provider dispatch")
    for variant in result.get("variants", []):
        if len(variant.get("samplesUs", [])) != iterations:
            raise RuntimeError(f"{sdk} restart {restart} has an incomplete raw sample set")
    return result


def aggregate(results: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    summaries = []
    for sdk, runs in results.items():
        by_name: dict[str, list[dict[str, Any]]] = {}
        for run in runs:
            for variant in run["variants"]:
                by_name.setdefault(variant["variant"], []).append(variant)
        for name, variants in by_name.items():
            summaries.append(
                {
                    "sdk": sdk,
                    "variant": name,
                    "restartMedianP50Us": statistics.median(v["p50Us"] for v in variants),
                    "restartMedianP95Us": statistics.median(v["p95Us"] for v in variants),
                    "worstRestartP95Us": max(v["p95Us"] for v in variants),
                    "restartCount": len(variants),
                }
            )
    return summaries


def write_performance_jsonl(path: Path, results: dict[str, list[dict[str, Any]]]) -> None:
    with path.open("w", encoding="utf-8") as stream:
        for sdk, runs in results.items():
            for run in runs:
                for variant in run["variants"]:
                    for index, value in enumerate(variant["samplesUs"]):
                        stream.write(
                            json.dumps(
                                {
                                    "sdk": sdk,
                                    "restart": run["restart"],
                                    "variant": variant["variant"],
                                    "sample": index,
                                    "durationUs": value,
                                },
                                separators=(",", ":"),
                            )
                            + "\n"
                        )


def write_report(path: Path, summaries: list[dict[str, Any]], args: argparse.Namespace) -> None:
    rows = [
        "# Strict budget store round-trip benchmark",
        "",
        (
            "This DEV run measures a paired `reserve` plus `settle` call "
            "against the in-memory store and the same-host file journal. "
            "It does not measure a complete Gateway request, "
            "provider transport, durable audit sink, or stream path."
        ),
        "",
        (
            f"Warmup pairs per process were {args.warmup}. "
            f"Measured pairs per process were {args.iterations}. "
            f"Fresh process restarts per SDK were {args.restarts}."
        ),
        (
            "Each measured pair used a fixed USD 0.01 reservation and a USD 0.005 settlement. "
            "Paired order was seeded and randomized. Provider dispatches were zero."
        ),
        "",
        (
            "| SDK | Store | Median restart p50 (µs) | Median restart p95 (µs) "
            "| Worst restart p95 (µs) |"
        ),
        "|---|---|---:|---:|---:|",
    ]
    for row in summaries:
        rows.append(
            f"| {row['sdk']} | {row['variant']} | {row['restartMedianP50Us']:.2f} | "
            f"{row['restartMedianP95Us']:.2f} | {row['worstRestartP95Us']:.2f} |"
        )
    rows.extend(
        [
            "",
            (
                "The file journal result is scoped to this machine's local POSIX filesystem. "
                "It does not establish multi-host behavior or production latency. The journal "
                "replays persisted state, so this run also includes the effect of an increasing "
                "journal within each restart."
            ),
            "",
            (
                "These results cover one G5d deployment choice. The six-variant request, audit "
                "durability, shared-store service, and streaming protocols remain unmeasured here."
            ),
            "",
        ]
    )
    path.write_text("\n".join(rows), encoding="utf-8")


def write_checksums(out: Path) -> None:
    lines = []
    for path in sorted(p for p in out.rglob("*") if p.is_file() and p.name != "SHA256SUMS.txt"):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.relative_to(out).as_posix()}")
    (out / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--warmup", type=int, default=100)
    parser.add_argument("--iterations", type=int, default=1000)
    parser.add_argument("--restarts", type=int, default=10)
    parser.add_argument("--seed", type=int, default=271828)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.warmup < 0 or args.iterations < 1 or args.restarts < 1:
        parser.error("warmup must be non-negative, iterations and restarts must be positive")

    java_base_cp = check_local_prerequisites()
    if args.out is None:
        out = Path(tempfile.mkdtemp(prefix="gavio-governance-store-"))
    else:
        out = args.out.expanduser().resolve()
        out.mkdir(parents=True, exist_ok=False)
    java_cp = compile_java(out / "java-classes", java_base_cp)

    revision, source_digest = workspace_digest()
    manifest = {
        "runId": out.name,
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "revision": revision,
        "worktreeSha256": source_digest,
        "gavioVersion": json.loads((ROOT / "packages/gavio-js/package.json").read_text())[
            "version"
        ],
        "method": "paired in-memory versus same-host file-journal reservation and settlement",
        "warmupPairsPerProcess": args.warmup,
        "measuredPairsPerProcess": args.iterations,
        "freshProcessesPerSdk": args.restarts,
        "seed": args.seed,
        "runtimes": {
            "python": sys.version.split()[0],
            "node": command_version(["node", "--version"]),
            "java": command_version(["java", "-version"]),
            "javac": command_version(["javac", "-version"]),
        },
        "machine": {
            "os": platform.system(),
            "release": platform.release(),
            "architecture": platform.machine(),
            "processor": platform.processor(),
        },
        "providerCalls": 0,
        "limitations": [
            "store-only microbenchmark, not full Gateway latency",
            "same-host local POSIX file journal only",
            "does not test durable audit, shared-store network latency, or streaming",
            "journal replay cost grows with records in the same restart",
        ],
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    results: dict[str, list[dict[str, Any]]] = {"python": [], "javascript": [], "java": []}
    for sdk in results:
        for restart in range(args.restarts):
            results[sdk].append(
                run_one(sdk, restart, out, args.warmup, args.iterations, args.seed, java_cp)
            )

    summaries = aggregate(results)
    write_performance_jsonl(out / "performance.jsonl", results)
    (out / "summary.json").write_text(json.dumps(summaries, indent=2) + "\n", encoding="utf-8")
    write_report(out / "report.md", summaries, args)
    write_checksums(out)
    print(f"Strict-budget store benchmark passed for {args.restarts} fresh processes per SDK")
    print(f"Results are in {out}")
    for row in summaries:
        print(
            f"{row['sdk']} {row['variant']}: "
            f"median restart p50 {row['restartMedianP50Us']:.2f} µs, "
            f"median restart p95 {row['restartMedianP95Us']:.2f} µs"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
