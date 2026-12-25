"""Groq (free tier) over its OpenAI-compatible endpoint."""

from __future__ import annotations

from .openai_compat import OpenAICompatibleProvider


class GroqProvider(OpenAICompatibleProvider):
    name = "groq"

    def __init__(self, *, api_key: str, model: str, base_url: str = "https://api.groq.com/openai/v1",
                 timeout_s: float = 60.0):
        super().__init__(api_key=api_key, model=model, base_url=base_url, timeout_s=timeout_s)
