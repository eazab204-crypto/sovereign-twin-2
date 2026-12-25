"""Providers that speak the OpenAI-compatible chat completions API.

Groq and OpenRouter both expose it, and so do most free-tier hosts, so one
adapter covers them without inventing a dialect. Only the base URL, the default
model and a couple of headers differ.
"""

from __future__ import annotations

import json
import time
from typing import Iterator

import httpx

from ..errors import ProviderResponseInvalid, ProviderUnavailable, QuotaExhausted
from .base import ChatRequest, ChatResponse, ModelProvider, ProviderHealth


class OpenAICompatibleProvider(ModelProvider):
    name = "openai-compatible"
    kind = "cloud"

    def __init__(self, *, api_key: str, model: str, base_url: str, timeout_s: float = 90.0,
                 extra_headers: dict[str, str] | None = None, supports_json_mode: bool = True):
        if not api_key:
            raise ProviderUnavailable(f"{self.name}: no API key configured")
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.extra_headers = extra_headers or {}
        self.supports_json_mode = supports_json_mode

    # -- internals ---------------------------------------------------------
    def _headers(self) -> dict:
        headers = {"authorization": f"Bearer {self.api_key}", "content-type": "application/json"}
        headers.update(self.extra_headers)
        return headers

    def _payload(self, request: ChatRequest, *, stream: bool) -> dict:
        payload: dict = {
            "model": request.model or self.model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
            "stream": stream,
        }
        if request.json_mode and self.supports_json_mode:
            payload["response_format"] = {"type": "json_object"}
        return payload

    def _handle_error(self, response: httpx.Response) -> None:
        text = response.text[:400]
        if response.status_code == 429:
            raise QuotaExhausted(f"{self.name} rate limit or quota: {text}")
        if response.status_code in (401, 403):
            raise ProviderUnavailable(f"{self.name} rejected the credential: {text}")
        if response.status_code == 404:
            raise ProviderUnavailable(f"{self.name} model not available: {text}")
        raise ProviderResponseInvalid(f"{self.name} returned {response.status_code}: {text}")

    # -- contract ----------------------------------------------------------
    def health(self) -> ProviderHealth:
        started = time.monotonic()
        try:
            response = httpx.get(f"{self.base_url}/models", headers=self._headers(), timeout=20.0)
        except httpx.HTTPError as exc:
            return ProviderHealth(False, f"unreachable: {type(exc).__name__}",
                                  latency_ms=(time.monotonic() - started) * 1000)
        latency = (time.monotonic() - started) * 1000
        if response.status_code != 200:
            return ProviderHealth(False, f"HTTP {response.status_code}: {response.text[:160]}", latency_ms=latency)
        models = [m.get("id", "") for m in response.json().get("data", [])]
        available = self.model in models
        return ProviderHealth(available, f"{len(models)} models; configured model "
                                        f"{'present' if available else 'MISSING'}", models=models, latency_ms=latency)

    def complete(self, request: ChatRequest) -> ChatResponse:
        started = time.monotonic()
        try:
            response = httpx.post(f"{self.base_url}/chat/completions", headers=self._headers(),
                                  json=self._payload(request, stream=False),
                                  timeout=request.timeout_s or self.timeout_s)
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"{self.name} unreachable: {type(exc).__name__}: {exc}") from exc
        if response.status_code != 200:
            self._handle_error(response)
        data = response.json()
        choices = data.get("choices") or []
        if not choices:
            raise ProviderResponseInvalid(f"{self.name} returned no choices: {json.dumps(data)[:200]}")
        message = choices[0].get("message") or {}
        return ChatResponse(
            text=message.get("content") or "",
            provider=self.name,
            model=data.get("model", request.model or self.model),
            usage=data.get("usage") or {},
            latency_ms=(time.monotonic() - started) * 1000,
            finish_reason=choices[0].get("finish_reason"),
        )

    def stream(self, request: ChatRequest) -> Iterator[str]:
        try:
            with httpx.stream("POST", f"{self.base_url}/chat/completions", headers=self._headers(),
                              json=self._payload(request, stream=True),
                              timeout=request.timeout_s or self.timeout_s) as response:
                if response.status_code != 200:
                    response.read()
                    self._handle_error(response)
                for line in response.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk == "[DONE]":
                        return
                    try:
                        data = json.loads(chunk)
                    except json.JSONDecodeError:
                        continue
                    for choice in data.get("choices") or []:
                        piece = (choice.get("delta") or {}).get("content")
                        if piece:
                            yield piece
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"{self.name} stream failed: {type(exc).__name__}: {exc}") from exc
