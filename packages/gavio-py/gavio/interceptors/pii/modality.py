"""Image and PDF PII scanning, tagging, blocking, and fail-closed masking."""

from __future__ import annotations

import io
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from math import isfinite

from ...context import InterceptorContext
from ...exceptions import ModalitySecurityError, PiiBlockedError
from ...request import GavioRequest, PdfInput
from ..base import Interceptor
from .context import ScanContext
from .scanner import PiiScanner
from .scanners import default_scanners


@dataclass(frozen=True, slots=True)
class ModalityRegion:
    """Normalized PII box; page indexes are zero-based and coordinates are in [0, 1]."""

    page_index: int
    x: float
    y: float
    width: float
    height: float
    entity_type: str | None = None
    #: Optional half-open offsets into ``ModalityScanResult.text`` for OCR boxes.
    text_start: int | None = None
    text_end: int | None = None


@dataclass
class ModalityScanResult:
    #: OCR-extracted text (empty when none). Fed to the text PII scanners.
    text: str = ""
    #: Direct detections, one entity type entry per occurrence in mask mode.
    entity_types: list[str] = field(default_factory=list)
    #: Normalized page-relative regions; text spans map OCR matches to boxes.
    regions: list[ModalityRegion] = field(default_factory=list)


class ModalityScanner(ABC):
    """Detects PII in image bytes (F-SEC-09)."""

    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def scan(self, image: bytes) -> ModalityScanResult: ...


class OcrModalityScanner(ModalityScanner):
    """Reference image OCR scanner backed by the optional ``ocr`` extra.

    It extracts image text for the configured text scanners and does not provide
    page-relative boxes, so it cannot be used to mask image or PDF regions.
    """

    def __init__(self, lang: str = "eng") -> None:
        self.lang = lang

    @property
    def name(self) -> str:
        return "ocr"

    def scan(self, image: bytes) -> ModalityScanResult:
        try:
            import pytesseract  # type: ignore[import-not-found]
            from PIL import Image  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - optional extra
            raise RuntimeError(
                "OcrModalityScanner requires the optional 'ocr' extra "
                "(pip install 'gavio[ocr]') for pytesseract + pillow"
            ) from exc
        text = pytesseract.image_to_string(Image.open(io.BytesIO(image)), lang=self.lang)
        return ModalityScanResult(text=text, entity_types=[])


class PdfModalityScanner(ABC):
    """Detects PII in PDF bytes and returns page-relative regions (F-SEC-11)."""

    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def scan_pdf(self, pdf: PdfInput) -> ModalityScanResult: ...


class PdfMasker(ABC):
    """Applies opaque redactions to PDF bytes using normalized page regions."""

    @abstractmethod
    def mask(self, pdf: PdfInput, regions: list[ModalityRegion]) -> bytes: ...


class ModalityGuard(Interceptor):
    """Scan images and PDFs before provider dispatch (F-SEC-09/F-SEC-11)."""

    def __init__(
        self,
        scanners: list[ModalityScanner],
        text_scanners: list[PiiScanner] | None = None,
        on_detect: str = "tag",
        *,
        pdf_scanners: list[PdfModalityScanner] | None = None,
        pdf_masker: PdfMasker | None = None,
    ) -> None:
        if on_detect not in ("tag", "block", "mask"):
            raise ValueError("on_detect must be 'tag', 'block', or 'mask'")
        if on_detect == "mask" and pdf_masker is None:
            raise ModalitySecurityError("on_detect='mask' requires a PDF masker")
        self.scanners = list(scanners)
        self.pdf_scanners = list(pdf_scanners or [])
        self.pdf_masker = pdf_masker
        self.text_scanners = text_scanners if text_scanners is not None else default_scanners()
        self.on_detect = on_detect

    @property
    def name(self) -> str:
        return "modality_guard"

    async def before(self, request: GavioRequest, ctx: InterceptorContext) -> GavioRequest:
        if not request.images and not request.pdfs:
            return request

        found: set[str] = set()
        image_found: set[str] = set()
        pdf_found: dict[int, set[str]] = {}
        pdf_regions: dict[int, list[ModalityRegion]] = {}

        for image in request.images:
            for scanner in self.scanners:
                types, _, _ = self._analyze(scanner.scan(image))
                found.update(types)
                image_found.update(types)

        if request.pdfs and not self.pdf_scanners:
            raise ModalitySecurityError("PDF input cannot be scanned: no PDF scanner is configured")

        for pdf_index, pdf in enumerate(request.pdfs):
            doc_types: set[str] = set()
            doc_regions: list[ModalityRegion] = []
            for scanner in self.pdf_scanners:
                result = scanner.scan_pdf(pdf)
                if self.on_detect == "mask":
                    _validate_regions(result)
                types, regions, uncovered = self._analyze(result)
                if self.on_detect == "mask" and uncovered:
                    raise ModalitySecurityError(
                        "PII detections lack complete mask regions for: "
                        f"{', '.join(sorted(uncovered))}"
                    )
                found.update(types)
                doc_types.update(types)
                doc_regions.extend(regions)
            pdf_found[pdf_index] = doc_types
            pdf_regions[pdf_index] = _deduplicate_regions(doc_regions)

        if found:
            ctx.record_pii(sorted(found))
        if self.on_detect == "block" and found:
            raise PiiBlockedError(sorted(found))
        if self.on_detect != "mask" or not found:
            return request
        if image_found:
            raise ModalitySecurityError("image PII was detected but this guard has no image masker")

        masked = list(request.pdfs)
        for pdf_index, types in pdf_found.items():
            if not types:
                continue
            regions = [
                region
                for region in pdf_regions.get(pdf_index, [])
                if region.entity_type is not None and region.entity_type in types
            ]
            covered_types = {region.entity_type for region in regions}
            missing = sorted(types - covered_types)
            if missing:
                raise ModalitySecurityError(
                    f"PII detections lack valid mask regions for: {', '.join(missing)}"
                )
            try:
                assert self.pdf_masker is not None
                content = self.pdf_masker.mask(request.pdfs[pdf_index], regions)
                if not isinstance(content, (bytes, bytearray)) or not content:
                    raise ModalitySecurityError("PDF masker returned empty or unchanged bytes")
                if bytes(content) == request.pdfs[pdf_index].content:
                    raise ModalitySecurityError("PDF masker returned empty or unchanged bytes")
                masked[pdf_index] = PdfInput(bytes(content))
            except ModalitySecurityError:
                raise
            except Exception as exc:
                raise ModalitySecurityError("PDF masking failed before provider dispatch") from exc
        return request.copy_with_pdfs(masked)

    def _analyze(
        self, result: ModalityScanResult
    ) -> tuple[set[str], list[ModalityRegion], set[str]]:
        direct_types = [entity_type.strip() for entity_type in result.entity_types]
        found = set(direct_types)
        uncovered: set[str] = set()
        regions: list[ModalityRegion] = []
        for region in result.regions:
            if region.entity_type and region.entity_type.strip():
                entity_type = region.entity_type.strip()
                found.add(entity_type)
                regions.append(
                    ModalityRegion(
                        region.page_index, region.x, region.y, region.width, region.height,
                        entity_type, region.text_start, region.text_end,
                    )
                )
        direct_counts: dict[str, int] = {}
        region_counts: dict[str, int] = {}
        for entity_type in direct_types:
            direct_counts[entity_type] = direct_counts.get(entity_type, 0) + 1
        for region in regions:
            if region.entity_type is not None:
                region_counts[region.entity_type] = region_counts.get(region.entity_type, 0) + 1
        for entity_type, count in direct_counts.items():
            if region_counts.get(entity_type, 0) < count:
                uncovered.add(entity_type)
        if not result.text:
            return found, regions, uncovered

        for scanner in self.text_scanners:
            matches = scanner.scan(result.text, ScanContext())
            if not matches:
                continue
            found.add(scanner.entity_type)
            for match in matches:
                matching_regions: list[ModalityRegion] = []
                for region in result.regions:
                    if (
                        region.text_start is not None
                        and region.text_end is not None
                        and region.text_start < match.end
                        and region.text_end > match.start
                    ):
                        matching_regions.append(region)
                        regions.append(
                            ModalityRegion(
                                region.page_index, region.x, region.y, region.width, region.height,
                                scanner.entity_type, region.text_start, region.text_end,
                            )
                        )
                if not _has_complete_text_coverage(
                    result.text, match.start, match.end, matching_regions
                ):
                    uncovered.add(scanner.entity_type)
        return found, regions, uncovered


def _has_complete_text_coverage(
    text: str, start: int, end: int, regions: list[ModalityRegion]
) -> bool:
    for offset in range(start, end):
        if text[offset].isspace():
            continue
        if not any(
            region.text_start is not None
            and region.text_end is not None
            and region.text_start <= offset < region.text_end
            for region in regions
        ):
            return False
    return True


def _validate_regions(result: ModalityScanResult) -> None:
    if any(
        not isinstance(entity_type, str) or not entity_type.strip()
        for entity_type in result.entity_types
    ):
        raise ModalitySecurityError("PDF scanner returned an invalid direct entity type")
    for region in result.regions:
        values = (region.x, region.y, region.width, region.height)
        if (
            not isinstance(region.page_index, int)
            or isinstance(region.page_index, bool)
            or region.page_index < 0
            or any(
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not isfinite(value)
                for value in values
            )
            or region.x < 0
            or region.y < 0
            or region.width <= 0
            or region.height <= 0
            or region.x + region.width > 1
            or region.y + region.height > 1
            or ((region.text_start is None) != (region.text_end is None))
            or (
                region.text_start is not None
                and (
                    not isinstance(region.text_start, int)
                    or isinstance(region.text_start, bool)
                    or not isinstance(region.text_end, int)
                    or isinstance(region.text_end, bool)
                    or region.text_start < 0
                    or region.text_end <= region.text_start
                    or region.text_end > len(result.text)
                )
            )
            or (region.entity_type is not None and not region.entity_type.strip())
        ):
            raise ModalitySecurityError("PDF scanner returned an invalid normalized region")


def _deduplicate_regions(regions: list[ModalityRegion]) -> list[ModalityRegion]:
    seen: set[tuple[object, ...]] = set()
    result: list[ModalityRegion] = []
    for region in regions:
        key = (
            region.page_index, region.x, region.y, region.width, region.height, region.entity_type,
        )
        if key not in seen:
            seen.add(key)
            result.append(region)
    return result
