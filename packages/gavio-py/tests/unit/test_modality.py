"""Tests for image PII detection — ModalityGuard (F-SEC-09)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gavio import Gateway, GavioRequest, GavioResponse, ModalitySecurityError, PdfInput
from gavio.exceptions import ConfigurationError, PiiBlockedError
from gavio.interceptors.audit import AuditRecord
from gavio.interceptors.audit.interceptor import AuditInterceptor
from gavio.interceptors.audit.sink import AuditSink
from gavio.interceptors.pii import (
    ModalityGuard,
    ModalityRegion,
    ModalityScanner,
    ModalityScanResult,
    PdfMasker,
    PdfModalityScanner,
)
from gavio.providers.mock import MockProvider

# repo_root/packages/gavio-py/tests/unit/test_modality.py -> repo_root/test-vectors
_VECTORS = Path(__file__).resolve().parents[4] / "test-vectors"
_IMG = b"\x01\x02\x03"


class _CollectingSink(AuditSink):
    def __init__(self) -> None:
        self.records: list[AuditRecord] = []

    async def write(self, record: AuditRecord) -> None:
        self.records.append(record)


class _StubScanner(ModalityScanner):
    def __init__(self, text: str = "", entity_types: list[str] | None = None) -> None:
        self._text = text
        self._types = entity_types or []

    @property
    def name(self) -> str:
        return "stub"

    def scan(self, image: bytes) -> ModalityScanResult:
        return ModalityScanResult(text=self._text, entity_types=list(self._types))


class _VectorPdfScanner(PdfModalityScanner):
    def __init__(self, case: dict) -> None:
        self.case = case

    @property
    def name(self) -> str:
        return "vector-pdf"

    def scan_pdf(self, pdf: PdfInput) -> ModalityScanResult:
        return ModalityScanResult(
            text=self.case["ocrText"],
            entity_types=list(self.case["entityTypes"]),
            regions=[
                ModalityRegion(
                    page_index=region["pageIndex"],
                    x=region["x"],
                    y=region["y"],
                    width=region["width"],
                    height=region["height"],
                    text_start=region.get("textStart"),
                    text_end=region.get("textEnd"),
                    entity_type=region.get("entityType"),
                )
                for region in self.case["regions"]
            ],
        )


class _VectorPdfMasker(PdfMasker):
    def __init__(self, case: dict) -> None:
        self.case = case
        self.regions: list[ModalityRegion] = []

    def mask(self, pdf: PdfInput, regions: list[ModalityRegion]) -> bytes:
        self.regions = regions
        expected = self.case["maskedBytesHex"]
        return bytes.fromhex(expected) if expected is not None else pdf.content


class _CapturingProvider(MockProvider):
    def __init__(self) -> None:
        super().__init__(response="ok")
        self.received: list[bytes] = []

    @property
    def supports_pdfs(self) -> bool:
        return True

    async def complete(self, request: GavioRequest) -> GavioResponse:
        self.received = [pdf.content for pdf in request.pdfs]
        return await super().complete(request)


def _gw(scanner: ModalityScanner, sink: AuditSink, on_detect: str = "tag") -> Gateway:
    return (
        Gateway.builder()
        .adapter(MockProvider(response="ok"))
        .model("mock")
        .use(AuditInterceptor(sink))
        .use(ModalityGuard([scanner], on_detect=on_detect))
        .build()
    )


async def _detect(scanner: ModalityScanner) -> list[str]:
    sink = _CollectingSink()
    await _gw(scanner, sink).complete(messages=[{"role": "user", "content": "q"}], images=[_IMG])
    return sorted(sink.records[0].pii_entity_types)


async def test_records_ocr_text_pii() -> None:
    assert await _detect(_StubScanner("contact jan.devries@example.com")) == ["EMAIL"]


async def test_records_direct_face_detection() -> None:
    assert await _detect(_StubScanner("", ["FACE"])) == ["FACE"]


async def test_unions_text_and_direct() -> None:
    assert await _detect(_StubScanner("mail a@b.com", ["FACE"])) == ["EMAIL", "FACE"]


async def test_clean_image_records_nothing() -> None:
    assert await _detect(_StubScanner("a sunset over the mountains")) == []


async def test_noop_without_images() -> None:
    sink = _CollectingSink()
    await _gw(_StubScanner("", ["FACE"]), sink).complete(
        messages=[{"role": "user", "content": "q"}]
    )
    assert sink.records[0].pii_entity_types == []


async def test_block_raises_pii_blocked_error() -> None:
    sink = _CollectingSink()
    gw = _gw(_StubScanner("", ["FACE"]), sink, on_detect="block")
    with pytest.raises(PiiBlockedError):
        await gw.complete(messages=[{"role": "user", "content": "q"}], images=[_IMG])


def _load_image_vectors() -> list[dict]:
    return json.loads((_VECTORS / "pii" / "image-detection.json").read_text())["cases"]


@pytest.mark.parametrize("case", _load_image_vectors(), ids=lambda c: c["id"])
async def test_image_detection_vectors(case: dict) -> None:
    detected = await _detect(_StubScanner(case["ocrText"], case["entityTypes"]))
    assert detected == case["expectedTypes"], (
        f"{case['id']}: expected {case['expectedTypes']}, got {detected}"
    )


def _load_pdf_vectors() -> list[dict]:
    return json.loads((_VECTORS / "pii" / "pdf-region-masking.json").read_text())["cases"]


def _load_incomplete_pdf_vectors() -> list[dict]:
    return json.loads(
        (_VECTORS / "pii" / "pdf-incomplete-region-coverage.json").read_text()
    )["cases"]


@pytest.mark.parametrize("case", _load_pdf_vectors(), ids=lambda c: c["id"])
async def test_pdf_masking_vectors_reach_adapter_with_expected_bytes(case: dict) -> None:
    source = bytes.fromhex(case["inputBytesHex"])
    scanner = _VectorPdfScanner(case)
    masker = _VectorPdfMasker(case)
    provider = _CapturingProvider()
    gateway = (
        Gateway.builder()
        .adapter(provider)
        .model("mock")
        .use(ModalityGuard(
            [],
            on_detect="mask",
            pdf_scanners=[scanner],
            pdf_masker=masker,
        ))
        .build()
    )

    await gateway.complete(
        messages=[{"role": "user", "content": "summarize the document"}],
        pdfs=[PdfInput(source)],
    )

    expected = case["maskedBytesHex"] or case["inputBytesHex"]
    assert provider.received == [bytes.fromhex(expected)]
    expected_regions = [
        {**region, "entityType": entity}
        for region, entity in zip(case["regions"], case["expectedTypes"], strict=False)
    ]
    assert [
        {
            "pageIndex": r.page_index,
            "x": r.x,
            "y": r.y,
            "width": r.width,
            "height": r.height,
            "entityType": r.entity_type,
        }
        for r in masker.regions
    ] == case["expectedRegions"]
    assert len(expected_regions) == len(case["expectedRegions"])


@pytest.mark.parametrize("case", _load_incomplete_pdf_vectors(), ids=lambda c: c["id"])
async def test_pdf_masking_fails_when_any_detection_lacks_a_region(case: dict) -> None:
    class CountingMasker(PdfMasker):
        def __init__(self) -> None:
            self.calls = 0

        def mask(self, pdf: PdfInput, regions: list[ModalityRegion]) -> bytes:
            self.calls += 1
            return b"sanitized"

    provider = _CapturingProvider()
    masker = CountingMasker()
    gateway = (
        Gateway.builder().adapter(provider).model("mock")
        .use(ModalityGuard(
            [], on_detect="mask", pdf_scanners=[_VectorPdfScanner(case)], pdf_masker=masker,
        )).build()
    )
    with pytest.raises(ModalitySecurityError):
        await gateway.complete(
            messages=[{"role": "user", "content": "q"}],
            pdfs=[PdfInput(bytes.fromhex(case["inputBytesHex"]))],
        )
    assert masker.calls == 0
    assert provider.received == []


async def test_pdf_masking_fails_closed_before_adapter_dispatch() -> None:
    case = _load_pdf_vectors()[0]
    source = bytes.fromhex(case["inputBytesHex"])
    provider = _CapturingProvider()
    no_scanner = (
        Gateway.builder().adapter(provider).model("mock")
        .use(ModalityGuard([], on_detect="tag")).build()
    )
    with pytest.raises(ModalitySecurityError):
        await no_scanner.complete(
            messages=[{"role": "user", "content": "q"}], pdfs=[PdfInput(source)]
        )
    assert provider.received == []

    with pytest.raises(ModalitySecurityError):
        ModalityGuard([], on_detect="mask")

    scanner = _VectorPdfScanner(case)
    bad_cases = [
        ModalityScanResult(
            text="contact alice@example.test",
            regions=[ModalityRegion(0, 1.2, 0.1, 0.2, 0.04, text_start=8, text_end=26)],
        ),
        ModalityScanResult(
            text="contact alice@example.test",
            regions=[ModalityRegion(0, True, 0.1, 0.2, 0.04, text_start=8, text_end=26)],
        ),
        ModalityScanResult(text="contact alice@example.test"),
    ]
    for bad_result in bad_cases:
        class BadScanner(PdfModalityScanner):
            @property
            def name(self) -> str:
                return "bad-vector"

            def scan_pdf(
                self, pdf: PdfInput, result: ModalityScanResult = bad_result
            ) -> ModalityScanResult:
                return result

        bad_provider = _CapturingProvider()
        gateway = (
            Gateway.builder().adapter(bad_provider).model("mock")
            .use(ModalityGuard(
                [], on_detect="mask", pdf_scanners=[BadScanner()],
                pdf_masker=_VectorPdfMasker(case),
            )).build()
        )
        with pytest.raises(ModalitySecurityError):
            await gateway.complete(
                messages=[{"role": "user", "content": "q"}], pdfs=[PdfInput(source)]
            )
        assert bad_provider.received == []

    class UnchangedMasker(PdfMasker):
        def mask(self, pdf: PdfInput, regions: list[ModalityRegion]) -> bytes:
            return pdf.content

    bad_provider = _CapturingProvider()
    gateway = (
        Gateway.builder().adapter(bad_provider).model("mock")
        .use(ModalityGuard(
            [], on_detect="mask", pdf_scanners=[scanner], pdf_masker=UnchangedMasker(),
        )).build()
    )
    with pytest.raises(ModalitySecurityError):
        await gateway.complete(messages=[{"role": "user", "content": "q"}], pdfs=[PdfInput(source)])
    assert bad_provider.received == []

    image_provider = _CapturingProvider()
    image_gateway = (
        Gateway.builder().adapter(image_provider).model("mock")
        .use(ModalityGuard(
            [_StubScanner(entity_types=["EMAIL"])],
            on_detect="mask",
            pdf_masker=_VectorPdfMasker(case),
        )).build()
    )
    with pytest.raises(ModalitySecurityError):
        await image_gateway.complete(messages=[{"role": "user", "content": "q"}], images=[_IMG])
    assert image_provider.received == []


async def test_pdf_dispatch_requires_explicit_adapter_support() -> None:
    gateway = Gateway.builder().adapter(MockProvider(response="ok")).model("mock").build()
    with pytest.raises(ConfigurationError):
        await gateway.complete(
            messages=[{"role": "user", "content": "q"}],
            pdfs=[PdfInput(bytes.fromhex(_load_pdf_vectors()[0]["inputBytesHex"]))],
        )
