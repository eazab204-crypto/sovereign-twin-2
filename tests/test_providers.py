"""Provider gateway tests.

The HTTP layer is mocked at the transport level, so the adapter code (payload
shape, error mapping, streaming) is exercised without spending a quota.
"""

from __future__ import annotations

import json

import httpx
import pytest

from sovereign_twin.errors import ProviderUnavailable, QuotaExhausted
from sovereign_twin.providers.failures import FailureClass, ProviderFailure
from sovereign_twin.providers.base import ChatRequest, ChatResponse, Message, ModelProvider, ProviderHealth
from sovereign_twin.providers.gateway import ModelGateway
from sovereign_twin.providers.gemini import GeminiProvider
from sovereign_twin.providers.ollama import OllamaProvider
from sovereign_twin.providers.openai_compat import OpenAICompatibleProvider


def _request(text: str = "hello") -> ChatRequest:
    return ChatRequest(messages=[Message("user", text)])


class Stub(ModelProvider):
    def __init__(self, name: str, *, available: bool = True, raises: Exception | None = None):
        self.name = name
        self.kind = "cloud"
        self.available = available
        self.raises = raises
        self.calls = 0

    def health(self):
        return ProviderHealth(self.available, f"{self.name} stub")

    def complete(self, request):
        self.calls += 1
        if self.raises:
            raise self.raises
        return ChatResponse(text=f"from {self.name}", provider=self.name, model="m")

    def stream(self, request):
        yield f"from {self.name}"


def test_preference_order_is_respected():
    first, second = Stub("first"), Stub("second")
    gateway = ModelGateway({"first": first, "second": second}, ("first", "second"))
    response = gateway.complete(_request())
    assert response.provider == "first"
    assert second.calls == 0
    assert response.fallback_used is False


def test_quota_failure_falls_back_and_is_recorded():
    events: list[tuple[str, dict]] = []
    primary = Stub("primary", raises=QuotaExhausted("quota gone"))
    fallback = Stub("fallback")
    gateway = ModelGateway({"primary": primary, "fallback": fallback}, ("primary", "fallback"),
                           on_event=lambda t, p: events.append((t, p)))
    response = gateway.complete(_request())
    assert response.provider == "fallback"
    assert response.fallback_used is True
    # The route now names the failure class, not just "unavailable": the chain
    # has to say *why* it moved on, and a quota is not an auth failure.
    assert response.route == ["primary:quota_exhausted", "fallback:ok"]
    assert any(t == "provider.failed" for t, _ in events)
    assert any(t == "provider.switched" for t, _ in events)


def test_no_provider_available_raises_rather_than_inventing_an_answer():
    gateway = ModelGateway({"only": Stub("only", raises=ProviderUnavailable("down"))}, ("only",))
    with pytest.raises(ProviderUnavailable):
        gateway.complete(_request())


def test_fallback_can_be_disabled():
    gateway = ModelGateway({"a": Stub("a", raises=QuotaExhausted("x")), "b": Stub("b")}, ("a", "b"))
    with pytest.raises(ProviderUnavailable):
        gateway.complete(_request(), allow_fallback=False)


def test_gemini_maps_a_quota_error(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "quota"}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "post", client.post)
    provider = GeminiProvider(api_key="k", model="m", base_url="https://example.invalid")
    # A 429 with no reason detail is a quota, and the class says so; the message
    # text is never consulted.
    with pytest.raises(ProviderFailure) as err:
        provider.complete(_request())
    assert err.value.failure is FailureClass.QUOTA
    assert err.value.advances is True


def test_gemini_parses_a_normal_response(monkeypatch):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": "ready"}]}, "finishReason": "STOP"}],
            "usageMetadata": {"totalTokenCount": 3},
        })

    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Client(
        transport=httpx.MockTransport(handler)).post(*a, **k))
    provider = GeminiProvider(api_key="k", model="gemini-x", base_url="https://example.invalid")
    response = provider.complete(_request())
    assert response.text == "ready"
    assert response.usage["totalTokenCount"] == 3
    assert captured["body"]["contents"][0]["parts"][0]["text"] == "hello"


def test_ollama_health_reports_a_missing_model(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(
        200, json={"models": [{"name": "other:latest"}]}, request=httpx.Request("GET", "http://x")))
    provider = OllamaProvider(host="http://127.0.0.1:1", model="wanted:1b")
    health = provider.health()
    assert health.available is False
    assert "MISSING" in health.detail


def test_ollama_unreachable_is_reported_not_raised(monkeypatch):
    def boom(*_a, **_k):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(httpx, "get", boom)
    health = OllamaProvider(host="http://127.0.0.1:1", model="m").health()
    assert health.available is False
    assert "unreachable" in health.detail


def test_openai_compatible_parses_choices(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "model": "test-model",
            "choices": [{"message": {"content": "hi there"}, "finish_reason": "stop"}],
            "usage": {"total_tokens": 5},
        })

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "post", client.post)
    provider = OpenAICompatibleProvider(api_key="k", model="test-model", base_url="https://example.invalid")
    response = provider.complete(_request())
    assert response.text == "hi there"
    assert response.usage["total_tokens"] == 5


def test_streaming_yields_deltas(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        body = b'data: {"choices":[{"delta":{"content":"he"}}]}\n\ndata: {"choices":[{"delta":{"content":"llo"}}]}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "stream", client.stream)
    provider = OpenAICompatibleProvider(api_key="k", model="m", base_url="https://example.invalid")
    assert "".join(provider.stream(_request())) == "hello"
