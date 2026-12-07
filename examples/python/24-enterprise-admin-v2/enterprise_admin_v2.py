"""Load seeded enterprise policy with the Python SDK control-plane client."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from gavio.control_plane import ControlPlaneClient


def main() -> None:
    server = subprocess.Popen(
        ["node", "control-plane.mjs"],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        if server.stdout is None:
            raise RuntimeError("could not read local control-plane startup data")
        line = server.stdout.readline()
        if not line:
            raise RuntimeError("local control plane exited before it was ready")
        startup = json.loads(line)
        client = ControlPlaneClient(
            startup["url"],
            startup["runtimeKey"],
            startup["policySource"],
            cache_path=Path(".gavio-control-plane-cache.json"),
            fail_mode="closed",
            timeout_seconds=2.0,
        )
        config = client.load_config()
        if config.get("cache", {}).get("loadedFrom") != "control_plane":
            raise RuntimeError("SDK client did not load config from the running control plane")
        print("source :", config["cache"]["loadedFrom"])
        print("policy :", config["policySource"], "->", config["policy"]["id"])
        print("rollout:", config["rollout"]["status"])
        print("budgets:", len(config.get("budgets", [])))
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=5)


if __name__ == "__main__":
    main()
