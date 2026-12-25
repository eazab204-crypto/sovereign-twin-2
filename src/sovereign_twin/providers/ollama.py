"""Ollama local inference over its HTTP API.

`ollama serve` must already be running. Health means the server answers and the
configured model is actually present, because a name in a config file is not an
integration.
"""

from __future__ import annotations

import json
import time
from typing import Iterator

import httpx

from ..errors import ProviderResponseInvalid, ProviderUnavailable
from .base import ChatRequest, ChatResponse, ModelProvider, ProviderHealth


class OllamaProvider(ModelProvider):
    name = "ollama"
    kind = "local"

    def __init__(self, *, host: str, model: str, timeout_s: float = 120.0):
        self.host = host.rstrip("/")
        self.model = model
        self.timeout_s = timeout_s

    def _payload(self, request: ChatRequest, *, stream: bool) -> dict:
        payload = {
            "model": request.model or self.model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "stream": stream,
            "options": {"temperature": request.temperature, "num_predict": request.max_output_tokens},
        }
        if request.json_mode:
            payload["format"] = "json"
        return payload

    def health(self) -> ProviderHealth:
        started = time.monotonic()
        try:
            response = httpx.get(f"{self.host}/api/tags", timeout=10.0)
        except httpx.HTTPError as exc:
            return ProviderHealth(False, f"unreachable at {self.host}: {type(exc).__name__}",
                                  latency_ms=(time.monotonic() - started) * 1000)
        latency = (time.monotonic() - started) * 1000
        if response.status_code != 200:
            return ProviderHealth(False, f"HTTP {response.status_code}", latency_ms=latency)
        models = [m.get("name", "") for m in response.json().get("models", [])]
        present = any(m == self.model or m.split(":")[0] == self.model for m in models)
        detail = f"{len(models)} local models; configured model {'present' if present else 'MISSING'}"
        return ProviderHealth(present, detail, models=models, latency_ms=latency)

    def complete(self, request: ChatRequest) -> ChatResponse:
        started = time.monotonic()
        try:
            response = httpx.post(f"{self.host}/api/chat", json=self._payload(request, stream=False),
                                  timeout=request.timeout_s or self.timeout_s)
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"ollama unreachable: {type(exc).__name__}: {exc}") from exc
        if response.status_code != 200:
            raise ProviderResponseInvalid(f"ollama returned {response.status_code}: {response.text[:300]}")
        data = response.json()
        message = data.get("message") or {}
        if "content" not in message:
            raise ProviderResponseInvalid("ollama response has no message.content")
        return ChatResponse(
            text=message["content"], provider=self.name, model=data.get("model", request.model or self.model),
            usage={k: data.get(k) for k in ("prompt_eval_count", "eval_count") if data.get(k) is not None},
            latency_ms=(time.monotonic() - started) * 1000, finish_reason=data.get("done_reason"),
        )

    def stream(self, request: ChatRequest) -> Iterator[str]:
        try:
            with httpx.stream("POST", f"{self.host}/api/chat", json=self._payload(request, stream=True),
                              timeout=request.timeout_s or self.timeout_s) as response:
                if response.status_code != 200:
                    response.read()
                    raise ProviderResponseInvalid(f"ollama returned {response.status_code}: {response.text[:300]}")
                for line in response.iter_lines():
                    if not line.strip():
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    piece = (data.get("message") or {}).get("content", "")
                    if piece:
                        yield piece
                    if data.get("done"):
                        return
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"ollama stream failed: {type(exc).__name__}: {exc}") from exc
