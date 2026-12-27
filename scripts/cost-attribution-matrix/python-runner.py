from __future__ import annotations

import json
import sys
from pathlib import Path

from gavio.cli import main as cli_main
from gavio.exporters.jsonl import JsonlRuntimeExporter
from gavio.inspector.cost_attribution import build_cost_attribution_report


def main(argv: list[str]) -> int:
    mode, input_path, output_or_group, *rest = argv
    if mode == "produce":
        events = json.loads(Path(input_path).read_text(encoding="utf-8"))
        exporter = JsonlRuntimeExporter(output_or_group)
        for event in events:
            exporter.export_event(event)
        exporter.flush()
        return 0
    if mode == "consume" and not rest:
        return cli_main(["cost", "report", "--events", input_path, "--group-by", output_or_group])
    if mode == "reject" and not rest:
        events = [
            json.loads(line)
            for line in Path(input_path).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        build_cost_attribution_report(events, output_or_group)
        print("unsupported groupBy was accepted", file=sys.stderr)
        return 3
    usage = (
        "usage: python-runner.py produce EVENTS JSONL | "
        "consume JSONL GROUP_BY | reject JSONL GROUP_BY"
    )
    print(usage, file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except Exception as error:
        print(f"cost attribution runner failed: {error}", file=sys.stderr)
        sys.exit(2)
