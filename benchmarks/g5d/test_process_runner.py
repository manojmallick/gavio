"""Smoke-test the isolated Python G5d process adapter."""

from __future__ import annotations

from pathlib import Path

import pytest
from process_runner import ROOT, run_worker


@pytest.mark.parametrize(
    "variant",
    [
        "direct-mock",
        "existing-stable-build",
        "candidate-metadata-only",
        "candidate-durable-local-audit",
        "candidate-streaming",
    ],
)
def test_python_worker_returns_valid_samples_for_each_supported_variant(
    variant: str,
) -> None:
    result = run_worker(
        Path(ROOT), variant, warmup=1, observations=2, timeout_seconds=120
    )

    assert result["checks"]["pass"] is True
    assert result["checks"]["callCount"] == 3
    assert result["checks"]["providerDispatches"] == 3
    assert len(result["samples"]["latencyUs"]) == 2
    if variant == "candidate-durable-local-audit":
        assert result["samples"]["fsyncEnabled"] is True
        assert result["samples"]["auditRecords"] == 3
        assert result["samples"]["droppedAuditEvents"] == 0
    if variant == "candidate-streaming":
        for metric in (
            "providerFirstChunkUs",
            "firstCallerEventUs",
            "streamCompletionUs",
        ):
            assert len(result["samples"][metric]) == 2


def test_python_process_smoke_lists_shared_budget_variant() -> None:
    from process_runner import SMOKE_VARIANTS
    from python_worker import SUPPORTED_VARIANTS

    assert "candidate-shared-budget" in SMOKE_VARIANTS
    assert "candidate-shared-budget" in SUPPORTED_VARIANTS


def test_python_g5d_fixture_uses_a_model_with_known_pricing() -> None:
    from gavio.pricing import PricingProvider
    from gavio.types import TokenUsage
    from process_runner import MODEL

    assessment = PricingProvider().assess(MODEL, TokenUsage(10, 5))

    assert assessment.status == "priced"
