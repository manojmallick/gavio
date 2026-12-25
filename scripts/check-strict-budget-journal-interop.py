"""Offline mixed-SDK contention check for the shared strict-budget journal."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import TypeAlias

Process: TypeAlias = subprocess.Popen[str]


def wait_for_paths(
    paths: list[Path], processes: list[Process], *, deadline: float, description: str
) -> None:
    while True:
        missing = [
            (path, process)
            for path, process in zip(paths, processes, strict=True)
            if not path.exists()
        ]
        if not missing:
            return
        failures = [process for path, process in missing if process.poll() is not None]
        if failures:
            details = ", ".join(
                f"pid {process.pid} exited {process.returncode}" for process in failures
            )
            raise RuntimeError(f"worker exited before {description}: {details}")
        if time.monotonic() >= deadline:
            raise TimeoutError(f"workers did not reach {description} before the deadline")
        time.sleep(0.005)


def stop_workers(processes: list[Process]) -> None:
    for process in processes:
        if process.poll() is None:
            process.kill()
    for process in processes:
        if process.poll() is None:
            process.communicate()


def worker_command(
    sdk: str,
    worker_id: str,
    directory: Path,
    *,
    root: Path,
    js_entry: Path,
    java_classes: Path,
    compiled_classes: Path,
    schedules: int,
) -> tuple[list[str], dict[str, str]]:
    environment = os.environ.copy()
    environment["GAVIO_DEMO_BATCH_SCHEDULES"] = str(schedules)
    if sdk == "javascript":
        return ["node", str(js_entry), str(directory), worker_id, "batch"], environment
    if sdk == "python":
        environment["PYTHONPATH"] = str(root / "packages/gavio-py")
        return [
            sys.executable,
            str(root / "examples/python/40-shared-budget-journal/shared_budget_journal.py"),
            str(directory),
            worker_id,
            "batch",
        ], environment
    classpath = os.pathsep.join((str(compiled_classes), str(java_classes)))
    return ["java", "-cp", classpath, "SharedBudgetJournalDemo", str(directory), worker_id, "batch"], environment


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schedules", type=int, default=100)
    parser.add_argument("--workers", type=int, default=8)
    options = parser.parse_args()
    if options.schedules < 1 or options.workers < 3:
        parser.error("--schedules must be positive and --workers must be at least three")

    root = Path(__file__).resolve().parents[1]
    javascript_dist = root / "packages/gavio-js/dist/esm/interceptors/governance/index.js"
    java_classes = root / "packages/gavio-java/gavio-interceptor-governance/target/classes"
    if not javascript_dist.is_file() or not java_classes.is_dir():
        print("Build the local JavaScript and Java SDKs before running this check.", file=sys.stderr)
        return 2
    for executable in ("node", "java", "javac"):
        if shutil.which(executable) is None:
            print(f"required local executable is unavailable: {executable}", file=sys.stderr)
            return 2

    sys.path.insert(0, str(root / "packages/gavio-py"))
    from gavio.interceptors.governance import FileStrictBudgetStore

    with tempfile.TemporaryDirectory(prefix="gavio-journal-interop-") as temporary:
        work = Path(temporary)
        (work / "node_modules").mkdir()
        node_modules_gavio = work / "node_modules/gavio"
        node_modules_gavio.symlink_to(root / "packages/gavio-js", target_is_directory=True)
        js_entry = work / "shared-budget-journal.mjs"
        shutil.copyfile(
            root / "examples/javascript/40-shared-budget-journal/shared-budget-journal.mjs",
            js_entry,
        )
        java_entry = root / "examples/java/40-shared-budget-journal/src/main/java/SharedBudgetJournalDemo.java"
        subprocess.run(
            [
                "javac",
                "-cp",
                str(java_classes),
                "-d",
                str(work),
                str(java_entry),
            ],
            check=True,
        )

        sdk_cycle = ("javascript", "python", "java", "python", "javascript", "java", "python", "javascript")
        processes: list[Process] = []
        try:
            for worker_index in range(options.workers):
                sdk = sdk_cycle[worker_index % len(sdk_cycle)]
                command, environment = worker_command(
                    sdk,
                    f"mixed-process-{worker_index}",
                    work,
                    root=root,
                    js_entry=js_entry,
                    java_classes=java_classes,
                    compiled_classes=work,
                    schedules=options.schedules,
                )
                processes.append(
                    subprocess.Popen(
                        command,
                        env=environment,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                    )
                )

            expected_admitted = min(options.workers, 3)
            expected_reserved = f"{expected_admitted * 0.30:.12f}"
            for schedule in range(options.schedules):
                gate = work / f"schedule-{schedule}.gate"
                ready_paths = [Path(f"{gate}.ready-{process.pid}") for process in processes]
                done_paths = [Path(f"{gate}.done-{process.pid}") for process in processes]
                wait_for_paths(
                    ready_paths,
                    processes,
                    deadline=time.monotonic() + 30,
                    description=f"schedule {schedule} barrier",
                )
                gate.touch()
                wait_for_paths(
                    done_paths,
                    processes,
                    deadline=time.monotonic() + 30,
                    description=f"schedule {schedule} completion",
                )
                journal = work / f"schedule-{schedule}.journal"
                totals = [
                    FileStrictBudgetStore(journal).totals(scope)
                    for scope in (
                        f"tenant:shared-demo|{schedule}",
                        f"feature:shared-demo|{schedule}",
                        f"task:shared-demo|{schedule}",
                    )
                ]
                if any(total.reserved_usd != expected_reserved for total in totals):
                    raise AssertionError(
                        f"schedule {schedule} has unexpected scope totals: {totals}"
                    )

            outputs: list[tuple[int, str]] = []
            for process in processes:
                output, _ = process.communicate(timeout=30)
                outputs.append((process.returncode or 0, output))
            failed = [(code, output) for code, output in outputs if code != 0]
            if failed:
                raise RuntimeError("one or more SDK workers failed: " + repr(failed))

            for schedule in range(options.schedules):
                marker = f"schedule-{schedule}: Admission: "
                outcomes = [
                    line.removeprefix(marker)
                    for _, output in outputs
                    for line in output.splitlines()
                    if line.startswith(marker)
                ]
                accepted = outcomes.count("accepted")
                blocked = sum(outcome.startswith("blocked (") for outcome in outcomes)
                if (
                    len(outcomes) != options.workers
                    or accepted != expected_admitted
                    or blocked != options.workers - expected_admitted
                ):
                    raise AssertionError(
                        f"schedule {schedule} differs: accepted={accepted}, blocked={blocked}, "
                        f"outcomes={outcomes}"
                    )
        except (AssertionError, OSError, RuntimeError, subprocess.TimeoutExpired, TimeoutError) as error:
            stop_workers(processes)
            print(f"Mixed-SDK contention check failed: {error}", file=sys.stderr)
            return 1

        print(
            f"Mixed-SDK contention: {options.schedules} schedules at {options.workers} workers, "
            "with JavaScript, Python, and Java sharing each journal"
        )
        print(f"Each schedule admitted {expected_admitted} workers and reserved USD {expected_reserved}")
        print("All three scope totals matched in every schedule")
        print("Provider calls: none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
