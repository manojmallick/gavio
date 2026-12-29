"""Run a small LangGraph state graph whose model call passes through Gavio."""

from __future__ import annotations

from langchain_core.messages import BaseMessage, HumanMessage
from langgraph.graph import END, START, MessagesState, StateGraph

from gavio import Gateway
from gavio.frameworks.langchain import GavioChatModel
from gavio.interceptors.audit import AuditInterceptor
from gavio.providers.mock import MockProvider


def main() -> None:
    gateway = (
        Gateway.builder()
        .model("langgraph-offline")
        .adapter(MockProvider(response="Gavio governed this LangGraph call."))
        .use(AuditInterceptor())
        .build()
    )
    model = GavioChatModel(
        gateway=gateway,
        model_name="langgraph-offline",
        agent_id="langgraph-demo",
        session_id="offline-session",
        metadata={"tenant": "example", "feature": "framework-integration"},
    )

    def call_model(state: MessagesState) -> dict[str, list[BaseMessage]]:
        return {"messages": [model.invoke(state["messages"])]}

    graph = StateGraph(MessagesState)
    graph.add_node("gavio_model", call_model)
    graph.add_edge(START, "gavio_model")
    graph.add_edge("gavio_model", END)
    result = graph.compile().invoke(
        {"messages": [HumanMessage(content="Show the governed graph path.")]}
    )
    answer = result["messages"][-1]
    print(answer.content)
    print({"usage": answer.usage_metadata, "gavio": answer.response_metadata["gavio"]})


if __name__ == "__main__":
    main()
