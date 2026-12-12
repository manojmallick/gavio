from __future__ import annotations

import json

import pytest

from gavio.interceptors.audit import AuditInterceptor, AuditRecord, AuditSink, verify_chain
from gavio.prompts import (
    ClassifierJudge,
    ClassifierJudgeConfig,
    ClassifierJudgeResponse,
    JudgeRequest,
)


class _CollectingSink(AuditSink):
    def __init__(self) -> None:
        self.records: list[AuditRecord] = []

    async def write(self, record: AuditRecord) -> None:
        self.records.append(record)


class _PassAdapter:
    name = "fixture-classifier"

    def __init__(self) -> None:
        self.calls = 0

    async def judge(self, _request: JudgeRequest) -> ClassifierJudgeResponse:
        self.calls += 1
        return ClassifierJudgeResponse("pass", 0.97)


def _request() -> JudgeRequest:
    return JudgeRequest(
        case_id="case-1",
        template_id="refund.reply",
        template_version="1.2.0",
        messages=({"role": "user", "content": "private prompt text"},),
        criteria="private criteria text",
        response="private generated answer",
    )


def test_legacy_audit_record_keeps_its_pre_f_eval_13_hash() -> None:
    record = AuditRecord(
        trace_id="legacy",
        provider="test",
        model="fixture",
        timestamp_utc="2026-01-01T00:00:00+00:00",
    )

    assert "classifier_judge" not in record.to_dict()
    legacy_hash = "70e4331f17fbd12f70493c21111730151f266998a63b9fe35048d65d3ba2ecc6"
    assert record.content_hash() == legacy_hash


@pytest.mark.asyncio
async def test_classifier_judge_verdicts_are_metadata_only_and_chain_cache_hits() -> None:
    sink = _CollectingSink()
    audit = AuditInterceptor(sink=sink, hash_chain=True)
    adapter = _PassAdapter()
    judge = ClassifierJudge([adapter], audit_sink=audit)
    request = _request()
    config = ClassifierJudgeConfig(
        "private criteria text", rubric_version="1.2.0", rubric_id="refund-policy"
    )

    await judge.evaluate(request, config)
    await judge.evaluate(request, config)

    assert adapter.calls == 1
    assert len(sink.records) == 2
    assert verify_chain(sink.records)
    verdict = sink.records[0].to_dict()["classifier_judge"]
    assert verdict["caseId"] == "case-1"
    assert verdict["rubricId"] == "refund-policy"
    assert verdict["rubricVersion"] == "1.2.0"
    assert verdict["result"]["label"] == "pass"
    serialized = json.dumps([record.to_dict() for record in sink.records])
    assert "private prompt text" not in serialized
    assert "private criteria text" not in serialized
    assert "private generated answer" not in serialized
    assert len(sink.records[0].prompt_hash) == 64
    assert len(sink.records[0].response_hash) == 64

    sink.records[0].classifier_judge["result"]["label"] = "fail"
    assert not verify_chain(sink.records)


@pytest.mark.asyncio
async def test_classifier_judge_requires_hash_chaining_and_propagates_sink_failures() -> None:
    unchained = AuditInterceptor(sink=_CollectingSink(), hash_chain=False)
    with pytest.raises(RuntimeError, match="hash_chain=True"):
        await ClassifierJudge([_PassAdapter()], audit_sink=unchained).evaluate(
            _request(), ClassifierJudgeConfig("criteria")
        )

    class _FailingSink(AuditSink):
        async def write(self, _record: AuditRecord) -> None:
            raise OSError("audit storage unavailable")

    failing = AuditInterceptor(sink=_FailingSink(), hash_chain=True)
    with pytest.raises(OSError, match="audit storage unavailable"):
        await ClassifierJudge([_PassAdapter()], audit_sink=failing).evaluate(
            _request(), ClassifierJudgeConfig("criteria")
        )
