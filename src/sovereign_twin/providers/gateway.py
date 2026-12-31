"""Provider gateway: ordered preference, explicit fallback, no paid tier.

Rules this enforces:

* The configured order is the order tried. The first healthy provider wins.
* A quota or availability failure moves to the next provider and is recorded.
* There is no paid provider to fall back to: if every configured provider
  fails, the call fails loudly.
* Every answer says which provider produced it, so the owner can see when a
  task ran on the local fallback.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Iterator

from ..errors import ProviderUnavailable, QuotaExhausted
from .base import ChatRequest, ChatResponse, Message, ModelProvider, ProviderHealth
from .failures import FailureClass, ProviderFailure, from_exception

EventHook = Callable[[str, dict], None]


@dataclass
class GatewayState:
    last_route: list[str] = field(default_factory=list)
    last_error: str | None = None


class ModelGateway:
    def __init__(self, providers: dict[str, ModelProvider], order: tuple[str, ...],
                 on_event: EventHook | None = None):
        if not providers:
            raise ProviderUnavailable("no model providers configured")
        self.providers = providers
        # The configured order is kept whole, including providers that are not
        # configured on this machine: a skip is part of the record, and hiding it
        # would make a chain look shorter than it is.
        self.order = tuple(order)
        self.available = tuple(name for name in self.order if name in providers)
        if not self.available:
            raise ProviderUnavailable(f"none of the configured providers exist: {order}")
        self.on_event = on_event
        self.state = GatewayState()

    def _emit(self, type_: str, payload: dict) -> None:
        if self.on_event:
            self.on_event(type_, payload)

    def describe(self) -> dict:
        return {
            "order": list(self.order),
            "plan": self.plan(),
            "providers": {name: provider.describe() for name, provider in self.providers.items()},
        }

    def plan(self) -> list[dict]:
        """The chain as it will be tried, with the model each provider would use."""
        out: list[dict] = []
        for name in self.order:
            provider = self.providers.get(name)
            out.append({
                "provider": name,
                "model": getattr(provider, "model", None) if provider else None,
                "configured": provider is not None,
            })
        return out

    def health(self) -> dict[str, dict]:
        return {name: provider.health().to_dict() for name, provider in self.providers.items()}

    def select(self) -> ModelProvider:
        """Return the first healthy provider in preference order."""
        for name in self.available:
            health = self.providers[name].health()
            if health.available:
                return self.providers[name]
        raise ProviderUnavailable(
            "no model provider is available: " + "; ".join(
                f"{n}: {self.providers[n].health().detail}" for n in self.available
            )
        )

    def complete(self, request: ChatRequest, *, allow_fallback: bool = True) -> ChatResponse:
        """Answer with the strongest provider that can, and record every step.

        A provider whose key is absent is skipped and recorded as skipped. A
        provider that fails is classified and, unless the request itself was
        wrong, the chain moves on. If nothing answers, the failure names every
        provider and why it did not answer - it never returns an empty answer and
        never hangs.
        """
        route: list[str] = []
        failures: list[dict] = []
        for index, name in enumerate(self.order):
            if name not in self.providers:
                route.append(f"{name}:skipped")
                failures.append({"provider": name, "failure": "no_credential", "advances": True})
                self._emit("provider.skipped", {
                    "provider": name,
                    "reason": "no credential configured for this provider",
                    "route": list(route),
                })
                continue
            if index > 0 and not allow_fallback:
                route.append(f"{name}:not_tried")
                break
            provider = self.providers[name]
            try:
                started = time.monotonic()
                response = provider.complete(request)
            except Exception as exc:  # noqa: BLE001 - every failure is classified
                failure = from_exception(name, exc)
                route.append(f"{name}:{failure.failure.value}")
                failures.append(failure.to_dict())
                self._emit("provider.failed", {
                    "provider": name, "failure": failure.failure.value, "status": failure.status,
                    "detail": failure.detail, "advances": failure.advances,
                    "retry_after_s": failure.retry_after_s, "route": list(route),
                })
                if not failure.advances:
                    # A bad request would be refused by every provider, and
                    # retrying it elsewhere spends their allowance to hide our bug.
                    self.state.last_error = str(failure)
                    raise failure
                continue
            route.append(f"{name}:ok")
            response.provider = name
            response.fallback_used = index > 0
            response.route = route
            self.state.last_route = route
            self._emit("provider.answered", {
                "provider": name, "model": response.model, "fallback_used": response.fallback_used,
                "latency_ms": round(response.latency_ms, 1), "route": route,
            })
            if response.fallback_used:
                # Loud on the record: a task that ran on a weaker provider must be
                # visible as such, not silently different work.
                self._emit("provider.switched", {
                    "to": name, "from": [entry.split(":")[0] for entry in route[:-1]],
                    "route": route, "failures": failures,
                })
            return response
        self.state.last_error = "; ".join(
            f"{item['provider']}: {item['failure']}" for item in failures
        ) or "no provider attempted"
        self._emit("provider.exhausted", {
            "order": list(self.order), "failures": failures, "route": route,
        })
        raise ProviderUnavailable(
            "every configured provider failed or was skipped: " + self.state.last_error
        )

    def probe_inference(self, name: str, *, prompt: str = "Reply with the single word: ready") -> dict:
        """Send one real request to one provider and report what came back.

        A health check says the server answers; this says the model does. The
        distinction is the difference between "reachable" and "working".
        """
        provider = self.providers.get(name)
        if provider is None:
            return {"provider": name, "ok": False, "detail": "provider not configured"}
        try:
            response = provider.complete(ChatRequest(
                messages=[Message("user", prompt)], max_output_tokens=32, timeout_s=60.0))
        except Exception as exc:  # noqa: BLE001 - a failed probe is a result
            return {"provider": name, "ok": False, "detail": f"{type(exc).__name__}: {exc}"}
        return {
            "provider": name,
            "ok": bool(response.text.strip()),
            "model": response.model,
            "text": response.text.strip()[:200],
            "latency_ms": round(response.latency_ms, 1),
            "usage": response.usage,
        }

    def stream(self, request: ChatRequest, *, allow_fallback: bool = True) -> Iterator[str]:
        """Stream from the first provider that starts producing tokens."""
        errors: list[str] = []
        for index, name in enumerate(self.order):
            if index > 0 and not allow_fallback:
                break
            provider = self.providers[name]
            try:
                produced = False
                for chunk in provider.stream(request):
                    produced = True
                    yield chunk
                if produced:
                    self._emit("provider.answered", {"provider": name, "streamed": True, "fallback_used": index > 0})
                    return
                errors.append(f"{name}: produced no output")
            except Exception as exc:  # noqa: BLE001 - classified, never guessed
                failure = from_exception(name, exc)
                errors.append(f"{name}: {failure.failure.value}")
                self._emit("provider.failed", {"provider": name, "failure": failure.failure.value,
                                               "status": failure.status, "detail": failure.detail,
                                               "advances": failure.advances})
                if not failure.advances:
                    raise failure
                continue
        raise ProviderUnavailable("no provider could stream a response: " + "; ".join(errors))
