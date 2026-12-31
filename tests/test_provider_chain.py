"""The provider chain: Gemini, then Groq, then OpenRouter, then local.

These tests are about the decisions a fallback chain has to get right, and they
are written so that a wrong decision fails here rather than at 2am on a real run:

* why a provider was left behind is read from structure (status, the provider's
  own error code, the rate-limit headers), never from the message text;
* a provider whose key is absent is skipped with a recorded reason instead of
  failing the run;
* a request that is our own fault stops the chain instead of spending the other
  providers' allowance to hide it;
* a run that switched providers says so on the record;
* a run with nothing available fails loudly and names every provider.
"""

from __future__ import annotations

import httpx
import pytest

from sovereign_twin.config import Settings
from sovereign_twin.errors import ProviderUnavailable, QuotaExhausted
from sovereign_twin.providers.base import ChatRequest, ChatResponse, Message, ModelProvider, ProviderHealth
from sovereign_twin.providers.failures import FailureClass, ProviderFailure, classify
from sovereign_twin.providers.gateway import ModelGateway


class Stub(ModelProvider):
    name = "stub"
    kind = "cloud"

    def __init__(self, name: str, *, raises: BaseException | None = None, text: str = "ok"):
        self.name = name
        self._raises = raises
        self._text = text
        self.calls: list[ChatRequest] = []

    def health(self) -> ProviderHealth:
        return ProviderHealth(True, "stub")

    def complete(self, request: ChatRequest) -> ChatResponse:
        self.calls.append(request)
        if self._raises is not None:
            raise self._raises
        return ChatResponse(text=self._text, provider=self.name, model="stub-1")

    def stream(self, request: ChatRequest):
        yield self._text


def _request() -> ChatRequest:
    return ChatRequest(messages=[Message("user", "hi")])


def _failure(provider: str, failure: FailureClass) -> ProviderFailure:
    return ProviderFailure(provider=provider, failure=failure, status=429, detail="stub")


# -- classification reads structure, not prose ---------------------------------


def test_a_quota_error_and_a_rate_limit_are_told_apart_by_the_providers_own_reason():
    quota = classify(
        "gemini", 429,
        '{"error": {"status": "RESOURCE_EXHAUSTED", "details": [{"reason": "QUOTA_EXCEEDED"}]}}',
        {},
    )
    rate = classify(
        "gemini", 429,
        '{"error": {"status": "RESOURCE_EXHAUSTED", "details": [{"reason": "RATE_LIMIT_EXCEEDED"}]}}',
        {},
    )
    assert quota.failure is FailureClass.QUOTA
    assert rate.failure is FailureClass.RATE_LIMIT
    assert quota.advances and rate.advances


def test_groq_says_which_limit_was_hit_with_headers_not_with_a_sentence():
    spent = classify("groq", 429, '{"error": {"code": "rate_limit_exceeded"}}',
                     {"x-ratelimit-remaining-requests": "0"})
    throttled = classify("groq", 429, '{"error": {"code": "rate_limit_exceeded"}}',
                         {"x-ratelimit-remaining-requests": "12"})
    assert spent.failure is FailureClass.QUOTA
    assert throttled.failure is FailureClass.RATE_LIMIT


def test_openrouter_separates_credits_from_a_daily_free_cap_from_a_burst():
    credits = classify("openrouter", 402, '{"error": {"code": 402}}', {})
    daily = classify("openrouter", 429, '{"error": {"metadata": {"limit_source": "free_model_daily_requests"}}}', {})
    burst = classify("openrouter", 429, '{"error": {"metadata": {}}}', {})
    assert credits.failure is FailureClass.QUOTA
    assert daily.failure is FailureClass.QUOTA
    assert burst.failure is FailureClass.RATE_LIMIT


def test_a_message_that_says_quota_does_not_make_it_a_quota():
    # A 500 whose body happens to contain the word "quota" is a transient
    # failure: the chain must not stop treating it as one because of prose.
    failure = classify("gemini", 500, '{"error": {"message": "quota service unavailable"}}', {})
    assert failure.failure is FailureClass.TRANSIENT


def test_an_absent_key_and_a_rejected_key_are_both_classified_as_auth():
    assert classify("groq", 401, "{}", {}).failure is FailureClass.AUTH
    assert classify("openrouter", 403, "{}", {}).failure is FailureClass.AUTH


def test_only_a_bad_request_stops_the_chain():
    assert classify("gemini", 400, "{}", {}).failure is FailureClass.BAD_REQUEST
    assert classify("gemini", 400, "{}", {}).advances is False
    for status in (401, 403, 404, 429, 500, 503):
        assert classify("gemini", status, "{}", {}).advances is True


# -- the chain ------------------------------------------------------------------


def test_a_provider_without_a_key_is_skipped_with_a_reason_and_the_run_moves_on():
    events: list[tuple[str, dict]] = []
    gateway = ModelGateway(
        {"groq": Stub("groq", text="from groq")},
        ("gemini", "groq"),  # gemini is configured but has no key here
        on_event=lambda kind, payload: events.append((kind, payload)),
    )
    response = gateway.complete(_request())
    assert response.provider == "groq"
    assert response.fallback_used is True
    assert response.route == ["gemini:skipped", "groq:ok"]
    skipped = [payload for kind, payload in events if kind == "provider.skipped"]
    assert skipped and skipped[0]["provider"] == "gemini"
    assert "no credential" in skipped[0]["reason"]


def test_a_rejected_key_is_recorded_as_auth_and_the_chain_moves_on():
    events: list[tuple[str, dict]] = []
    gateway = ModelGateway(
        {
            "gemini": Stub("gemini", raises=ProviderFailure(provider="gemini", failure=FailureClass.AUTH, status=401)),
            "groq": Stub("groq", text="from groq"),
        },
        ("gemini", "groq"),
        on_event=lambda kind, payload: events.append((kind, payload)),
    )
    response = gateway.complete(_request())
    assert response.provider == "groq"
    assert response.route == ["gemini:auth_failed", "groq:ok"]
    failed = [payload for kind, payload in events if kind == "provider.failed"]
    assert failed[0]["failure"] == "auth_failed"
    assert failed[0]["advances"] is True


def test_a_switch_is_loud_on_the_record():
    events: list[tuple[str, dict]] = []
    gateway = ModelGateway(
        {
            "gemini": Stub("gemini", raises=_failure("gemini", FailureClass.QUOTA)),
            "groq": Stub("groq", text="from groq"),
        },
        ("gemini", "groq"),
        on_event=lambda kind, payload: events.append((kind, payload)),
    )
    gateway.complete(_request())
    switched = [payload for kind, payload in events if kind == "provider.switched"]
    assert switched, "a run that changed provider must say so"
    assert switched[0]["to"] == "groq"
    assert switched[0]["from"] == ["gemini"]
    assert switched[0]["failures"][0]["failure"] == "quota_exhausted"


def test_a_bad_request_does_not_spend_the_next_providers_allowance():
    events: list[tuple[str, dict]] = []
    second = Stub("groq", text="should never run")
    gateway = ModelGateway(
        {
            "gemini": Stub("gemini", raises=ProviderFailure(provider="gemini",
                                                            failure=FailureClass.BAD_REQUEST, status=400)),
            "groq": second,
        },
        ("gemini", "groq"),
        on_event=lambda kind, payload: events.append((kind, payload)),
    )
    with pytest.raises(ProviderFailure) as err:
        gateway.complete(_request())
    assert err.value.failure is FailureClass.BAD_REQUEST
    assert second.calls == []
    assert any(kind == "provider.failed" for kind, _ in events)


def test_nothing_available_fails_loudly_and_names_every_provider():
    gateway = ModelGateway(
        {
            "gemini": Stub("gemini", raises=_failure("gemini", FailureClass.QUOTA)),
            "groq": Stub("groq", raises=_failure("groq", FailureClass.AUTH)),
        },
        ("gemini", "groq", "openrouter"),
    )
    with pytest.raises(ProviderUnavailable) as err:
        gateway.complete(_request())
    message = str(err.value)
    assert "gemini" in message and "groq" in message and "openrouter" in message
    assert "quota_exhausted" in message and "auth_failed" in message


def test_the_chain_names_the_model_it_will_use_for_each_provider():
    gateway = ModelGateway(
        {"gemini": Stub("gemini"), "groq": Stub("groq")},
        ("gemini", "groq", "openrouter"),
    )
    plan = gateway.describe()["plan"]
    assert [entry["provider"] for entry in plan] == ["gemini", "groq", "openrouter"]
    assert plan[2]["configured"] is False
    assert all("model" in entry for entry in plan)


def test_the_default_order_puts_the_strongest_provider_first():
    settings = Settings.from_env({"ST_DATA_DIR": "/tmp/st-order"}, root=None)
    assert settings.provider_order == ("gemini", "groq", "openrouter", "ollama")


def test_a_legacy_quota_exception_still_advances_the_chain():
    # Providers that predate the taxonomy raise QuotaExhausted directly; the
    # chain must still classify and advance rather than crash.
    gateway = ModelGateway(
        {"gemini": Stub("gemini", raises=QuotaExhausted("spent")), "groq": Stub("groq")},
        ("gemini", "groq"),
    )
    response = gateway.complete(_request())
    assert response.provider == "groq"
    assert response.route == ["gemini:quota_exhausted", "groq:ok"]


def test_the_same_conversation_is_sent_to_the_provider_that_answers():
    """A switch re-sends the whole message list, so context is not lost."""
    second = Stub("groq")
    gateway = ModelGateway(
        {"gemini": Stub("gemini", raises=_failure("gemini", FailureClass.RATE_LIMIT)), "groq": second},
        ("gemini", "groq"),
    )
    request = ChatRequest(messages=[Message("system", "be brief"), Message("user", "one"), Message("assistant", "ok"),
                                    Message("user", "two")])
    gateway.complete(request)
    assert [message.content for message in second.calls[0].messages] == ["be brief", "one", "ok", "two"]
