"""Offline-by-default Bedrock Converse walkthrough with an explicit live opt-in."""

from __future__ import annotations

import asyncio
import json
import os

from gavio import Gateway, Provider
from gavio.providers.bedrock import to_provider_payload
from gavio.request import GavioRequest

MODEL = os.environ.get("BEDROCK_MODEL_ID", "anthropic.claude-3-5-haiku-20241022-v1:0")
MESSAGES = [
    {"role": "system", "content": "Answer clearly and briefly."},
    {"role": "user", "content": "What information should an LLM audit record omit?"},
]


async def main() -> None:
    request = GavioRequest(
        messages=MESSAGES,
        model=MODEL,
        provider=Provider.BEDROCK,
        residency="eu",
    )
    if os.environ.get("GAVIO_BEDROCK_LIVE") != "1":
        print("Offline preview. No LLM provider was called.")
        print(json.dumps(to_provider_payload(request), indent=2))
        print("Set GAVIO_BEDROCK_LIVE=1 to explicitly enable a real request.")
        return

    gateway = Gateway.builder().provider(Provider.BEDROCK).model(MODEL).build()
    response = await gateway.complete(MESSAGES, residency="eu")
    print(response.content)
    print(json.dumps({
        "provider": response.provider,
        "model": response.model,
        "modelVersion": response.model_version,
        "usage": response.usage.to_dict(),
        "usageBasis": response.metadata.get("usageBasis"),
        "costAssessment": response.metadata.get("gavioCostAssessment"),
        "providerRequestId": response.metadata.get("providerRequestId"),
    }, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
