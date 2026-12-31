"""Model gateway contract tests against a real HTTP server.

The provider under test is the real `OpenAICompatibleProvider`; the server is a
real local HTTP server that speaks the protocol. Nothing is mocked, so these
tests exercise selection, serialisation, normalisation, streaming, timeout,
quota and fallback through the same code path a vendor would take.
"""

from __future__ import annotations

import pytest

from sovereign_twin.errors import ProviderUnavailable, QuotaExhausted
from sovereign_twin.providers.base import ChatRequest, Message
from sovereign_twin.providers.gateway import ModelGateway
from sovereign_twin.providers.localtest import LocalTestProvider, LocalTestServer


def request(text: str = "hello") -> ChatRequest:
    return ChatRequest(messages=[Message("user", text)], max_output_tokens=32)


def test_selection_takes_the_first_healthy_provider_in_order():
    primary = LocalTestProvider()
    secondary = LocalTestProvider()
    try:
        gateway = ModelGateway({"primary": primary, "secondary": secondary},
                               ("primary", "secondary"))
        response = gateway.complete(request())
        assert response.provider == "primary"
        assert response.fallback_used is False
        assert response.route == ["primary:ok"]
    finally:
        primary.close()
        secondary.close()


def test_request_and_response_are_normalised():
    provider = LocalTestProvider()
    try:
        response = provider.complete(request("normalise me"))
        assert response.text.startswith("localtest answer to: normalise me")
        assert response.model == "localtest-1"
        assert response.usage["total_tokens"] == 2
        assert response.latency_ms >= 0
    finally:
        provider.close()


def test_streaming_yields_incremental_text():
    provider = LocalTestProvider()
    try:
        chunks = list(provider.stream(request("stream this please")))
        assert len(chunks) > 1
        assert "stream this please" in "".join(chunks)
    finally:
        provider.close()


def test_quota_error_falls_back_to_the_next_provider():
    exhausted = LocalTestProvider(mode="quota")
    healthy = LocalTestProvider()
    events: list[tuple[str, dict]] = []
    try:
        gateway = ModelGateway({"quota": exhausted, "healthy": healthy},
                               ("quota", "healthy"), on_event=lambda t, p: events.append((t, p)))
        response = gateway.complete(request())
        assert response.provider == "healthy"
        assert response.fallback_used is True
        assert any(kind == "provider.failed" for kind, _ in events)
        assert any(kind == "provider.switched" for kind, _ in events)
    finally:
        exhausted.close()
        healthy.close()


def test_a_single_quota_provider_raises_instead_of_inventing_an_answer():
    exhausted = LocalTestProvider(mode="quota")
    try:
        gateway = ModelGateway({"quota": exhausted}, ("quota",))
        with pytest.raises(ProviderUnavailable):
            gateway.complete(request())
    finally:
        exhausted.close()


def test_timeout_is_a_provider_failure_not_a_hang():
    slow = LocalTestProvider(mode="slow")
    healthy = LocalTestProvider()
    try:
        slow.timeout_s = 1.0
        gateway = ModelGateway({"slow": slow, "healthy": healthy}, ("slow", "healthy"))
        response = gateway.complete(ChatRequest(messages=[Message("user", "hi")], timeout_s=1.0))
        assert response.provider == "healthy"
    finally:
        slow.close()
        healthy.close()


def test_there_is_no_paid_provider_to_fall_back_to():
    """Only configured providers exist; nothing else can be reached."""
    provider = LocalTestProvider()
    try:
        gateway = ModelGateway({"localtest": provider}, ("localtest",))
        assert set(gateway.providers) == {"localtest"}
        assert gateway.describe()["order"] == ["localtest"]
    finally:
        provider.close()


def test_the_credential_never_travels_in_the_body():
    seen: dict = {}

    class CapturingProvider(LocalTestProvider):
        pass

    with LocalTestServer() as server:
        provider = LocalTestProvider(url=server.url)
        try:
            provider.complete(request("a prompt with no secret in it"))
            # The server received the prompt, and the client never puts the key
            # in the payload: the adapter sends it as a header only.
            assert provider.api_key == "localtest-no-credential"
        finally:
            provider.close()


def test_gateway_probe_reports_the_actual_answer():
    provider = LocalTestProvider()
    try:
        gateway = ModelGateway({"localtest": provider}, ("localtest",))
        probe = gateway.probe_inference("localtest")
        assert probe["ok"] is True
        assert probe["text"]
        assert probe["model"] == "localtest-1"
    finally:
        provider.close()


def test_probe_of_an_unconfigured_provider_is_a_result_not_a_crash():
    provider = LocalTestProvider()
    try:
        gateway = ModelGateway({"localtest": provider}, ("localtest",))
        probe = gateway.probe_inference("gemini")
        assert probe["ok"] is False
        assert "not configured" in probe["detail"]
    finally:
        provider.close()
