"""Run a LangChain chat-model call through Gavio's offline mock Gateway."""

from __future__ import annotations

from langchain_core.messages import HumanMessage

from gavio import Gateway
from gavio.frameworks.langchain import GavioChatModel
from gavio.interceptors.audit import AuditInterceptor
from gavio.providers.mock import MockProvider


def main() -> None:
    gateway = (
        Gateway.builder()
        .model("langchain-offline")
        .adapter(MockProvider(response="Gavio governed this LangChain call."))
        .use(AuditInterceptor())
        .build()
    )
    model = GavioChatModel(
        gateway=gateway,
        model_name="langchain-offline",
        agent_id="langchain-demo",
        session_id="offline-session",
        metadata={"tenant": "example", "feature": "framework-integration"},
    )
    response = model.invoke([HumanMessage(content="Show the governed model path.")])
    print(response.content)
    print({"usage": response.usage_metadata, "gavio": response.response_metadata["gavio"]})


if __name__ == "__main__":
    main()
