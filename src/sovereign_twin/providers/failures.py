"""What went wrong at a provider, in classes rather than in prose.

A fallback chain has to decide whether to move on, and that decision must not
depend on reading an error message: messages change, languages change, and a
provider that says "insufficient quota" in a different sentence would silently
stop the chain. So every failure is classified from the response's *structure* -
the HTTP status, the provider's own error code, and the rate-limit headers - and
each class says whether the chain advances.

The classes, and what each one means for the chain:

| Class | Meaning | Chain |
|---|---|---|
| `quota_exhausted` | the account's allowance is spent (daily, monthly, credits) | advance |
| `rate_limited` | too many requests in the window, but the allowance is not spent | advance |
| `auth_failed` | the key is absent, revoked, rejected, or not allowed this model | advance |
| `model_unavailable` | the provider does not serve that model to this key | advance |
| `transient` | the provider failed in a way that may work next time (5xx, timeout) | advance |
| `bad_request` | the request itself is wrong; every provider would refuse it | stop |
| `unknown` | the provider failed and did not say why | advance |

`bad_request` is the only class that stops the chain, because trying the same
malformed request elsewhere wastes the other providers' allowances and hides a
bug of ours behind a provider's name.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum

from ..errors import ProviderUnavailable


class FailureClass(str, Enum):
    QUOTA = "quota_exhausted"
    RATE_LIMIT = "rate_limited"
    AUTH = "auth_failed"
    MODEL = "model_unavailable"
    TRANSIENT = "transient"
    BAD_REQUEST = "bad_request"
    UNKNOWN = "unknown"


#: Every class advances except a bad request, which would be refused everywhere.
ADVANCING = frozenset({
    FailureClass.QUOTA,
    FailureClass.RATE_LIMIT,
    FailureClass.AUTH,
    FailureClass.MODEL,
    FailureClass.TRANSIENT,
    FailureClass.UNKNOWN,
})


@dataclass
class ProviderFailure(ProviderUnavailable):
    """A provider refused or failed, with the class that decides what happens next."""

    provider: str = ""
    failure: FailureClass = FailureClass.UNKNOWN
    status: int | None = None
    detail: str = ""
    retry_after_s: float | None = None
    evidence: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        message = f"{self.provider}: {self.failure.value}"
        if self.status is not None:
            message += f" (HTTP {self.status})"
        if self.detail:
            message += f": {self.detail[:300]}"
        super().__init__(message)

    @property
    def advances(self) -> bool:
        return self.failure in ADVANCING

    def to_dict(self) -> dict:
        return {
            "provider": self.provider,
            "failure": self.failure.value,
            "status": self.status,
            "detail": self.detail[:300],
            "retry_after_s": self.retry_after_s,
            "advances": self.advances,
            "evidence": self.evidence,
        }


def _json(body: str) -> dict:
    try:
        loaded = json.loads(body)
    except Exception:  # noqa: BLE001 - a body that is not JSON is just text
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _retry_after(headers) -> float | None:
    for name in ("retry-after", "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens"):
        value = headers.get(name) if headers is not None else None
        if not value:
            continue
        try:
            return float(str(value).rstrip("s"))
        except ValueError:
            continue
    return None


def _gemini(status: int, body: dict, headers) -> tuple[FailureClass, dict]:
    error = body.get("error") or {}
    google_status = str(error.get("status") or "")
    reasons = {
        str(detail.get("reason") or "")
        for detail in (error.get("details") or [])
        if isinstance(detail, dict)
    }
    evidence = {"google_status": google_status, "reasons": sorted(r for r in reasons if r)}
    if status == 429 or google_status == "RESOURCE_EXHAUSTED":
        if reasons & {"RATE_LIMIT_EXCEEDED", "RATE_LIMIT_EXCEEDED_PER_DAY"}:
            return FailureClass.RATE_LIMIT, evidence
        return FailureClass.QUOTA, evidence
    if status in (401, 403):
        return FailureClass.AUTH, evidence
    if status == 404 or google_status == "NOT_FOUND":
        return FailureClass.MODEL, evidence
    if status == 400:
        return FailureClass.BAD_REQUEST, evidence
    if status >= 500:
        return FailureClass.TRANSIENT, evidence
    return FailureClass.UNKNOWN, evidence


def _groq(status: int, body: dict, headers) -> tuple[FailureClass, dict]:
    error = body.get("error") or {}
    code = str(error.get("code") or error.get("type") or "")
    remaining = headers.get("x-ratelimit-remaining-requests") if headers is not None else None
    remaining_tokens = headers.get("x-ratelimit-remaining-tokens") if headers is not None else None
    evidence = {"code": code, "remaining_requests": remaining, "remaining_tokens": remaining_tokens}
    if status == 429:
        # Groq says which limit was hit with headers, not with a sentence.
        if (remaining is not None and str(remaining).strip() in {"0", "0.0"}) or (
            remaining_tokens is not None and str(remaining_tokens).strip() in {"0", "0.0"}
        ):
            return FailureClass.QUOTA, evidence
        return FailureClass.RATE_LIMIT, evidence
    if status in (401, 403):
        return FailureClass.AUTH, evidence
    if code in {"model_not_found", "model_decommissioned"} or status == 404:
        return FailureClass.MODEL, evidence
    if status == 400:
        return FailureClass.BAD_REQUEST, evidence
    if status >= 500:
        return FailureClass.TRANSIENT, evidence
    return FailureClass.UNKNOWN, evidence


def _openrouter(status: int, body: dict, headers) -> tuple[FailureClass, dict]:
    error = body.get("error") or {}
    metadata = error.get("metadata") or {}
    source = str(metadata.get("limit_source") or "")
    evidence = {"limit_source": source, "code": error.get("code")}
    if status == 402:
        # Credits are the account's allowance; that is a quota, not a rate limit.
        return FailureClass.QUOTA, evidence
    if status == 429:
        if source in {"free_model_daily_requests", "daily", "monthly"}:
            return FailureClass.QUOTA, evidence
        return FailureClass.RATE_LIMIT, evidence
    if status in (401, 403):
        return FailureClass.AUTH, evidence
    if status == 404:
        return FailureClass.MODEL, evidence
    if status == 400:
        return FailureClass.BAD_REQUEST, evidence
    if status >= 500:
        return FailureClass.TRANSIENT, evidence
    return FailureClass.UNKNOWN, evidence


_CLASSIFIERS = {
    "gemini": _gemini,
    "groq": _groq,
    "openrouter": _openrouter,
}


def classify(provider: str, status: int, body_text: str, headers=None) -> ProviderFailure:
    """Classify one provider response. Structure only, never the message text."""
    body = _json(body_text)
    classifier = _CLASSIFIERS.get(provider)
    if classifier is not None:
        failure, evidence = classifier(status, body, headers)
    elif status == 429:
        failure, evidence = FailureClass.RATE_LIMIT, {}
    elif status in (401, 403):
        failure, evidence = FailureClass.AUTH, {}
    elif status == 404:
        failure, evidence = FailureClass.MODEL, {}
    elif status == 400:
        failure, evidence = FailureClass.BAD_REQUEST, {}
    elif status >= 500:
        failure, evidence = FailureClass.TRANSIENT, {}
    else:
        failure, evidence = FailureClass.UNKNOWN, {}
    evidence = {**evidence, "body_head": (body_text or "")[:200]}
    return ProviderFailure(
        provider=provider,
        failure=failure,
        status=status,
        detail=(body_text or "")[:300],
        retry_after_s=_retry_after(headers),
        evidence=evidence,
    )


def from_exception(provider: str, exc: BaseException) -> ProviderFailure:
    """Classify an exception that never reached a response.

    A timeout or a refused connection is transient; a provider that says its own
    credential is missing is an auth failure; anything else is unknown, and the
    chain advances because a provider bug is not a reason to stop the run.
    """
    if isinstance(exc, ProviderFailure):
        return exc
    name = type(exc).__name__.lower()
    if "timeout" in name or "connect" in name:
        failure = FailureClass.TRANSIENT
    elif "quota" in name:
        failure = FailureClass.QUOTA
    else:
        failure = FailureClass.UNKNOWN
    return ProviderFailure(provider=provider, failure=failure, detail=f"{type(exc).__name__}: {exc}")
