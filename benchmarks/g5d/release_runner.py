"""Build and validate the complete, release-sized G5d evidence bundle."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from validate import SPEC, raw_samples_digest, validate_bundle

ROOT = Path(__file__).resolve().parents[2]
CANDIDATE_VARIANTS = [
    item["id"] for item in SPEC["variants"] if item["source"] == "candidate"
]
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+ -]{0,99}$")
SCHEMA_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
JAVA_MODULES = (
    "gavio-core",
    "gavio-interceptor-audit",
    "gavio-interceptor-governance",
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-tree", required=True, type=Path)
    parser.add_argument("--candidate-tree", required=True, type=Path)
    parser.add_argument("--candidate-name", required=True)
    parser.add_argument("--scaling-preflight", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--worker-timeout-seconds", type=int, default=120)
    args = parser.parse_args(argv)
    args.baseline_tree = args.baseline_tree.expanduser().resolve()
    args.candidate_tree = args.candidate_tree.expanduser().resolve()
    args.scaling_preflight = args.scaling_preflight.expanduser().resolve()
    args.output = args.output.expanduser().resolve()
    if not NAME_RE.fullmatch(args.candidate_name):
        parser.error("candidate-name must be a short printable release label")
    if args.worker_timeout_seconds < 1:
        parser.error("worker-timeout-seconds must be positive")
    if args.candidate_tree != ROOT:
        parser.error(
            "run the release runner from the clean candidate worktree and pass that path as --candidate-tree"
        )
    for path, label in (
        (args.scaling_preflight, "scaling preflight"),
        (args.output, "evidence output"),
    ):
        if path == ROOT or ROOT in path.parents:
            parser.error(f"{label} must be stored outside the candidate worktree")
    if args.output == args.scaling_preflight:
        parser.error("evidence output and scaling preflight must use different files")
    return args


def git_output(tree: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(tree), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def source_tree_info(tree: Path, label: str) -> tuple[Path, str]:
    if not tree.is_dir():
        raise ValueError(f"{label} source tree is not a directory: {tree}")
    commit = git_output(tree, "rev-parse", "HEAD")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError(f"{label} source tree did not resolve to a full commit")
    if git_output(tree, "status", "--porcelain", "--untracked-files=all"):
        raise ValueError(
            f"{label} source tree must be clean before release evidence runs"
        )
    return tree, commit


def require_build_outputs(tree: Path, label: str) -> None:
    required = [
        tree / "packages/gavio-js/dist/esm/index.js",
        tree / "packages/gavio-js/node_modules/pg",
    ]
    java_root = tree / "packages/gavio-java"
    required.extend(java_root / module / "target/classes" for module in JAVA_MODULES)
    missing = [path for path in required if not path.exists()]
    if missing:
        paths = ", ".join(str(path) for path in missing)
        raise ValueError(
            f"{label} JavaScript/Java build outputs are missing. Build both SDKs first: {paths}"
        )


def require_release_environment() -> str:
    if not os.environ.get("GAVIO_TEST_DATABASE_URL"):
        raise ValueError("GAVIO_TEST_DATABASE_URL is required for the release run")
    schema = os.environ.get("GAVIO_TEST_POSTGRES_SCHEMA", "")
    if not SCHEMA_RE.fullmatch(schema):
        raise ValueError(
            "GAVIO_TEST_POSTGRES_SCHEMA must be a simple SQL identifier for an isolated schema"
        )
    if shutil.which("node") is None:
        raise ValueError("Node.js is required for the JavaScript process adapter")
    if shutil.which("java") is None or shutil.which("javac") is None:
        raise ValueError("java and javac are required for the Java process adapter")
    return schema


def reviewed_runtime_matrix() -> dict[str, str]:
    python_version = platform.python_version()
    python_minor = ".".join(python_version.split(".")[:2])
    if python_minor not in SPEC["reviewedRuntimes"]["python"]:
        raise ValueError(
            f"Python {python_version} is outside the reviewed G5d runtime matrix"
        )

    node_result = subprocess.run(
        ["node", "--version"], capture_output=True, check=True, text=True
    )
    node_version = node_result.stdout.strip().removeprefix("v")
    node_major = node_version.split(".", 1)[0]
    if node_major not in SPEC["reviewedRuntimes"]["javascript"]:
        raise ValueError(
            f"Node.js {node_version} is outside the reviewed G5d runtime matrix"
        )

    java_result = subprocess.run(
        ["java", "-version"], capture_output=True, check=True, text=True
    )
    java_text = java_result.stdout + java_result.stderr
    match = re.search(
        r'(?:version\s+"|openjdk\s+)(\d+)(?:[.\-" ])', java_text, re.IGNORECASE
    )
    if match is None:
        raise ValueError(f"Could not parse Java runtime version from {java_text!r}")
    java_major = match.group(1)
    if java_major not in SPEC["reviewedRuntimes"]["java"]:
        raise ValueError(
            f"Java {java_major} is outside the reviewed G5d runtime matrix"
        )
    return {"python": python_version, "javascript": node_version, "java": java_major}


def adapter_command(
    sdk: str,
    baseline_tree: Path,
    candidate_tree: Path,
    output: Path,
    *,
    seed: int,
    restarts: int,
    warmup: int,
    observations: int,
    worker_timeout_seconds: int,
) -> list[str]:
    shared = [
        "--baseline-tree",
        str(baseline_tree),
        "--candidate-tree",
        str(candidate_tree),
        "--output",
        str(output),
        "--seed",
        str(seed),
        "--restarts",
        str(restarts),
        "--warmup",
        str(warmup),
        "--observations",
        str(observations),
        "--timeout-seconds",
        str(worker_timeout_seconds),
    ]
    shared.extend(
        option for variant in CANDIDATE_VARIANTS for option in ("--variant", variant)
    )
    if sdk == "python":
        return [sys.executable, str(ROOT / "benchmarks/g5d/process_runner.py"), *shared]
    if sdk == "javascript":
        return [
            "node",
            str(ROOT / "benchmarks/g5d/javascript_process_runner.mjs"),
            *shared,
        ]
    if sdk == "java":
        return [
            sys.executable,
            str(ROOT / "benchmarks/g5d/java_process_runner.py"),
            *shared,
        ]
    raise ValueError(f"unsupported G5d SDK {sdk!r}")


def run_checked(command: list[str], label: str, *, env: dict[str, str]) -> None:
    print(f"Running {label}", file=sys.stderr, flush=True)
    try:
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=env,
            check=False,
        )
    except OSError as error:
        raise RuntimeError(f"could not start {label}: {error}") from error
    if result.returncode != 0:
        raise RuntimeError(f"{label} failed with status {result.returncode}")


def combine_release_bundles(
    candidate_name: str,
    candidate_commit: str,
    baseline_commit: str,
    sdk_bundles: dict[str, dict[str, Any]],
    scaling_bundle: dict[str, Any],
) -> dict[str, Any]:
    expected_sdks = SPEC["sdks"]
    if list(sdk_bundles) != expected_sdks:
        raise ValueError(
            "release bundle must include Python, JavaScript, and Java in protocol order"
        )
    manifests = {sdk: sdk_bundles[sdk].get("manifest") for sdk in expected_sdks}
    if any(not isinstance(value, dict) for value in manifests.values()):
        raise ValueError("each SDK adapter must return a manifest")
    first = manifests[expected_sdks[0]]
    assert isinstance(first, dict)
    invariant_fields = (
        "baselineTag",
        "baselineCommit",
        "candidateCommit",
        "fixtureDigest",
        "seed",
        "restarts",
        "warmup",
        "observations",
        "runner",
    )
    for sdk, manifest in manifests.items():
        assert isinstance(manifest, dict)
        if manifest.get("selectedSdks") != [sdk]:
            raise ValueError(f"{sdk} adapter did not produce its single-SDK bundle")
        if manifest.get("selectedVariants") != CANDIDATE_VARIANTS:
            raise ValueError(f"{sdk} adapter did not cover all candidate variants")
        for field in invariant_fields:
            if manifest.get(field) != first.get(field):
                raise ValueError(f"SDK adapter manifests disagree on {field}")
    if (
        first.get("baselineCommit") != baseline_commit
        or first.get("candidateCommit") != candidate_commit
    ):
        raise ValueError("SDK adapter source commits differ from the pinned worktrees")
    if scaling_bundle.get("mode") != "release" or not isinstance(
        scaling_bundle.get("scalingRuns"), list
    ):
        raise ValueError("scaling runner did not produce a release scaling bundle")

    bundle: dict[str, Any] = {
        "schemaVersion": SPEC["schemaVersion"],
        "benchmark": SPEC["benchmark"],
        "manifest": {
            **first,
            "mode": "release",
            "candidateName": candidate_name,
            "selectedSdks": expected_sdks,
            "selectedVariants": CANDIDATE_VARIANTS,
            "runtimeMatrix": {
                sdk: manifests[sdk]["runtimeMatrix"][sdk]  # type: ignore[index]
                for sdk in expected_sdks
            },
            "rawSamplesDigest": "",
        },
        "processRuns": [
            run
            for sdk in expected_sdks
            for run in sdk_bundles[sdk].get("processRuns", [])
        ],
        "aaControls": [
            control
            for sdk in expected_sdks
            for control in sdk_bundles[sdk].get("aaControls", [])
        ],
        "scalingPreflight": scaling_bundle.get("scalingPreflight"),
        "scalingRuns": scaling_bundle["scalingRuns"],
    }
    bundle["manifest"]["rawSamplesDigest"] = raw_samples_digest(bundle)
    return bundle


def run_release(args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, Any]]:
    baseline_tree, baseline_commit = source_tree_info(args.baseline_tree, "baseline")
    candidate_tree, candidate_commit = source_tree_info(
        args.candidate_tree, "candidate"
    )
    if candidate_commit != git_output(ROOT, "rev-parse", "HEAD"):
        raise ValueError(
            "candidate worktree commit differs from the release runner worktree"
        )
    baseline_tag = git_output(
        candidate_tree, "rev-parse", f"{SPEC['baselineTag']}^{{commit}}"
    )
    if baseline_commit != baseline_tag:
        raise ValueError(
            f"baseline worktree is {baseline_commit}, expected {SPEC['baselineTag']} at {baseline_tag}"
        )
    if baseline_commit == candidate_commit:
        raise ValueError("baseline and candidate worktrees must use different commits")
    schema = require_release_environment()
    runtime_matrix = reviewed_runtime_matrix()
    for tree, label in ((baseline_tree, "baseline"), (candidate_tree, "candidate")):
        require_build_outputs(tree, label)
    if not args.scaling_preflight.is_file():
        raise ValueError(f"scaling preflight does not exist: {args.scaling_preflight}")
    preflight = json.loads(args.scaling_preflight.read_text(encoding="utf-8"))
    if preflight.get("sourceCommit") != candidate_commit:
        raise ValueError(
            "scaling preflight source commit differs from the candidate commit"
        )

    defaults = SPEC["defaultRun"]
    env = os.environ.copy()
    env["PYTHON"] = sys.executable
    env["GAVIO_TEST_POSTGRES_SCHEMA"] = schema
    sdk_bundles: dict[str, dict[str, Any]] = {}
    with tempfile.TemporaryDirectory(prefix="g5d-release-") as temporary:
        temporary_root = Path(temporary)
        for sdk in SPEC["sdks"]:
            output = temporary_root / f"{sdk}-smoke.json"
            command = adapter_command(
                sdk,
                baseline_tree,
                candidate_tree,
                output,
                seed=defaults["seed"],
                restarts=defaults["restarts"],
                warmup=defaults["warmup"],
                observations=defaults["observations"],
                worker_timeout_seconds=args.worker_timeout_seconds,
            )
            run_checked(command, f"{sdk} release-sized process matrix", env=env)
            sdk_bundles[sdk] = json.loads(output.read_text(encoding="utf-8"))

        scaling_output = temporary_root / "scaling.json"
        scaling_dir = temporary_root / "scaling-runs"
        scaling_script = candidate_tree / "benchmarks/g5d/scaling_release_runner.py"
        scaling_command = [
            sys.executable,
            str(scaling_script),
            "run",
            "--preflight",
            str(args.scaling_preflight),
            "--output-dir",
            str(scaling_dir),
            "--output",
            str(scaling_output),
        ]
        run_checked(
            scaling_command, "predeclared three-SDK journal scaling matrix", env=env
        )
        scaling_bundle = json.loads(scaling_output.read_text(encoding="utf-8"))

    bundle = combine_release_bundles(
        args.candidate_name,
        candidate_commit,
        baseline_commit,
        sdk_bundles,
        scaling_bundle,
    )
    if bundle["manifest"]["runtimeMatrix"] != runtime_matrix:
        raise ValueError(
            "adapter runtime manifest differs from the preflight runtime check"
        )
    report = validate_bundle(bundle)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(bundle, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return bundle, report


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        _, report = run_release(args)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"G5d release run failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
