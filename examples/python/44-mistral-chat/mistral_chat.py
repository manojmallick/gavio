"""Offline-by-default Mistral Chat Completions and token-accounting walkthrough."""

from __future__ import annotations

import asyncio
import json
import os

from gavio import Gateway, GavioRequest, MistralAdapter, Provider
from gavio.providers.mistral import to_provider_payload

MODEL = os.environ.get("MISTRAL_MODEL", "mistral-small-latest")
REGION = os.environ.get("MISTRAL_REGION", "global").lower()
MESSAGES = [
    {"role": "system", "content": "Answer clearly and briefly."},
    {"role": "user", "content": "Give one practical tip for debugging an agent tool call."},
]


async def main() -> None:
    adapter = MistralAdapter(region=REGION)  # reads MISTRAL_API_KEY only when a request is made
    request = GavioRequest(messages=MESSAGES, model=MODEL, provider=Provider.MISTRAL)
    if os.environ.get("GAVIO_MISTRAL_LIVE") != "1":
        print("Offline preview. No LLM provider was called.")
        print(json.dumps({
            "endpointRegions": [region.to_dict() for region in adapter.endpoint_regions],
            "request": to_provider_payload(request),
        }, indent=2))
        print("Set GAVIO_MISTRAL_LIVE=1 to explicitly enable a real request.")
        return

    gateway = Gateway.builder().adapter(adapter).model(MODEL).build()
    response = await gateway.complete(MESSAGES)
    print(json.dumps({
        "provider": response.provider,
        "model": response.model,
        "modelVersion": response.model_version,
        "usage": {
            "promptTokens": response.usage.prompt_tokens,
            "completionTokens": response.usage.completion_tokens,
            "totalTokens": response.usage.total_tokens,
        },
        "usageBasis": response.metadata.get("usageBasis"),
        "costAssessment": response.metadata.get("gavioCostAssessment"),
        "providerRequestId": response.metadata.get("providerRequestId"),
    }, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
