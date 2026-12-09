from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gavio.prompts import (
    ClassifierJudge,
    ClassifierJudgeBatchResponse,
    ClassifierJudgeBatchResult,
    ClassifierJudgeConfig,
    ClassifierJudgeResponse,
    ClassifierJudgeResult,
    EvalCase,
    EvalSuite,
    InMemoryClassifierJudgeCache,
    JudgeRequest,
    JudgeUnavailableError,
    PromptRegistry,
)

_VECTORS = Path(__file__).resolve().parents[4] / "test-vectors" / "prompts"


def _batch_vector() -> dict[str, Any]:
    return json.loads((_VECTORS / "classifier-judge-batch.json").read_text(encoding="utf-8"))


def _cache_key_vector() -> dict[str, Any]:
    return json.loads((_VECTORS / "classifier-judge-cache-key.json").read_text(encoding="utf-8"))


def _request(case_id: str, response: str | None = None) -> JudgeRequest:
    return JudgeRequest(
        case_id=case_id,
        template_id="support.reply",
        template_version="2026-07-12",
        messages=({"role": "user", "content": "fixture prompt"},),
        criteria="fixture criteria",
        response=response if response is not None else f"answer for {case_id}",
    )


def _config() -> ClassifierJudgeConfig:
    return ClassifierJudgeConfig("fixture criteria", confidence_threshold=0.8)


@pytest.mark.asyncio
async def test_batch_response_vector_maps_out_of_order_results_once() -> None:
    vector = _batch_vector()
    parsed = ClassifierJudgeBatchResponse.from_dict(vector["response"])
    assert parsed.to_dict() == vector["response"]

    class BatchAdapter:
        name = "batch"

        def __init__(self) -> None:
            self.calls = 0
            self.case_ids: list[str] = []

        async def judge_batch(
            self, requests: tuple[JudgeRequest, ...]
        ) -> ClassifierJudgeBatchResponse:
            self.calls += 1
            self.case_ids = [request.case_id for request in requests]
            return parsed

    adapter = BatchAdapter()
    requests = [_request(case_id) for case_id in vector["requestCaseIds"]]
    results = await ClassifierJudge([adapter]).evaluate_batch(requests, [_config(), _config()])

    assert adapter.calls == 1
    assert adapter.case_ids == vector["requestCaseIds"]
    assert [result.label for result in results] == ["pass", "fail"]
    assert [result.passed for result in results] == [True, False]


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_kind", ["missing", "duplicate", "unknown", "unavailable"])
async def test_unavailable_or_malformed_batch_uses_single_adapter_fallback(
    invalid_kind: str,
) -> None:
    vector = _batch_vector()
    results = vector["response"]["results"]
    if invalid_kind == "missing":
        malformed = results[:1]
    elif invalid_kind == "duplicate":
        malformed = [results[1], results[1]]
    else:
        malformed = [results[0], {**results[1], "caseId": "not-requested"}]

    class MalformedBatchAdapter:
        name = "batch"

        async def judge_batch(self, _requests: tuple[JudgeRequest, ...]) -> dict[str, Any]:
            if invalid_kind == "unavailable":
                raise JudgeUnavailableError("batch backend unavailable")
            return {"schemaVersion": vector["response"]["schemaVersion"], "results": malformed}

    class SingleFallback:
        name = "fallback"

        def __init__(self) -> None:
            self.calls = 0

        async def judge(self, _request: JudgeRequest) -> ClassifierJudgeResponse:
            self.calls += 1
            return ClassifierJudgeResponse("pass", 0.95)

    fallback = SingleFallback()
    results = await ClassifierJudge([MalformedBatchAdapter(), fallback]).evaluate_batch(
        [_request("case-a"), _request("case-b")], [_config(), _config()]
    )

    assert fallback.calls == 2
    assert all(result.passed for result in results)
    assert [result.attempts for result in results] == [2, 2]
    assert all(result.flags == ("judge_unavailable",) for result in results)


@pytest.mark.asyncio
async def test_low_confidence_escalates_only_that_case_in_the_next_batch() -> None:
    primary_requests: list[str] = []
    fallback_requests: list[str] = []

    class PrimaryBatch:
        name = "primary-batch"

        async def judge_batch(
            self, requests: tuple[JudgeRequest, ...]
        ) -> ClassifierJudgeBatchResponse:
            primary_requests.extend(request.case_id for request in requests)
            return ClassifierJudgeBatchResponse((
                ClassifierJudgeBatchResult("case-a", ClassifierJudgeResponse("pass", 0.95)),
                ClassifierJudgeBatchResult("case-b", ClassifierJudgeResponse("pass", 0.4)),
            ))

    class FallbackBatch:
        name = "fallback-batch"

        async def judge_batch(
            self, requests: tuple[JudgeRequest, ...]
        ) -> ClassifierJudgeBatchResponse:
            fallback_requests.extend(request.case_id for request in requests)
            return ClassifierJudgeBatchResponse((
                ClassifierJudgeBatchResult("case-b", ClassifierJudgeResponse("pass", 0.92)),
            ))

    results = await ClassifierJudge([PrimaryBatch(), FallbackBatch()]).evaluate_batch(
        [_request("case-a"), _request("case-b")],
        [_config(), ClassifierJudgeConfig(
            "fixture criteria",
            confidence_threshold=0.8,
            on_low_confidence="escalate",
        )],
    )

    assert primary_requests == ["case-a", "case-b"]
    assert fallback_requests == ["case-b"]
    assert [result.attempts for result in results] == [1, 2]
    assert results[1].escalated
    assert results[1].action == "escalate"


@pytest.mark.asyncio
async def test_eval_suite_batches_classifier_cases_and_preserves_case_order() -> None:
    vector = _batch_vector()
    registry_vector = json.loads((_VECTORS / "registry-evals.json").read_text(encoding="utf-8"))
    registry = PromptRegistry(registry_vector["templates"])
    raw_case = {
        "templateId": "support.reply",
        "templateVersion": "2026-07-12",
        "variables": {"customerName": "Avery", "topic": "refund status"},
        "assertions": [],
        "judge": {"type": "classifier", "criteria": "must answer accurately"},
    }
    cases = tuple(
        EvalCase.from_dict({**raw_case, "id": case_id})
        for case_id in vector["requestCaseIds"]
    )
    suite = EvalSuite("batch-suite", cases)

    class BatchAdapter:
        name = "batch"

        def __init__(self) -> None:
            self.calls = 0

        async def judge_batch(
            self, requests: tuple[JudgeRequest, ...]
        ) -> ClassifierJudgeBatchResponse:
            self.calls += 1
            return ClassifierJudgeBatchResponse(tuple(
                ClassifierJudgeBatchResult(
                    request.case_id,
                    ClassifierJudgeResponse("pass", 0.9),
                )
                for request in requests
            ))

    adapter = BatchAdapter()
    judge = ClassifierJudge([adapter])
    report = await suite.run(
        registry,
        lambda _prompt, case: f"answer for {case.id}",
        judge=judge,
    )
    rerun = await suite.run(
        registry,
        lambda _prompt, case: f"answer for {case.id}",
        judge=judge,
    )

    assert adapter.calls == 1
    assert [case.id for case in report.cases] == list(vector["requestCaseIds"])
    assert [case.passed for case in report.cases] == [True, True]
    assert [case.passed for case in rerun.cases] == [True, True]


@pytest.mark.asyncio
async def test_cache_key_matches_shared_vector_without_retaining_request_text() -> None:
    vector = _cache_key_vector()
    payload = vector["input"]

    class RecordingCache:
        def __init__(self) -> None:
            self.read_keys: list[str] = []
            self.write_keys: list[str] = []
            self.values: dict[str, ClassifierJudgeResult] = {}

        def get(self, key: str) -> ClassifierJudgeResult | None:
            self.read_keys.append(key)
            return self.values.get(key)

        def set(self, key: str, value: ClassifierJudgeResult) -> None:
            self.write_keys.append(key)
            self.values[key] = value

        def clear(self) -> None:
            self.values.clear()

    class Adapter:
        name = payload["adapterNames"][0]

        async def judge(self, _request: JudgeRequest) -> ClassifierJudgeResponse:
            return ClassifierJudgeResponse("pass", 0.95)

    cache = RecordingCache()
    request = JudgeRequest(
        case_id=payload["caseId"],
        template_id=payload["templateId"],
        template_version=payload["templateVersion"],
        messages=tuple(payload["messages"]),
        criteria=payload["criteria"],
        response=payload["response"],
    )
    config = ClassifierJudgeConfig.from_dict({
        **payload["policy"],
        "confidenceThreshold": float(payload["policy"]["confidenceThreshold"]),
        "criteria": payload["criteria"],
        "rubricVersion": payload["rubricVersion"],
    })

    await ClassifierJudge([Adapter()], cache=cache).evaluate(request, config)

    assert cache.read_keys == [vector["expectedCacheKey"]]
    assert cache.write_keys == [vector["expectedCacheKey"]]
    serialized_values = json.dumps([result.to_dict() for result in cache.values.values()])
    assert payload["response"] not in serialized_values
    assert payload["criteria"] not in serialized_values


@pytest.mark.asyncio
async def test_batch_cache_sends_only_misses_and_clear_forces_fresh_calls() -> None:
    calls: list[list[str]] = []

    class Adapter:
        name = "batch"

        async def judge_batch(
            self, requests: tuple[JudgeRequest, ...]
        ) -> ClassifierJudgeBatchResponse:
            calls.append([request.case_id for request in requests])
            return ClassifierJudgeBatchResponse(tuple(
                ClassifierJudgeBatchResult(
                    request.case_id,
                    ClassifierJudgeResponse("pass", 0.95),
                )
                for request in requests
            ))

    judge = ClassifierJudge([Adapter()], cache=InMemoryClassifierJudgeCache())
    requests = [_request("case-a"), _request("case-b")]
    await judge.evaluate_batch(requests, [_config(), _config()])
    await judge.evaluate_batch(
        [requests[0], _request("case-b", "changed answer")],
        [_config(), _config()],
    )

    assert calls == [["case-a", "case-b"], ["case-b"]]
    await judge.evaluate_batch(requests, [_config(), _config()])
    assert len(calls) == 2
    judge.clear_cache()
    await judge.evaluate_batch(requests, [_config(), _config()])
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_cache_version_invalidates_and_unavailable_results_are_not_cached() -> None:
    calls = 0

    class Adapter:
        name = "single"

        async def judge(self, _request: JudgeRequest) -> ClassifierJudgeResponse:
            nonlocal calls
            calls += 1
            return ClassifierJudgeResponse("pass", 0.95)

    judge = ClassifierJudge([Adapter()])
    request = _request("case-a")
    await judge.evaluate(
        request,
        ClassifierJudgeConfig("fixture criteria", rubric_version="rubric-v1"),
    )
    await judge.evaluate(
        request,
        ClassifierJudgeConfig("fixture criteria", rubric_version="rubric-v2"),
    )
    assert calls == 2

    unavailable_calls = 0

    class Unavailable:
        name = "unavailable"

        async def judge(self, _request: JudgeRequest) -> ClassifierJudgeResponse:
            nonlocal unavailable_calls
            unavailable_calls += 1
            raise JudgeUnavailableError("backend unavailable")

    unavailable_cache = InMemoryClassifierJudgeCache()
    unavailable_judge = ClassifierJudge([Unavailable()], cache=unavailable_cache)
    await unavailable_judge.evaluate(request, _config())
    await unavailable_judge.evaluate(request, _config())
    assert unavailable_calls == 2
    assert unavailable_cache.size == 0
