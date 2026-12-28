"""Scripted-by-default vLLM/TGI adapter walkthrough with optional live mode."""

from __future__ import annotations

import asyncio
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from gavio import Gateway, Provider
from gavio.providers import TGIAdapter, VLLMAdapter

MODEL = os.environ.get("GAVIO_SELF_HOSTED_MODEL", "fixture-chat-model")
ENGINE = os.environ.get("GAVIO_SELF_HOSTED_ENGINE", "vllm").lower()
MESSAGES = [
    {"role": "system", "content": "Answer clearly and briefly."},
    {"role": "user", "content": "Give one practical tip for debugging an agent tool call."},
]


class ScriptedServer:
    """Local Chat Completions-shaped test server. It never calls an LLM."""

    def __init__(self) -> None:
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200 if self.path == "/health" else 404)
                self.end_headers()

            def do_POST(self) -> None:
                if self.path != "/v1/chat/completions":
                    self.send_response(404)
                    self.end_headers()
                    return
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                body = json.dumps({
                    "id": "scripted-local-call",
                    "model": "fixture-chat-model-v2",
                    "choices": [{
                        "index": 0,
                        "message": {"role": "assistant", "content": "Keep the tool schema and tool result visible in the trace."},
                        "finish_reason": "stop",
                    }],
                    "usage": {"prompt_tokens": 31, "completion_tokens": 13, "total_tokens": 44},
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("x-request-id", "scripted-self-hosted-request")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args: Any) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self) -> ScriptedServer:
        self.thread.start()
        return self

    def __exit__(self, *_args: Any) -> None:
        self.server.shutdown()
        self.thread.join(timeout=1)
        self.server.server_close()


async def run(base_url: str, live: bool) -> None:
    if ENGINE not in {"vllm", "tgi"}:
        raise SystemExit("GAVIO_SELF_HOSTED_ENGINE must be 'vllm' or 'tgi'")
    adapter_type = VLLMAdapter if ENGINE == "vllm" else TGIAdapter
    adapter = adapter_type(
        base_url=base_url,
        api_key=os.environ.get(f"{ENGINE.upper()}_API_KEY", "") if not live else None,
        timeout_seconds=30,
    )
    gateway = Gateway.builder().adapter(adapter).model(MODEL).build()
    response = await gateway.complete(MESSAGES, max_tokens=64)
    print(json.dumps({
        "mode": "self-hosted-live" if live else "scripted-local",
        "provider": response.provider,
        "model": response.model,
        "modelVersion": response.model_version,
        "responseContent": response.content,
        "usage": {
            "promptTokens": response.usage.prompt_tokens,
            "completionTokens": response.usage.completion_tokens,
            "totalTokens": response.usage.total_tokens,
        },
        "usageBasis": response.metadata.get("usageBasis"),
        "costAssessment": response.metadata.get("gavioCostAssessment"),
        "providerRequestId": response.metadata.get("providerRequestId"),
        "endpointRegions": [region.to_dict() for region in adapter.endpoint_regions],
    }, indent=2))


def main() -> None:
    live = os.environ.get("GAVIO_SELF_HOSTED_LIVE") == "1"
    if live:
        default_port = "8000" if ENGINE == "vllm" else "8080"
        base_url = os.environ.get(f"{ENGINE.upper()}_BASE_URL", f"http://localhost:{default_port}")
        asyncio.run(run(base_url, True))
        return
    with ScriptedServer() as server:
        asyncio.run(run(server.base_url, False))


if __name__ == "__main__":
    main()
