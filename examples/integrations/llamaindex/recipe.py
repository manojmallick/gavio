"""Run LlamaIndex instrumentation locally and print privacy-safe event facts."""

from __future__ import annotations

import json

from llama_index.core.instrumentation import get_dispatcher
from llama_index.core.instrumentation.events.agent import AgentToolCallEvent
from llama_index.core.llms import MockLLM
from llama_index.core.tools.types import ToolMetadata

from gavio.frameworks.llamaindex import GavioLlamaIndexEventHandler


def main() -> None:
    handler = GavioLlamaIndexEventHandler()
    dispatcher = get_dispatcher()
    dispatcher.add_event_handler(handler)

    answer = MockLLM(max_tokens=12).complete("A private example prompt is handled locally.")
    dispatcher.event(
        AgentToolCallEvent(
            span_id="demo-tool-span",
            arguments='{"query":"private tool arguments"}',
            tool=ToolMetadata(name="search_docs", description="Search documentation"),
        )
    )

    assert answer.text
    records = handler.records
    assert any(record["eventType"] == "llm.completion.end" for record in records)
    assert any(record["eventType"] == "agent.tool_call" for record in records)
    serialized = json.dumps(records)
    assert "A private example prompt" not in serialized
    assert "private tool arguments" not in serialized
    print(
        json.dumps(
            {
                "llmLifecycleCaptured": any(
                    record["eventType"] == "llm.completion.end" for record in records
                ),
                "toolCallMetadataCaptured": any(
                    record["eventType"] == "agent.tool_call" for record in records
                ),
                "rawContentExported": False,
                "records": records,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
