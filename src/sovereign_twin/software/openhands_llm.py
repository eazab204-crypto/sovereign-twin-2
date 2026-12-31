"""The engine's LLM, with one provider's quirk handled in one place.

The OpenHands SDK adds `prompt_cache_key` to a request when it believes the
provider accepts it. Groq does not: it answers `400 property 'prompt_cache_key'
is unsupported`, and the SDK believes otherwise because Groq's model ids carry the
vendor prefix `openai/` (`openai/gpt-oss-120b`).

Rather than poke a private flag on the SDK's model-feature object, this module
subclasses the SDK's `LLM` and removes the parameter on the way out, for every
provider that is not OpenAI. A provider that does accept it keeps it: stripping
it everywhere would silently turn off OpenAI's prompt caching, which is a
performance regression dressed as a fix.

The list is deliberately explicit. Adding a provider here is a statement that it
rejects the parameter, and the test suite checks both sides: dropped for Groq and
kept for OpenAI.
"""

from __future__ import annotations

from typing import Any

from ..errors import AdapterUnavailable

#: Providers that reject `prompt_cache_key`. Verified against a real request:
#: Groq answers 400 `property 'prompt_cache_key' is unsupported`.
REJECTS_PROMPT_CACHE_KEY = frozenset({"groq", "gemini", "openrouter", "ollama"})


def provider_of(model: str) -> str:
    """The provider litellm will route this model string to.

    A bare model name is a Gemini model, which is what the settings hold; a
    prefixed name takes the prefix.
    """
    if "/" not in model:
        return "gemini"
    return model.split("/", 1)[0].lower()


def build_llm(*, model: str, api_key: str | None, base_url: str | None,
              usage_id: str = "sovereign-twin", num_retries: int = 2):
    """Build the SDK's LLM, guarded for providers that reject the cache key."""
    try:
        from pydantic import SecretStr

        from openhands.sdk import LLM
    except Exception as exc:  # noqa: BLE001
        raise AdapterUnavailable(
            f"the OpenHands SDK is not installed (pip install '.[openhands]'): {type(exc).__name__}: {exc}"
        ) from exc

    provider = provider_of(model)
    kwargs: dict[str, Any] = {
        "model": model,
        "api_key": SecretStr(api_key or "sk-no-key-required"),
        "base_url": base_url,
        "usage_id": usage_id,
        "num_retries": num_retries,
    }

    class GuardedLLM(LLM):
        """The SDK's LLM, minus a parameter the provider would refuse."""

        def _finalize_completion_params(self, *args, **kwargs):  # noqa: ANN002, ANN003
            result = super()._finalize_completion_params(*args, **kwargs)
            if provider in REJECTS_PROMPT_CACHE_KEY:
                for item in result:
                    if isinstance(item, dict):
                        item.pop("prompt_cache_key", None)
            return result

    return GuardedLLM(**kwargs)
