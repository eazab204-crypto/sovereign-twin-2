"""Provider-independent request and response contracts.

Nothing above this layer knows which vendor answered. A provider declares what
it is (cloud or local), whether it is healthy, and how to answer a chat request.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Iterator


@dataclass
class Message:
    role: str  # "system" | "user" | "assistant"
    content: str


@dataclass
class ChatRequest:
    messages: list[Message]
    model: str | None = None
    temperature: float = 0.0
    max_output_tokens: int = 1024
    json_mode: bool = False
    timeout_s: float | None = None


@dataclass
class ChatResponse:
    text: str
    provider: str
    model: str
    usage: dict = field(default_factory=dict)
    latency_ms: float = 0.0
    finish_reason: str | None = None
    fallback_used: bool = False
    route: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "provider": self.provider,
            "model": self.model,
            "usage": self.usage,
            "latency_ms": round(self.latency_ms, 1),
            "finish_reason": self.finish_reason,
            "fallback_used": self.fallback_used,
            "route": self.route,
        }


@dataclass
class ProviderHealth:
    available: bool
    detail: str
    models: list[str] = field(default_factory=list)
    latency_ms: float = 0.0

    def to_dict(self) -> dict:
        return {
            "available": self.available,
            "detail": self.detail,
            "models": self.models,
            "latency_ms": round(self.latency_ms, 1),
        }


class ModelProvider(ABC):
    name: str
    kind: str  # "cloud" | "local"

    @abstractmethod
    def health(self) -> ProviderHealth: ...

    @abstractmethod
    def complete(self, request: ChatRequest) -> ChatResponse: ...

    @abstractmethod
    def stream(self, request: ChatRequest) -> Iterator[str]: ...

    def describe(self) -> dict:
        # The model is part of the description on purpose: a chain that names its
        # providers but not the model each will use leaves the reader guessing
        # about the one thing that decides whether the key can answer at all.
        return {"name": self.name, "kind": self.kind, "model": getattr(self, "model", None)}
