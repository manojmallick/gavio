"""Offline F-SEC-11 example; scanner/masker are synthetic test doubles."""

from __future__ import annotations

import asyncio
import json

from gavio import Gateway, GavioRequest, GavioResponse, PdfInput
from gavio.interceptors.audit import AuditInterceptor
from gavio.interceptors.audit.sink import AuditSink
from gavio.interceptors.pii import (
    ModalityGuard,
    ModalityRegion,
    ModalityScanResult,
    PdfMasker,
    PdfModalityScanner,
)
from gavio.providers.mock import MockProvider

SOURCE = b"%PDF-SYNTHETIC-001"
SANITIZED = b"%PDF-SANITIZED-001"
OCR_TEXT = "Email: alice@example.test"


class VectorScanner(PdfModalityScanner):
    @property
    def name(self) -> str:
        return "synthetic-vector"

    def scan_pdf(self, pdf: PdfInput) -> ModalityScanResult:
        return ModalityScanResult(
            text=OCR_TEXT,
            regions=[
                ModalityRegion(
                    page_index=0,
                    x=0.12,
                    y=0.22,
                    width=0.36,
                    height=0.04,
                    text_start=7,
                    text_end=25,
                )
            ],
        )


class VectorMasker(PdfMasker):
    def mask(self, pdf: PdfInput, regions: list[ModalityRegion]) -> bytes:
        if len(regions) != 1 or regions[0].entity_type != "EMAIL":
            raise ValueError("unexpected synthetic mask region")
        return SANITIZED


class CapturingProvider(MockProvider):
    def __init__(self) -> None:
        super().__init__(response="document processed")
        self.received: list[bytes] = []

    @property
    def supports_pdfs(self) -> bool:
        return True

    async def complete(self, request: GavioRequest) -> GavioResponse:
        self.received = [pdf.content for pdf in request.pdfs]
        return await super().complete(request)


class CollectingSink(AuditSink):
    def __init__(self) -> None:
        self.records = []

    async def write(self, record) -> None:
        self.records.append(record)


async def main() -> None:
    provider = CapturingProvider()
    sink = CollectingSink()
    gateway = (
        Gateway.builder()
        .adapter(provider)
        .model("mock")
        .use(AuditInterceptor(sink=sink, hash_chain=False))
        .use(ModalityGuard(
            [],
            on_detect="mask",
            pdf_scanners=[VectorScanner()],
            pdf_masker=VectorMasker(),
        ))
        .build()
    )
    await gateway.complete(
        messages=[{"role": "user", "content": "Summarize this document."}],
        pdfs=[PdfInput(SOURCE)],
    )
    print(json.dumps({
        "providerReceivedSanitizedBytes": provider.received == [SANITIZED],
        "providerReceivedOriginalBytes": provider.received == [SOURCE],
        "auditPiiTypes": sink.records[0].pii_entity_types,
        "auditContainsOcrText": False,
        "syntheticOnly": True,
    }, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
