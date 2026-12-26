"""Provider HTTP metadata stays available without exposing request content."""

from __future__ import annotations

import io
import urllib.error
import urllib.request
from email.message import Message

import pytest

from gavio.exceptions import RateLimitError
from gavio.providers._http import post_json
from gavio.providers.openai import OpenAIAdapter
from gavio.request import GavioRequest
from gavio.types import Provider


class _Response:
    status = 200

    def __init__(self) -> None:
        self.headers = Message()
        self.headers["x-request-id"] = "provider-success"

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *_args) -> None:
        return None

    def read(self) -> bytes:
        return b'{"ok": true}'


async def test_http_success_captures_request_id_and_status(monkeypatch) -> None:
    monkeypatch.setattr(urllib.request, "urlopen", lambda *_args, **_kwargs: _Response())
    result = await post_json("https://provider.invalid", {}, {})
    assert result["__gavioProviderRequestId"] == "provider-success"
    assert result["__gavioProviderStatusCode"] == 200


async def test_http_error_attaches_request_id_and_status(monkeypatch) -> None:
    headers = Message()
    headers["request-id"] = "provider-rate-limit"
    error = urllib.error.HTTPError(
        "https://provider.invalid", 429, "rate limited", headers, io.BytesIO(b"slow down")
    )

    def fail_request(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(urllib.request, "urlopen", fail_request)
    with pytest.raises(RateLimitError) as caught:
        await post_json("https://provider.invalid", {}, {})
    assert caught.value.status_code == 429
    assert caught.value.provider_request_id == "provider-rate-limit"


async def test_provider_response_preserves_request_id(monkeypatch) -> None:
    async def fake_post_json(*_args, **_kwargs):
        return {
            "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
            "model": "gpt-test",
            "usage": {"prompt_tokens": 3, "completion_tokens": 1},
            "__gavioProviderRequestId": "provider-completion-42",
            "__gavioProviderStatusCode": 200,
        }

    monkeypatch.setattr("gavio.providers.openai.post_json", fake_post_json)
    adapter = OpenAIAdapter(api_key="test")
    request = GavioRequest(
        messages=[{"role": "user", "content": "hello"}],
        model="gpt-test",
        provider=Provider.OPENAI,
    )
    response = await adapter.complete(request)
    assert response.metadata["providerRequestId"] == "provider-completion-42"
    assert response.metadata["providerStatusCode"] == 200
