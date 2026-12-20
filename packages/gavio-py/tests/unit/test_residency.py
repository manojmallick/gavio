"""F-RES-01 shared vectors and fail-closed gateway behavior."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gavio import Gateway
from gavio.exceptions import ProviderUnavailableError, ResidencyPolicyBlockedError
from gavio.interceptors.audit import AuditInterceptor, AuditSink
from gavio.interceptors.reliability import FallbackChain
from gavio.providers.mock import MockProvider
from gavio.residency import EndpointRegion, evaluate_residency

_VECTORS = Path(__file__).resolve().parents[4] / "test-vectors" / "residency" / "residency.json"


class _MemoryAuditSink(AuditSink):
    def __init__(self) -> None:
        self.records = []

    async def write(self, record):
        self.records.append(record)


class _CountingAdapter(MockProvider):
    def __init__(self, *, regions=(), failure: Exception | None = None, response: str = "ok"):
        super().__init__(response=response)
        self._regions = tuple(regions)
        self.failure = failure
        self.calls = 0

    @property
    def endpoint_regions(self):
        return self._regions

    async def complete(self, request):
        self.calls += 1
        if self.failure is not None:
            raise self.failure
        return await super().complete(request)


def _vectors():
    return json.loads(_VECTORS.read_text())["cases"]


@pytest.mark.parametrize("case", _vectors(), ids=lambda case: case["id"])
def test_shared_residency_vectors(case):
    decision = evaluate_residency(case["requestedResidency"], case["endpointRegions"])
    assert (None if decision is None else decision["allowed"]) is case["allowed"]


async def test_gateway_blocks_unknown_region_and_audits_without_call():
    adapter = _CountingAdapter()
    sink = _MemoryAuditSink()
    gateway = Gateway.builder().adapter(adapter).use(AuditInterceptor(sink)).build()

    with pytest.raises(ResidencyPolicyBlockedError):
        await gateway.complete([{"role": "user", "content": "private prompt"}], residency="eu")

    assert adapter.calls == 0
    record = sink.records[0]
    assert record.status == "blocked"
    assert record.data_residency[0]["outcome"] == "deny"
    assert record.data_residency[0]["endpointRegions"] == []
    assert "private prompt" not in record.to_json()


async def test_dry_run_records_would_block_and_does_not_send():
    adapter = _CountingAdapter()
    sink = _MemoryAuditSink()
    gateway = Gateway.builder().adapter(adapter).dry_run().use(AuditInterceptor(sink)).build()

    with pytest.raises(ResidencyPolicyBlockedError):
        await gateway.complete([{"role": "user", "content": "private prompt"}], residency="eu")

    assert adapter.calls == 0
    assert sink.records[0].status == "blocked"
    assert sink.records[0].data_residency[0]["outcome"] == "would_block"


async def test_fallback_skips_nonmatching_endpoint_and_uses_eu_endpoint():
    eu = EndpointRegion("eu-west-1", "eu")
    us = EndpointRegion("us-east-1", "us")
    primary = _CountingAdapter(regions=(eu,), failure=ProviderUnavailableError("primary down"))
    denied = _CountingAdapter(regions=(us,), response="must not be used")
    allowed = _CountingAdapter(regions=(eu,), response="eu fallback")
    gateway = (
        Gateway.builder()
        .adapter(primary)
        .use(FallbackChain([denied, allowed]))
        .build()
    )

    response = await gateway.complete([{"role": "user", "content": "hi"}], residency="eu")

    assert response.content == "eu fallback"
    assert primary.calls == 1
    assert denied.calls == 0
    assert allowed.calls == 1


async def test_fallback_fails_closed_when_every_endpoint_mismatches():
    eu = EndpointRegion("eu-west-1", "eu")
    us = EndpointRegion("us-east-1", "us")
    primary = _CountingAdapter(regions=(eu,), failure=ProviderUnavailableError("primary down"))
    fallback = _CountingAdapter(regions=(us,))
    gateway = Gateway.builder().adapter(primary).use(FallbackChain([fallback])).build()

    with pytest.raises(ResidencyPolicyBlockedError):
        await gateway.complete([{"role": "user", "content": "hi"}], residency="eu")

    assert fallback.calls == 0
