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
        self.order = tuple(name for name in order if name in providers)
        if not self.order:
            raise ProviderUnavailable(f"none of the configured providers exist: {order}")
        self.on_event = on_event
        self.state = GatewayState()

    def _emit(self, type_: str, payload: dict) -> None:
        if self.on_event:
            self.on_event(type_, payload)

    def describe(self) -> dict:
        return {
            "order": list(self.order),
            "providers": {name: provider.describe() for name, provider in self.providers.items()},
        }

    def health(self) -> dict[str, dict]:
        return {name: provider.health().to_dict() for name, provider in self.providers.items()}

    def select(self) -> ModelProvider:
        """Return the first healthy provider in preference order."""
        for name in self.order:
            health = self.providers[name].health()
            if health.available:
                return self.providers[name]
        raise ProviderUnavailable(
            "no model provider is available: " + "; ".join(
                f"{n}: {self.providers[n].health().detail}" for n in self.order
            )
        )

    def complete(self, request: ChatRequest, *, allow_fallback: bool = True) -> ChatResponse:
        route: list[str] = []
        errors: list[str] = []
        for index, name in enumerate(self.order):
            provider = self.providers[name]
            if index > 0 and not allow_fallback:
                break
            try:
                started = time.monotonic()
                response = provider.complete(request)
            except (QuotaExhausted, ProviderUnavailable) as exc:
                errors.append(f"{name}: {type(exc).__name__}: {exc}")
                route.append(f"{name}:unavailable")
                self._emit("provider.unavailable", {"provider": name, "error": str(exc),
                                                    "error_type": type(exc).__name__})
                continue
            except Exception as exc:  # noqa: BLE001 - a provider bug must not take the runtime down
                errors.append(f"{name}: {type(exc).__name__}: {exc}")
                route.append(f"{name}:error")
                self._emit("provider.error", {"provider": name, "error": str(exc),
                                              "error_type": type(exc).__name__})
                continue
            route.append(f"{name}:ok")
            # The gateway is the authority on which configured provider answered,
            # so the response is labelled with the configured name, not with
            # whatever the adapter calls itself.
            response.provider = name
            response.fallback_used = index > 0
            response.route = route
            self.state.last_route = route
            self._emit("provider.answered", {
                "provider": name, "model": response.model, "fallback_used": response.fallback_used,
                "latency_ms": round(response.latency_ms, 1), "route": route,
            })
            return response
        self.state.last_error = "; ".join(errors) or "no provider attempted"
        self._emit("provider.exhausted", {"order": list(self.order), "errors": errors})
        raise ProviderUnavailable(f"every configured provider failed: {self.state.last_error}")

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
            except (QuotaExhausted, ProviderUnavailable) as exc:
                errors.append(f"{name}: {type(exc).__name__}: {exc}")
                self._emit("provider.unavailable", {"provider": name, "error": str(exc),
                                                    "error_type": type(exc).__name__})
                continue
        raise ProviderUnavailable("no provider could stream a response: " + "; ".join(errors))
