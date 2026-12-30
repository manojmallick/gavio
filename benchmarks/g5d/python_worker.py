"""Run one isolated Python G5d process measurement."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import resource
import sys
import time
from pathlib import Path
from typing import Any

FIXTURE_MESSAGES = [{"role": "user", "content": "g5d fixed input"}]
FIXTURE_MODEL = "g5d-fixed-mock"
FIXTURE_RESPONSE = "g5d fixed response"
SUPPORTED_VARIANTS = {
    "direct-mock",
    "existing-stable-build",
    "candidate-metadata-only",
    "candidate-durable-local-audit",
    "candidate-streaming",
}


class FixedBenchmarkProvider:
    """The SDK-specific mock transport with exactly repeatable text output."""

    def __init__(self, base: Any) -> None:
        self._base = base(response=FIXTURE_RESPONSE, model_version="g5d-fixed-1")
        self.dispatch_count = 0
        self._call_started_ns = 0
        self.last_first_chunk_us: float | None = None
        self.last_first_caller_event_us: float | None = None
        self.last_stream_completion_us: float | None = None

    @property
    def provider_name(self) -> str:
        return self._base.provider_name

    async def complete(self, request: Any) -> Any:
        self.dispatch_count += 1
        return await self._base.complete(request)

    async def stream(self, request: Any):
        self.dispatch_count += 1
        words = FIXTURE_RESPONSE.split(" ")
        for index, word in enumerate(words):
            if self.last_first_chunk_us is None:
                self.last_first_chunk_us = (
                    time.perf_counter_ns() - self._call_started_ns
                ) / 1_000.0
            yield word + (" " if index < len(words) - 1 else "")

    def build_stream_response(
        self, request: Any, content: str, started_at: float
    ) -> Any:
        return self._base.build_stream_response(request, content, started_at)

    def endpoint_regions_for(self, request: Any) -> Any:
        return self._base.endpoint_regions_for(request)

    @property
    def supports_pdfs(self) -> bool:
        return self._base.supports_pdfs

    async def embed(self, request: Any) -> Any:
        return await self._base.embed(request)

    async def health_check(self) -> bool:
        return True

    @property
    def reported_model_version(self) -> str:
        return "g5d-fixed-1"


def peak_rss_bytes() -> int:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value if sys.platform == "darwin" else value * 1024)


async def run_worker(args: argparse.Namespace) -> dict[str, Any]:
    source_tree = Path(args.source_tree).resolve()
    package_dir = source_tree / "packages" / "gavio-py"
    if not package_dir.is_dir():
        raise ValueError(f"Python SDK source is missing under {source_tree}")
    sys.path.insert(0, str(package_dir))

    from gavio.gateway import Gateway
    from gavio.providers.mock import MockProvider
    from gavio.request import GavioRequest
    from gavio.types import Provider

    provider = FixedBenchmarkProvider(MockProvider)
    gateway = None
    sink = None
    run_dir = Path(args.run_dir).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)

    if args.variant == "direct-mock":
        pass
    elif args.variant in {"existing-stable-build", "candidate-metadata-only"}:
        gateway = Gateway.builder().adapter(provider).model(FIXTURE_MODEL).build()
    elif args.variant == "candidate-durable-local-audit":
        from gavio.interceptors.audit.interceptor import AuditInterceptor
        from gavio.interceptors.audit.sinks.jsonl import JsonlSink

        sink = JsonlSink(run_dir / "audit.jsonl", fsync=True)
        gateway = (
            Gateway.builder()
            .adapter(provider)
            .model(FIXTURE_MODEL)
            .use(AuditInterceptor(sink=sink))
            .build()
        )
    elif args.variant == "candidate-streaming":
        gateway = Gateway.builder().adapter(provider).model(FIXTURE_MODEL).build()
    else:
        raise ValueError(f"unsupported Python G5d variant {args.variant!r}")

    request = GavioRequest(
        messages=FIXTURE_MESSAGES,
        model=FIXTURE_MODEL,
        provider=Provider.coerce(provider.provider_name),
    )
    call_count = args.warmup + args.observations
    latencies: list[float] = []
    provider_first_chunk_us: list[float] = []
    first_caller_event_us: list[float] = []
    stream_completion_us: list[float] = []
    output_digest = hashlib.sha256()

    async def invoke(call_started_ns: int) -> str:
        provider._call_started_ns = call_started_ns
        provider.last_first_chunk_us = None
        provider.last_first_caller_event_us = None
        provider.last_stream_completion_us = None
        if args.variant == "direct-mock":
            response = await provider.complete(request)
            return response.content
        if args.variant == "candidate-streaming":
            chunks: list[str] = []
            first_event_ns: int | None = None
            async for chunk in gateway.stream(messages=FIXTURE_MESSAGES):
                if first_event_ns is None:
                    first_event_ns = time.perf_counter_ns()
                chunks.append(chunk)
            if first_event_ns is None or provider.last_first_chunk_us is None:
                raise RuntimeError(
                    "stream did not produce a provider chunk and caller event"
                )
            provider.last_first_caller_event_us = (
                first_event_ns - call_started_ns
            ) / 1_000.0
            provider.last_stream_completion_us = (
                time.perf_counter_ns() - call_started_ns
            ) / 1_000.0
            return "".join(chunks)
        response = await gateway.complete(FIXTURE_MESSAGES)
        return response.content

    cpu_started_ns = time.process_time_ns()
    measurement_started_ns = 0
    for index in range(call_count):
        started_ns = time.perf_counter_ns()
        if index == args.warmup:
            measurement_started_ns = started_ns
        content = await invoke(started_ns)
        elapsed_us = (time.perf_counter_ns() - started_ns) / 1_000.0
        if index >= args.warmup:
            latencies.append(elapsed_us)
            output_digest.update(content.encode("utf-8"))
            output_digest.update(b"\n")
            if args.variant == "candidate-streaming":
                if (
                    provider.last_first_chunk_us is None
                    or provider.last_first_caller_event_us is None
                    or provider.last_stream_completion_us is None
                ):
                    raise RuntimeError("stream latency metrics were not captured")
                provider_first_chunk_us.append(provider.last_first_chunk_us)
                first_caller_event_us.append(provider.last_first_caller_event_us)
                stream_completion_us.append(provider.last_stream_completion_us)
    measurement_elapsed_seconds = (
        time.perf_counter_ns() - measurement_started_ns
    ) / 1e9

    shutdown_drain_us = 0.0
    if sink is not None:
        drain_started_ns = time.perf_counter_ns()
        await sink.close()
        shutdown_drain_us = (time.perf_counter_ns() - drain_started_ns) / 1_000.0

    samples: dict[str, Any] = {
        "latencyUs": latencies,
        "throughputPerSecond": args.observations / measurement_elapsed_seconds,
        "peakRssBytes": peak_rss_bytes(),
        "cpuTimeUs": (time.process_time_ns() - cpu_started_ns) / 1_000.0,
        "errorCount": 0,
    }
    if args.variant == "candidate-durable-local-audit":
        audit_path = run_dir / "audit.jsonl"
        records = [
            line for line in audit_path.read_text(encoding="utf-8").splitlines() if line
        ]
        if len(records) != call_count:
            raise RuntimeError(
                f"audit record count {len(records)} differs from {call_count}"
            )
        if any(json.loads(line).get("status") != "ok" for line in records):
            raise RuntimeError("durable audit output contains a non-ok record")
        samples.update(
            {
                "auditRecords": len(records),
                "droppedAuditEvents": 0,
                "queueBacklogMax": 0,
                "shutdownDrainUs": shutdown_drain_us,
                "fsyncEnabled": sink.fsync,
            }
        )
    if args.variant == "candidate-streaming":
        samples.update(
            {
                "providerFirstChunkUs": provider_first_chunk_us,
                "firstCallerEventUs": first_caller_event_us,
                "streamCompletionUs": stream_completion_us,
            }
        )

    output_digest_hex = "sha256:" + output_digest.hexdigest()
    return {
        "sdk": "python",
        "variant": args.variant,
        "samples": samples,
        "checks": {
            "pass": len(latencies) == args.observations
            and provider.dispatch_count == call_count,
            "callCount": call_count,
            "providerDispatches": provider.dispatch_count,
            "outputDigest": output_digest_hex,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-tree", required=True)
    parser.add_argument("--variant", choices=sorted(SUPPORTED_VARIANTS), required=True)
    parser.add_argument("--warmup", type=int, required=True)
    parser.add_argument("--observations", type=int, required=True)
    parser.add_argument("--run-dir", required=True)
    args = parser.parse_args(argv)
    if args.warmup < 0 or args.observations < 1:
        parser.error("warmup must be non-negative and observations must be positive")
    try:
        result = asyncio.run(run_worker(args))
    except Exception as error:  # noqa: BLE001 - process failure is part of the smoke gate
        print(f"G5d Python worker failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
