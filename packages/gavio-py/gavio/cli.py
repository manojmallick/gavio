"""gavio CLI — ``gavio inspect --store`` serves the read-only dashboard (F-DX-08)."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gavio", description="Gavio command-line tools.")
    subcommands = parser.add_subparsers(dest="command", required=True)

    inspect = subcommands.add_parser(
        "inspect",
        help="Serve the Inspector dashboard over a persisted audit store (metadata mode).",
    )
    inspect.add_argument(
        "--store",
        required=True,
        metavar="PATH",
        help="JSONL audit store written by JsonlSink (audit sink 'jsonl://<path>').",
    )
    inspect.add_argument("--port", type=int, default=7411)
    inspect.add_argument("--bind", default="127.0.0.1")
    inspect.add_argument(
        "--token", default=None, help="Bearer token (required for non-loopback binds)."
    )

    cost = subcommands.add_parser("cost", help="Cost Governance reporting tools.")
    cost_subcommands = cost.add_subparsers(dest="cost_command", required=True)
    report = cost_subcommands.add_parser(
        "report", help="Generate cost reports from audit or runtime-event JSONL."
    )
    report_inputs = report.add_mutually_exclusive_group(required=True)
    report_inputs.add_argument(
        "--audit",
        metavar="PATH",
        help="AuditRecord JSONL or per-trace summary file.",
    )
    report_inputs.add_argument(
        "--events",
        metavar="PATH",
        help="Runtime-event JSONL; requires --group-by and emits Cost Attribution v1.",
    )
    report.add_argument("--group-by", default=None)
    report.add_argument("--since", default=None)
    report.add_argument(
        "--budget-policy",
        action="append",
        default=[],
        metavar="PATH",
        help="Budget policy JSON file. May be repeated.",
    )
    report.add_argument("--usage-elapsed-ratio", type=float, default=1.0)
    report.add_argument("--pretty", action="store_true")

    events = subcommands.add_parser("events", help="Runtime event conversion tools.")
    events_subcommands = events.add_subparsers(dest="events_command", required=True)
    convert = events_subcommands.add_parser(
        "convert", help="Convert runtime event JSONL into integration-friendly formats."
    )
    convert.add_argument(
        "--from",
        dest="from_path",
        required=True,
        metavar="PATH",
        help="Runtime event JSONL file written by a Gavio runtime exporter.",
    )
    convert.add_argument(
        "--to",
        dest="to_format",
        choices=["otel-json"],
        required=True,
        help="Output format.",
    )
    convert.add_argument("--service-name", default="gavio")

    policy = subcommands.add_parser("policy", help="Policy Pack catalog tools.")
    policy_subcommands = policy.add_subparsers(dest="policy_command", required=True)
    policy_subcommands.add_parser("list", help="List Policy Packs in the catalog.")
    validate = policy_subcommands.add_parser(
        "validate", help="Load a Policy Pack and verify its manifest signature."
    )
    validate.add_argument("path_or_name", metavar="PATH_OR_NAME")
    sign = policy_subcommands.add_parser(
        "sign", help="Print the canonical SHA-256 signature value for a Policy Pack."
    )
    sign.add_argument("path_or_name", metavar="PATH_OR_NAME")

    compliance = subcommands.add_parser("compliance", help="Compliance evidence export tools.")
    compliance_subcommands = compliance.add_subparsers(dest="compliance_command", required=True)
    export = compliance_subcommands.add_parser(
        "export", help="Build a verifiable evidence index for one framework and UTC period."
    )
    export.add_argument("--framework", choices=["DORA", "GDPR", "EU_AI_ACT", "NIS2"], required=True)
    export.add_argument(
        "--period",
        required=True,
        metavar="UTC_START/UTC_END",
        help="Half-open residency period, with both RFC 3339 UTC timestamps ending in Z.",
    )
    export.add_argument("--catalogue", required=True, metavar="PATH")
    export.add_argument("--trust-bundle", required=True, metavar="PATH")
    export.add_argument("--output", default=None, metavar="PATH", help="Write the export JSON.")
    export.add_argument("--generated-at", default=None, metavar="UTC_TIMESTAMP")
    export.add_argument("--pretty", action="store_true")
    compliance_verify = compliance_subcommands.add_parser(
        "verify",
        help="Verify a compliance evidence export, gap report, or provider register JSON file.",
    )
    compliance_verify.add_argument("path", metavar="PATH")
    gaps = compliance_subcommands.add_parser(
        "gaps", help="Build a per-article gap report from a catalogue and Platform Runtime Profile."
    )
    gaps.add_argument("--catalogue", required=True, metavar="PATH")
    gaps.add_argument("--profile", required=True, metavar="PATH")
    gaps.add_argument("--output", default=None, metavar="PATH", help="Write the report JSON.")
    gaps.add_argument("--generated-at", default=None, metavar="UTC_TIMESTAMP")
    gaps.add_argument("--pretty", action="store_true")
    providers = compliance_subcommands.add_parser(
        "providers",
        help="Build DORA B_05.01 provider rows from a register and runtime event JSONL.",
    )
    providers.add_argument("--register", required=True, metavar="PATH")
    providers.add_argument("--events", required=True, metavar="PATH")
    providers.add_argument("--output", default=None, metavar="PATH", help="Write the export JSON.")
    providers.add_argument("--generated-at", default=None, metavar="UTC_TIMESTAMP")
    providers.add_argument("--pretty", action="store_true")

    eval_cmd = subcommands.add_parser("eval", help="Prompt eval runner and CI gates.")
    eval_subcommands = eval_cmd.add_subparsers(dest="eval_command", required=True)
    run = eval_subcommands.add_parser(
        "run", help="Run a deterministic prompt eval suite from JSON/YAML."
    )
    run.add_argument("suite", metavar="SUITE")
    run.add_argument(
        "--templates",
        action="append",
        default=[],
        metavar="PATH",
        help="Prompt template JSON/YAML file. May be repeated.",
    )
    run.add_argument("--fail-under", type=float, default=None)
    run.add_argument("--baseline", default=None, metavar="PATH")
    run.add_argument("--max-regression", type=float, default=0.0)
    run.add_argument("--report", default=None, metavar="PATH", help="Write JSON report.")
    run.add_argument("--junit", default=None, metavar="PATH", help="Write JUnit XML report.")
    run.add_argument("--pretty", action="store_true")
    run.add_argument(
        "--summary",
        action="store_true",
        help="Print a compact summary instead of the full JSON report.",
    )

    workflow = subcommands.add_parser("workflow", help="Platform workflow release tools.")
    workflow_subcommands = workflow.add_subparsers(dest="workflow_command", required=True)
    release = workflow_subcommands.add_parser(
        "release",
        help="Build a metadata-only platform workflow release artifact.",
    )
    release.add_argument("manifest", metavar="MANIFEST")
    release.add_argument("--output", default=None, metavar="PATH", help="Write JSON artifact.")
    release.add_argument("--pretty", action="store_true")
    release.add_argument(
        "--allow-failures",
        action="store_true",
        help="Return success even when workflow gates fail.",
    )

    args = parser.parse_args(argv)
    if args.command == "inspect":
        return _inspect(args)
    if args.command == "cost" and args.cost_command == "report":
        return _cost_report(args)
    if args.command == "events" and args.events_command == "convert":
        return _events_convert(args)
    if args.command == "policy":
        return _policy(args)
    if args.command == "compliance" and args.compliance_command == "export":
        return _compliance_export(args)
    if args.command == "compliance" and args.compliance_command == "verify":
        return _compliance_verify(args)
    if args.command == "compliance" and args.compliance_command == "gaps":
        return _compliance_gaps(args)
    if args.command == "compliance" and args.compliance_command == "providers":
        return _compliance_providers(args)
    if args.command == "eval" and args.eval_command == "run":
        return _eval_run(args)
    if args.command == "workflow" and args.workflow_command == "release":
        return _workflow_release(args)
    return 2


def _compliance_export(args: argparse.Namespace) -> int:
    from .interceptors.pii import build_compliance_evidence_export

    try:
        period_parts = args.period.split("/")
        if len(period_parts) != 2 or not all(period_parts):
            raise ValueError("--period must be UTC_START/UTC_END")
        output_path = Path(args.output).expanduser() if args.output else None
        input_paths = [Path(args.catalogue).expanduser(), Path(args.trust_bundle).expanduser()]
        if output_path is not None and output_path.resolve() in {
            path.resolve() for path in input_paths
        }:
            raise ValueError("--output must not overwrite --catalogue or --trust-bundle")
        catalogue = _load_json_object(input_paths[0])
        source_trust_bundle = _load_json_object(input_paths[1])
        generated_at = args.generated_at or datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ).replace("+00:00", "Z")
        export = build_compliance_evidence_export(
            framework=args.framework,
            period_start=period_parts[0],
            period_end=period_parts[1],
            generated_at=generated_at,
            catalogue=catalogue,
            source_trust_bundle=source_trust_bundle,
        )
        indent = 2 if args.pretty else None
        serialized = json.dumps(export, indent=indent, sort_keys=True, ensure_ascii=False) + "\n"
        if output_path is None:
            print(serialized, end="")
        else:
            output_path.write_text(serialized, encoding="utf-8")
            print(
                f"ok {export['framework']} {export['periodStart']}/{export['periodEnd']} "
                f"sha256:{export['integrity']['value']}"
            )
    except (OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as error:
        print(f"gavio compliance export: {error}", file=sys.stderr)
        return 1
    return 0


def _compliance_verify(args: argparse.Namespace) -> int:
    from .interceptors.pii import (
        verify_compliance_evidence_export,
        verify_compliance_gap_report,
        verify_dora_provider_register,
        verify_dora_provider_register_export,
    )

    try:
        export = _load_json_object(Path(args.path).expanduser())
        if export.get("$schema") == "https://gavio.io/schema/ComplianceEvidenceExport.v1.json":
            if not verify_compliance_evidence_export(export):
                raise ValueError(f"invalid evidence export: {args.path}")
            summary = (
                f"ok {export['framework']} {export['periodStart']}/{export['periodEnd']} "
                f"sha256:{export['integrity']['value']}"
            )
        elif export.get("$schema") == "https://gavio.io/schema/ComplianceGapReport.v1.json":
            if not verify_compliance_gap_report(export):
                raise ValueError(f"invalid compliance gap report: {args.path}")
            summary = (
                f"ok compliance gap report {len(export['articles'])} articles "
                f"sha256:{export['integrity']['value']}"
            )
        elif export.get("$schema") == "https://gavio.io/schema/DoraProviderRegisterExport.v1.json":
            if not verify_dora_provider_register_export(export):
                raise ValueError(f"invalid DORA provider register export: {args.path}")
            summary = (
                f"ok DORA B_05.01 providers {len(export['providers'])} calls "
                f"{len(export['routeEvidence'])} sha256:{export['integrity']['value']}"
            )
        elif export.get("$schema") == "https://gavio.io/schema/DoraProviderRegister.v1.json":
            if not verify_dora_provider_register(export):
                raise ValueError(f"invalid DORA provider register: {args.path}")
            summary = (
                f"ok DORA provider register {len(export['providers'])} providers "
                f"sha256:{export['integrity']['value']}"
            )
        else:
            raise ValueError(f"unsupported compliance document schema: {args.path}")
    except (OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as error:
        print(f"gavio compliance verify: {error}", file=sys.stderr)
        return 1
    print(summary)
    return 0


def _compliance_providers(args: argparse.Namespace) -> int:
    from .interceptors.pii import build_dora_provider_register_export

    try:
        register_path = Path(args.register).expanduser()
        events_path = Path(args.events).expanduser()
        output_path = Path(args.output).expanduser() if args.output else None
        if output_path is not None and output_path.resolve() in {
            register_path.resolve(),
            events_path.resolve(),
        }:
            raise ValueError("--output must not overwrite --register or --events")
        register = _load_json_object(register_path)
        events = _load_jsonl_objects(events_path)
        generated_at = args.generated_at or datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ).replace("+00:00", "Z")
        export = build_dora_provider_register_export(
            generated_at=generated_at,
            provider_register=register,
            events=events,
        )
        indent = 2 if args.pretty else None
        serialized = json.dumps(export, indent=indent, sort_keys=True, ensure_ascii=False) + "\n"
        if output_path is None:
            print(serialized, end="")
        else:
            output_path.write_text(serialized, encoding="utf-8")
            print(
                f"ok DORA B_05.01 providers {len(export['providers'])} calls "
                f"{len(export['routeEvidence'])} sha256:{export['integrity']['value']}"
            )
    except (OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as error:
        print(f"gavio compliance providers: {error}", file=sys.stderr)
        return 1
    return 0


def _compliance_gaps(args: argparse.Namespace) -> int:
    from .interceptors.pii import build_compliance_gap_report

    try:
        output_path = Path(args.output).expanduser() if args.output else None
        input_paths = [Path(args.catalogue).expanduser(), Path(args.profile).expanduser()]
        if output_path is not None and output_path.resolve() in {
            path.resolve() for path in input_paths
        }:
            raise ValueError("--output must not overwrite --catalogue or --profile")
        catalogue = _load_json_object(input_paths[0])
        profile = _load_json_object(input_paths[1])
        generated_at = args.generated_at or datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ).replace("+00:00", "Z")
        report = build_compliance_gap_report(
            generated_at=generated_at,
            catalogue=catalogue,
            profile=profile,
        )
        indent = 2 if args.pretty else None
        serialized = json.dumps(report, indent=indent, sort_keys=True, ensure_ascii=False) + "\n"
        if output_path is None:
            print(serialized, end="")
        else:
            output_path.write_text(serialized, encoding="utf-8")
            print(
                f"ok compliance gap report {len(report['articles'])} articles "
                f"sha256:{report['integrity']['value']}"
            )
    except (OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as error:
        print(f"gavio compliance gaps: {error}", file=sys.stderr)
        return 1
    return 0


def _load_json_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def _load_jsonl_objects(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"{path}:{line_number}: invalid JSON event") from error
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number}: expected an Inspector event object")
        records.append(value)
    return records


def _inspect(args: argparse.Namespace) -> int:
    from .exceptions import ConfigurationError
    from .inspector.store import open_store

    try:
        inspector = open_store(args.store, port=args.port, bind=args.bind, auth_token=args.token)
    except (OSError, ValueError, ConfigurationError) as error:
        print(f"gavio inspect: {error}", file=sys.stderr)
        return 1
    inspector.start_server()
    assert inspector.server is not None
    print(
        f"Gavio Inspector (metadata mode) — {inspector.buffer.count()} traces from {args.store}\n"
        f"  http://{args.bind}:{inspector.server.port}/",
        flush=True,
    )
    try:
        import threading

        threading.Event().wait()
    except KeyboardInterrupt:
        inspector.stop()
    return 0


def _cost_report(args: argparse.Namespace) -> int:
    if args.events:
        return _cost_attribution_report(args)

    from .inspector.analytics import _count_missing_group_values, _filter_and_validate, _parse_since
    from .inspector.store import load_records, summary_from_record
    from .interceptors.governance import BudgetPolicy, build_cost_governance_report

    try:
        records = load_records(args.audit)
        summaries = [_summary_from_jsonl_record(record, summary_from_record) for record in records]
        # Normalize relative windows once so the report and warning share the same cutoff.
        effective_since = _parse_since(args.since).isoformat() if args.since is not None else None
        filtered_summaries = _filter_and_validate(summaries, args.group_by, effective_since)
        policies = _load_budget_policies(args.budget_policy, BudgetPolicy)
        report = build_cost_governance_report(
            summaries,
            policies=policies,
            group_by=args.group_by,
            since=effective_since,
            usage_elapsed_ratio=args.usage_elapsed_ratio,
        )
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"gavio cost report: {error}", file=sys.stderr)
        return 1
    missing_count = _count_missing_group_values(filtered_summaries, args.group_by)
    total_count = len(filtered_summaries)
    if missing_count:
        if missing_count == total_count:
            coverage = f"none of the {total_count} records carry a '{args.group_by}' value"
        else:
            percentage = missing_count / total_count * 100
            coverage = (
                f"{missing_count} of {total_count} records ({percentage:.1f}%) lack "
                f"a '{args.group_by}' value"
            )
        print(
            f"gavio cost report: warning: {coverage}. Records without the value are grouped "
            "under 'unknown' and remain in the report total.",
            file=sys.stderr,
        )
    indent = 2 if args.pretty else None
    print(json.dumps(report, indent=indent, sort_keys=True))
    return 0


def _cost_attribution_report(args: argparse.Namespace) -> int:
    from .inspector.analytics import _parse_since
    from .inspector.cost_attribution import build_cost_attribution_report

    if args.group_by is None:
        print("gavio cost report: --events requires --group-by", file=sys.stderr)
        return 1
    if args.budget_policy or args.usage_elapsed_ratio != 1.0:
        print(
            "gavio cost report: budget policies are not supported with --events; "
            "use --audit for Cost Governance v2 budgets.",
            file=sys.stderr,
        )
        return 1
    try:
        events = _load_jsonl(args.events)
        if args.since is not None:
            events = _runtime_events_since(events, _parse_since(args.since))
        report = build_cost_attribution_report(events, args.group_by)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"gavio cost report: {error}", file=sys.stderr)
        return 1

    if report["requestsWithoutGroupValue"] or report["attemptsWithoutGroupValue"]:
        missing = report["requestsWithoutGroupValue"]
        total = report["requestCount"]
        missing_attempts = report["attemptsWithoutGroupValue"]
        total_attempts = report["providerAttempts"]
        print(
            f"gavio cost report: warning: {missing} of {total} request records and "
            f"{missing_attempts} of {total_attempts} dispatched attempts lack a valid "
            f"'{args.group_by}' value; unassigned costs remain in totals.",
            file=sys.stderr,
        )
    if report["unknownDispatchedAttempts"]:
        print(
            f"gavio cost report: warning: {report['unknownDispatchedAttempts']} dispatched "
            "attempts have unresolved modeled cost and are excluded from known subtotals.",
            file=sys.stderr,
        )
    if report["conflictingAttempts"] or report["conflictingEventIds"]:
        print(
            "gavio cost report: warning: conflicting event deliveries were found; affected "
            "attempt amounts are excluded from known subtotals when identifiable.",
            file=sys.stderr,
        )
    indent = 2 if args.pretty else None
    print(json.dumps(report, indent=indent, sort_keys=True))
    return 0


def _runtime_events_since(events: list[dict[str, Any]], cutoff: datetime) -> list[dict[str, Any]]:
    from .inspector.analytics import _parse_timestamp

    started: dict[str, datetime] = {}
    trace_ids: set[str] = set()
    for index, event in enumerate(events, 1):
        trace_id = event.get("traceId")
        if not isinstance(trace_id, str) or not trace_id.strip():
            raise ValueError(f"runtime event {index} has no traceId")
        trace_ids.add(trace_id)
        if event.get("type") != "trace.start":
            continue
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        timestamp = data.get("wallTimeUtc")
        if not isinstance(timestamp, str):
            continue
        try:
            parsed = _parse_timestamp(timestamp)
        except ValueError:
            raise ValueError("runtime trace.start has an invalid wallTimeUtc") from None
        if trace_id in started and started[trace_id] != parsed:
            raise ValueError("runtime trace has conflicting trace.start wallTimeUtc values")
        started[trace_id] = parsed
    if trace_ids - started.keys():
        raise ValueError("--since requires a wallTimeUtc trace.start event for every trace")
    included = {trace_id for trace_id, timestamp in started.items() if timestamp >= cutoff}
    return [event for event in events if event.get("traceId") in included]


def _events_convert(args: argparse.Namespace) -> int:
    from .exporters import otel_spans_from_events

    try:
        events = _load_jsonl(args.from_path)
        if args.to_format == "otel-json":
            for span in otel_spans_from_events(events, service_name=args.service_name):
                print(json.dumps(span, separators=(",", ":"), sort_keys=True))
            return 0
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"gavio events convert: {error}", file=sys.stderr)
        return 1
    return 2


def _policy(args: argparse.Namespace) -> int:
    from .interceptors.pii import PolicyPack, list_policy_packs, load_policy_pack

    try:
        if args.policy_command == "list":
            for name in list_policy_packs():
                print(name)
            return 0
        pack = _load_policy_pack_arg(args.path_or_name, PolicyPack, load_policy_pack)
        if args.policy_command == "validate":
            if not pack.verify_signature():
                print(f"gavio policy validate: invalid signature for {pack.id}", file=sys.stderr)
                return 1
            print(f"ok {pack.id} {pack.version}")
            return 0
        if args.policy_command == "sign":
            print(pack.signature_value())
            return 0
    except (OSError, ValueError, FileNotFoundError, json.JSONDecodeError) as error:
        print(f"gavio policy {args.policy_command}: {error}", file=sys.stderr)
        return 1
    return 2


def _eval_run(args: argparse.Namespace) -> int:
    from .prompts import cli_summary, run_eval_file, write_json_report, write_junit_report
    from .prompts.runner import error_exit, exit_code, print_json

    try:
        result = run_eval_file(
            args.suite,
            template_paths=args.templates,
            fail_under=args.fail_under,
            baseline_path=args.baseline,
            max_regression=args.max_regression,
        )
        if args.report:
            write_json_report(result, args.report, pretty=args.pretty)
        if args.junit:
            write_junit_report(result, args.junit)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        return error_exit("gavio eval run", error)
    print_json(cli_summary(result) if args.summary else result.to_dict(), pretty=args.pretty)
    return exit_code(result)


def _workflow_release(args: argparse.Namespace) -> int:
    from .prompts.runner import error_exit, print_json
    from .workflow import run_platform_workflow_release_file

    try:
        result = run_platform_workflow_release_file(args.manifest)
        if args.output:
            indent = 2 if args.pretty else None
            Path(args.output).expanduser().write_text(
                json.dumps(result.artifact, indent=indent, sort_keys=True) + "\n",
                encoding="utf-8",
            )
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        return error_exit("gavio workflow release", error)
    print_json(result.artifact, pretty=args.pretty)
    return 0 if result.passed or args.allow_failures else 1


def _load_policy_pack_arg(path_or_name: str, policy_pack_cls: Any, load_by_name: Any) -> Any:
    path = Path(path_or_name).expanduser()
    if path.exists():
        return policy_pack_cls.load_path(path)
    return load_by_name(path_or_name)


def _summary_from_jsonl_record(
    record: dict[str, Any], summary_from_record: Any
) -> dict[str, Any]:
    if "traceId" in record or "costUsd" in record:
        return dict(record)
    summary = summary_from_record(record)
    dimensions = record.get("cost_dimensions") or record.get("costDimensions") or {}
    if isinstance(dimensions, dict):
        summary["costDimensions"] = dimensions
        for key in (
            "tenant",
            "team",
            "feature",
            "user",
            "endpoint",
            "environment",
            "workflow",
            "tool",
        ):
            value = dimensions.get(key)
            if value not in (None, ""):
                summary[key] = value
    return summary


def _load_budget_policies(paths: list[str], budget_policy_cls: Any) -> list[Any]:
    policies: list[Any] = []
    for path in paths:
        data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        if isinstance(data, list):
            policies.extend(budget_policy_cls.from_dict(item) for item in data)
        elif isinstance(data, dict) and isinstance(data.get("policies"), list):
            policies.extend(budget_policy_cls.from_dict(item) for item in data["policies"])
        elif isinstance(data, dict):
            policies.append(budget_policy_cls.from_dict(data))
        else:
            raise ValueError(f"{path}: expected a policy object, policies array, or list")
    return policies


def _load_jsonl(path: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    lines = Path(path).expanduser().read_text(encoding="utf-8").splitlines()
    for line_no, line in enumerate(lines, 1):
        text = line.strip()
        if not text:
            continue
        record = json.loads(text)
        if not isinstance(record, dict):
            raise ValueError(f"{path}:{line_no}: expected JSON object")
        records.append(record)
    return records


if __name__ == "__main__":
    raise SystemExit(main())
