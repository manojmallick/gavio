"""Request-level residency enforcement and metadata-only audit evidence."""

from __future__ import annotations

import asyncio

from gavio import EndpointRegion, Gateway, ResidencyPolicyBlockedError, with_endpoint_regions
from gavio.interceptors.audit import AuditInterceptor, AuditSink
from gavio.interceptors.audit.record import AuditRecord
from gavio.providers.mock import MockProvider


class MemorySink(AuditSink):
    def __init__(self) -> None:
        self.records: list[AuditRecord] = []

    async def write(self, record: AuditRecord) -> None:
        self.records.append(record)


async def main() -> None:
    sink = MemorySink()
    eu_adapter = with_endpoint_regions(
        MockProvider(response="processed in EU"),
        [EndpointRegion("eu-west-1", "eu")],
    )
    us_adapter = with_endpoint_regions(
        MockProvider(response="must not be returned"),
        [EndpointRegion("us-east-1", "us")],
    )
    messages = [{"role": "user", "content": "process this request"}]

    eu_gateway = Gateway.builder().adapter(eu_adapter).use(AuditInterceptor(sink)).build()
    response = await eu_gateway.complete(messages, residency="eu")
    print(f"EU request: {response.content}")
    print(f"EU audit decision: {sink.records[-1].data_residency[0]}")

    us_gateway = Gateway.builder().adapter(us_adapter).use(AuditInterceptor(sink)).build()
    try:
        await us_gateway.complete(messages, residency="eu")
    except ResidencyPolicyBlockedError as error:
        record = sink.records[-1]
        print(f"US request blocked before provider call: {error.reason}")
        print(f"Blocked audit status: {record.status}")
        print(f"Blocked audit decision: {record.data_residency[0]}")


if __name__ == "__main__":
    asyncio.run(main())
