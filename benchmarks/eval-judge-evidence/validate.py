"""Validate the checked-in F-EVAL-13 report against its published schema."""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "benchmarks/eval-judge-evidence/latest.json"
SCHEMA = ROOT / "spec/EvalJudgeEvidence.schema.json"


def main() -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER).validate(report)
    print("eval judge evidence schema is valid")


if __name__ == "__main__":
    main()
