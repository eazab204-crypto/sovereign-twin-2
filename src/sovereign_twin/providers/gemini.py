"""Google Gemini free tier over the Generative Language REST API.

Implemented against the documented v1beta endpoints. No paid tier exists in
this adapter: a quota error is surfaced as `QuotaExhausted` so the gateway can
fall back to local inference instead of spending money.

The model name is configuration, not a constant: Google retires model names for
new keys (verified during Phase 0 - `gemini-2.5-flash` answers 404 for this key
while `gemini-flash-lite-latest` works), so the default is the alias that
currently resolves and it is checked by a health call rather than assumed.
"""

from __future__ import annotations

import json
import time
from typing import Iterator

import httpx

from ..errors import ProviderResponseInvalid, ProviderUnavailable, QuotaExhausted
from .base import ChatRequest, ChatResponse, ModelProvider, ProviderHealth


class GeminiProvider(ModelProvider):
    name = "gemini"
    kind = "cloud"

    def __init__(self, *, api_key: str, model: str, base_url: str, timeout_s: float = 90.0):
        if not api_key:
            raise ProviderUnavailable("gemini: no API key configured")
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s

    # -- internals ---------------------------------------------------------
    def _headers(self) -> dict:
        return {"x-goog-api-key": self.api_key, "content-type": "application/json"}

    def _payload(self, request: ChatRequest) -> dict:
        system = [m.content for m in request.messages if m.role == "system"]
        contents = [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
            for m in request.messages
            if m.role != "system"
        ]
        generation: dict = {
            "temperature": request.temperature,
            "maxOutputTokens": request.max_output_tokens,
        }
        if request.json_mode:
            generation["responseMimeType"] = "application/json"
        payload: dict = {"contents": contents, "generationConfig": generation}
        if system:
            payload["systemInstruction"] = {"parts": [{"text": "\n".join(system)}]}
        return payload

    def _handle_error(self, response: httpx.Response) -> None:
        text = response.text[:500]
        if response.status_code == 429:
            raise QuotaExhausted(f"gemini quota or rate limit: {text}")
        if response.status_code in (401, 403):
            raise ProviderUnavailable(f"gemini rejected the credential: {text}")
        if response.status_code == 404:
            raise ProviderUnavailable(f"gemini model not available for this key: {text}")
        raise ProviderResponseInvalid(f"gemini returned {response.status_code}: {text}")

    @staticmethod
    def _extract(data: dict) -> tuple[str, str | None, dict]:
        candidates = data.get("candidates") or []
        if not candidates:
            raise ProviderResponseInvalid(f"gemini returned no candidates: {json.dumps(data)[:300]}")
        candidate = candidates[0]
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts)
        return text, candidate.get("finishReason"), data.get("usageMetadata") or {}

    # -- contract ----------------------------------------------------------
    def health(self) -> ProviderHealth:
        started = time.monotonic()
        try:
            response = httpx.get(f"{self.base_url}/models", headers=self._headers(), timeout=30.0)
        except httpx.HTTPError as exc:
            return ProviderHealth(False, f"unreachable: {type(exc).__name__}: {exc}", latency_ms=(time.monotonic() - started) * 1000)
        latency = (time.monotonic() - started) * 1000
        if response.status_code != 200:
            return ProviderHealth(False, f"HTTP {response.status_code}: {response.text[:200]}", latency_ms=latency)
        models = [m.get("name", "").replace("models/", "") for m in response.json().get("models", [])]
        available = self.model in models
        detail = f"{len(models)} models listed; configured model {'present' if available else 'MISSING'}"
        return ProviderHealth(available, detail, models=models, latency_ms=latency)

    def complete(self, request: ChatRequest) -> ChatResponse:
        model = request.model or self.model
        url = f"{self.base_url}/models/{model}:generateContent"
        started = time.monotonic()
        try:
            response = httpx.post(url, headers=self._headers(), json=self._payload(request),
                                  timeout=request.timeout_s or self.timeout_s)
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"gemini unreachable: {type(exc).__name__}: {exc}") from exc
        if response.status_code != 200:
            self._handle_error(response)
        text, finish, usage = self._extract(response.json())
        return ChatResponse(
            text=text, provider=self.name, model=model, usage=usage,
            latency_ms=(time.monotonic() - started) * 1000, finish_reason=finish,
        )

    def stream(self, request: ChatRequest) -> Iterator[str]:
        model = request.model or self.model
        url = f"{self.base_url}/models/{model}:streamGenerateContent?alt=sse"
        try:
            with httpx.stream("POST", url, headers=self._headers(), json=self._payload(request),
                              timeout=request.timeout_s or self.timeout_s) as response:
                if response.status_code != 200:
                    response.read()
                    self._handle_error(response)
                for line in response.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if not chunk or chunk == "[DONE]":
                        continue
                    try:
                        text, _, _ = self._extract(json.loads(chunk))
                    except ProviderResponseInvalid:
                        continue
                    if text:
                        yield text
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"gemini stream failed: {type(exc).__name__}: {exc}") from exc
