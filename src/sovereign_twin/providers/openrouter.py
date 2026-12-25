"""OpenRouter (free models only) over its OpenAI-compatible endpoint.

Free models are addressed with the `:free` suffix. This adapter has no paid
route: if a model id without `:free` is configured, the provider still only
sends what it is told, and the register in the docs records which ids were
tested. Nothing here can silently bill the owner.
"""

from __future__ import annotations

from .openai_compat import OpenAICompatibleProvider


class OpenRouterProvider(OpenAICompatibleProvider):
    name = "openrouter"

    def __init__(self, *, api_key: str, model: str, base_url: str = "https://openrouter.ai/api/v1",
                 timeout_s: float = 90.0):
        super().__init__(
            api_key=api_key, model=model, base_url=base_url, timeout_s=timeout_s,
            extra_headers={"HTTP-Referer": "https://github.com/eazab204-crypto/sovereign-twin-2",
                           "X-Title": "Sovereign Twin 2.0"},
        )
