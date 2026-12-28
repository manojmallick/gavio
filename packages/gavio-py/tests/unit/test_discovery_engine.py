"""Tests for gavio-py DiscoveryEngineAdapter, grounding metadata, and Gateway PII/audit."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gavio import Gateway, GavioRequest, Provider
from gavio.interceptors.audit import AuditInterceptor, AuditSink, verify_chain
from gavio.interceptors.pii import PiiGuard, PiiMode, default_scanners
from gavio.providers import DiscoveryEngineAdapter, build_adapter
from gavio.providers.discovery_engine import (
    extract_grounding_metadata,
    from_provider_response,
    to_provider_payload,
)

VECTOR_PATH = (
    Path(__file__).resolve().parents[4]
    / "test-vectors"
    / "provider-adapters"
    / "discovery-engine.json"
)
VECTORS = json.loads(VECTOR_PATH.read_text())


def test_provider_registry_and_gateway_defaults() -> None:
    assert isinstance(build_adapter(Provider.DISCOVERY_ENGINE), DiscoveryEngineAdapter)
    gateway = Gateway.builder().provider(Provider.DISCOVERY_ENGINE).build()
    assert gateway.provider_name == "discovery_engine"
    assert gateway.model == "discovery_engine"


@pytest.mark.parametrize("case", VECTORS["requestCases"], ids=lambda case: case["id"])
def test_shared_request_vectors(case: dict[str, Any]) -> None:
    request = GavioRequest(
        messages=case["messages"],
        model="discovery_engine",
        provider=Provider.DISCOVERY_ENGINE,
    )
    options = case["options"]
    assert to_provider_payload(
        request,
        mode=options["mode"],
        include_citations=options["includeCitations"],
        ignore_adversarial_query=options["ignoreAdversarialQuery"],
        page_size=options["pageSize"],
    ) == case["expectedPayload"]


@pytest.mark.parametrize("case", VECTORS["responseCases"], ids=lambda case: case["id"])
def test_shared_response_vectors(case: dict[str, Any]) -> None:
    completion = from_provider_response(case["payload"], case["promptText"])
    assert completion.content == case["expectedContent"]
    assert completion.usage_basis == "estimated-from-text"
    assert extract_grounding_metadata(case["payload"]) == case["expectedGrounding"]


def test_builds_answer_payload_with_preamble() -> None:
    req = GavioRequest(
        messages=[
            {"role": "system", "content": "Only cite verified EU regulations."},
            {"role": "user", "content": "What does NIS2 Article 23 require?"},
        ],
        model="eu-compliance-search-engine",
        provider="discovery_engine",
    )
    assert to_provider_payload(req, mode="answer") == {
        "query": {"text": "What does NIS2 Article 23 require?"},
        "answerGenerationSpec": {
            "includeCitations": True,
            "ignoreAdversarialQuery": True,
            "promptSpec": {"preamble": "Only cite verified EU regulations."},
        },
    }


def test_builds_search_payload() -> None:
    req = GavioRequest(
        messages=[{"role": "user", "content": "WBSO 2026 rate"}],
        model="eu-compliance-search-engine",
        provider="discovery_engine",
    )
    assert to_provider_payload(req, mode="search", page_size=3) == {
        "query": "WBSO 2026 rate",
        "pageSize": 3,
        "contentSearchSpec": {
            "snippetSpec": {"returnSnippet": True},
            "summarySpec": {
                "summaryResultCount": 3,
                "includeCitations": True,
                "ignoreAdversarialQuery": True,
            },
        },
    }


def test_parses_answer_and_extracts_grounding() -> None:
    raw = {
        "answer": {
            "state": "SUCCEEDED",
            "answerText": "NIS2 Art. 23 requires 24h warning and 72h notification [1].",
            "citations": [{"startIndex": "0", "endIndex": "58", "sources": [{"referenceId": "0"}]}],
            "references": [
                {
                    "chunkInfo": {
                        "documentMetadata": {
                            "document": "nis2-art-23",
                            "title": "NIS2 Article 23",
                            "uri": "https://eur-lex.europa.eu/nis2",
                        }
                    }
                }
            ],
        }
    }
    completion = from_provider_response(raw, "NIS2 Art. 23?")
    assert "24h warning" in completion.content
    assert completion.usage.total_tokens > 0

    grounding = extract_grounding_metadata(raw)
    assert grounding["mode"] == "answer"
    assert grounding["state"] == "SUCCEEDED"
    assert grounding["citationCount"] == 1
    assert grounding["references"][0]["title"] == "NIS2 Article 23"


@pytest.mark.asyncio
async def test_health_check_and_url_headers() -> None:
    adapter = DiscoveryEngineAdapter(
        project_id="my-project-1487700938015",
        engine_id="eu-compliance-search-engine",
        access_token="tok-123",
    )
    assert adapter.url("answer").endswith(
        "/projects/my-project-1487700938015/locations/global/collections/default_collection"
        "/engines/eu-compliance-search-engine/servingConfigs/default_search:answer"
    )
    assert adapter.headers("tok-123") == {
        "Authorization": "Bearer tok-123",
        "X-Goog-User-Project": "my-project-1487700938015",
    }
    assert await adapter.health_check() is True
    assert await DiscoveryEngineAdapter(project_id="p").health_check() is False


@pytest.mark.asyncio
async def test_gateway_redacts_dutch_pii_and_records_audit_chain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    async def fake_post_json(
        url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float = 30.0
    ) -> dict[str, Any]:
        captured["url"] = url
        captured["body"] = json.dumps(payload)
        captured["headers"] = headers
        return {
            "answer": {
                "state": "SUCCEEDED",
                "answerText": "WBSO requires 10-day S&O hours administration [1].",
                "citations": [{"startIndex": "0", "endIndex": "48"}],
                "references": [
                    {
                        "chunkInfo": {
                            "documentMetadata": {
                                "document": "wbso-eligibility-audit",
                                "title": "RVO WBSO Technical Bottlenecks & 10-Day Audit Trail",
                            }
                        }
                    }
                ],
            }
        }

    monkeypatch.setattr("gavio.providers.discovery_engine.post_json", fake_post_json)

    records = []

    class _ListSink(AuditSink):
        async def write(self, rec: Any) -> None:
            records.append(rec)

    adapter = DiscoveryEngineAdapter(
        project_id="my-project-1487700938015",
        engine_id="eu-compliance-search-engine",
        token_provider=lambda: "live-oauth-token",
    )
    gw = (
        Gateway.builder()
        .adapter(adapter)
        .model("eu-compliance-search-engine")
        .use(PiiGuard(scanners=default_scanners(), mode=PiiMode.REDACT))
        .use(AuditInterceptor(sink=_ListSink(), hash_chain=True))
        .build()
    )

    resp = await gw.complete(
        messages=[
            {
                "role": "user",
                "content": "Check WBSO 10-day rules for BSN 111222333 and email sara@payflow.nl.",
            }
        ]
    )

    assert captured["headers"]["Authorization"] == "Bearer live-oauth-token"
    assert "111222333" not in captured["body"]
    assert "sara@payflow.nl" not in captured["body"]
    assert "[BSN_1]" in captured["body"]
    assert "[EMAIL_1]" in captured["body"]
    assert resp.provider == "discovery_engine"
    assert resp.metadata["usageBasis"] == "estimated-from-text"
    assert resp.metadata["gavioCostAssessment"]["status"] == "unknown"
    assert resp.metadata["grounding"]["citationCount"] == 1
    assert len(records) == 1
    assert verify_chain(records) is True
