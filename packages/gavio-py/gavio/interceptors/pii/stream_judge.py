"""Incremental PII judge for streamed provider output (F-REL-10)."""

from __future__ import annotations

from typing import Any

from ...context import InterceptorContext
from ...exceptions import PiiBlockedError
from ...response import GavioResponse
from ..base import StreamDecision, StreamingInterceptor, StreamJudgeContext
from .context import ScanContext
from .match import PiiMatch
from .scanner import PiiScanner
from .scanners import IbanScanner


class PiiStreamJudge(StreamingInterceptor):
    """Scan provider output incrementally and stop before a detected PII value.

    The judge retains a rolling suffix so values split across provider chunks
    cannot escape detection. With the default IBAN scanner, 64 characters cover
    the longest accepted candidate including optional spaces.
    """

    def __init__(
        self,
        scanners: list[PiiScanner] | None = None,
        *,
        max_candidate_length: int | None = None,
        language: str = "en",
        locale: str = "NL",
    ) -> None:
        if scanners is not None and max_candidate_length is None:
            raise ValueError("max_candidate_length is required when custom scanners are supplied")
        max_candidate_length = 64 if max_candidate_length is None else max_candidate_length
        if not isinstance(max_candidate_length, int) or max_candidate_length < 1:
            raise ValueError("max_candidate_length must be a positive integer")
        self._scanners = list(scanners) if scanners is not None else [IbanScanner()]
        self._max_candidate_length = max_candidate_length
        self._language = language
        self._locale = locale

    @property
    def name(self) -> str:
        return "pii_stream_judge"

    async def on_stream_chunk(
        self,
        chunk: str,
        stream: StreamJudgeContext,
        ctx: InterceptorContext,
    ) -> StreamDecision:
        state: dict[str, Any] = stream.state.setdefault(
            self.name,
            {
                "pending": "",
                "input_length": 0,
                "seen_matches": set(),
                "detected_types": [],
                "first_chunk_index": None,
                "scan_context": ScanContext(language=self._language, locale=self._locale),
            },
        )
        candidate = str(state["pending"]) + chunk
        base_offset = int(state["input_length"]) - len(str(state["pending"]))
        state["input_length"] = int(state["input_length"]) + len(chunk)
        matches = self._scan(candidate, state["scan_context"])
        new_matches: list[PiiMatch] = []
        seen_matches: set[str] = state["seen_matches"]
        for match in matches:
            key = f"{match.entity_type}:{base_offset + match.start}:{match.length}"
            if key not in seen_matches:
                seen_matches.add(key)
                new_matches.append(match)

        if new_matches:
            state["detected_types"].extend(match.entity_type for match in new_matches)
            if state["first_chunk_index"] is None:
                state["first_chunk_index"] = stream.chunk_index
            ctx.state[f"{self.name}:decision"] = {
                "action": "would_block" if ctx.dry_run else "block",
                "entityTypes": sorted(set(state["detected_types"])),
                "detectedTypes": list(state["detected_types"]),
                "chunkIndex": state["first_chunk_index"],
            }
            ctx.record_pii([match.entity_type for match in new_matches])
            ctx.guardrail_outcome = "warn" if ctx.dry_run else "FAIL"
            if not ctx.dry_run:
                state["pending"] = ""
                entity_types = sorted({match.entity_type for match in new_matches})
                return StreamDecision(
                    candidate[: new_matches[0].start],
                    stop=True,
                    error=PiiBlockedError(entity_types),
                )

        if stream.final:
            state["pending"] = ""
            return StreamDecision(candidate)

        safe_end = max(0, len(candidate) - self._max_candidate_length)
        state["pending"] = candidate[safe_end:]
        return StreamDecision(candidate[:safe_end])

    async def after(self, response: GavioResponse, ctx: InterceptorContext) -> GavioResponse:
        """Recheck final content after ordinary post-interceptors have run."""
        if ctx.state.get("gavio:streaming") is not True:
            return response
        stored = _read_stored_decision(ctx.state.get(f"{self.name}:decision"))
        matches = self._scan(
            response.content,
            ScanContext(language=self._language, locale=self._locale),
        )
        final_types = [match.entity_type for match in matches]
        detected_types = _merge_detected_types(
            stored.get("detectedTypes", []) if stored is not None else [], final_types
        )
        if not detected_types:
            return response

        additional_types = detected_types[len(stored.get("detectedTypes", [])) if stored else 0 :]
        if additional_types:
            ctx.record_pii(additional_types)
        ctx.guardrail_outcome = "warn" if ctx.dry_run else "FAIL"
        final_decision = {
            "action": "would_block" if ctx.dry_run else "block",
            "entityTypes": sorted(set(final_types)),
            "stage": "final",
        }
        ctx.inspect(
            self.name,
            final_decision if stored is None else {"stream": stored, "final": final_decision},
        )
        if matches and not ctx.dry_run:
            raise PiiBlockedError(sorted(set(final_types)))
        return response

    def _scan(self, text: str, scan_context: ScanContext) -> list[PiiMatch]:
        matches: list[PiiMatch] = []
        for scanner in sorted(self._scanners, key=lambda item: item.tier):
            matches.extend(scanner.scan(text, scan_context))
        return sorted(matches, key=lambda item: (item.start, -item.length, -item.confidence))


def _read_stored_decision(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    if not isinstance(value.get("detectedTypes"), list):
        return None
    return value


def _merge_detected_types(provider_types: list[str], final_types: list[str]) -> list[str]:
    merged = list(provider_types)
    counts: dict[str, int] = {}
    for entity_type in merged:
        counts[entity_type] = counts.get(entity_type, 0) + 1
    final_counts: dict[str, int] = {}
    for entity_type in final_types:
        final_counts[entity_type] = final_counts.get(entity_type, 0) + 1
    for entity_type, final_count in final_counts.items():
        while counts.get(entity_type, 0) < final_count:
            merged.append(entity_type)
            counts[entity_type] = counts.get(entity_type, 0) + 1
    return merged
