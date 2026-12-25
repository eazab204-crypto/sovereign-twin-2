# Model providers

The default is a free-tier cloud model; Ollama is the local fallback. No adapter
in this repository can bill the owner: there is no paid route, no paid fallback
and no automatic upgrade.

## Configuration

| Variable | Meaning |
|---|---|
| `ST_PROVIDER_ORDER` | Preference order, comma separated. Default `groq,openrouter,gemini,ollama` |
| `ST_OPENROUTER_API_KEY`, `ST_OPENROUTER_MODEL` | OpenRouter free models (`:free` suffix) |
| `ST_GROQ_API_KEY`, `ST_GROQ_MODEL` | Groq free tier |
| `ST_GEMINI_API_KEY`, `ST_GEMINI_MODEL` | Google Generative Language API |
| `ST_OLLAMA_HOST`, `ST_OLLAMA_MODEL` | Local Ollama server and model |

A provider with no key is not registered at all, so a missing credential cannot
silently become a broken route. Model names are configuration, never constants:
providers retire names for new keys (see below), and a health call checks the
configured name against what the provider actually lists.

## What was actually tested (25 December 2026)

Every row below is a real call made during this build, not a catalogue entry.

| Provider | Model | Result | Notes |
|---|---|---|---|
| Groq | `qwen/qwen3.8-27b` | **answered**, 0.1 s, exact JSON | selected as the Groq default; fastest verified answer |
| Groq | `openai/gpt-oss-120b` | 400 "Failed to validate JSON" | rejects `response_format=json_object` on this prompt |
| Groq | `openai/gpt-oss-20b` | 400 "Failed to validate JSON" | same |
| Groq | `openai/gpt-oss-safeguard-20b` | 400 "Failed to validate JSON" | same |
| OpenRouter | `nvidia/nemotron-3.5-super-vl:free` | **answered**, 1.2 s, exact JSON | selected as the OpenRouter default |
| OpenRouter | `~recursive/flint-latest:free` | answered, 3.2 s, exact JSON | slower |
| OpenRouter | `z-ai/glm-5.3:free` | 429 rate limited upstream | not usable as a default |
| OpenRouter | `prime-intellect/intellect-4:free` | 429 rate limited upstream | not usable as a default |
| OpenRouter | `nvidia/nemotron-3-ultra-550b-a55b:free` | 404 from upstream provider | listed but not serving |
| Gemini | `gemini-flash-lite-latest` | **answered**, 4.6 s | kept as the Gemini default |
| Gemini | `gemini-flash-latest` | listed by the API | not selected as default |
| Gemini | `gemini-2.5-flash` | **404** "no longer available to new users" | the reason model names are configuration |
| Ollama | `qwen2.5:0.5b` | not tested in this environment | no Ollama server was running; see `docs/limitations.md` |

The OpenRouter model list returned 489 models, 14 of them free; Groq listed 11
models, four of them chat models. Free-tier availability changes, so re-run
`python -m sovereign_twin providers` before trusting this table, and treat the
health output as the current truth.

**Why this order.** `groq` first because `qwen/qwen3.8-27b` answered in 0.1 s with
exact JSON, then `openrouter` for its larger free models, then `gemini` as a third
free route, then `ollama` last as the local fallback. The ordering is by verified
answer, JSON-mode reliability and latency. A quality comparison on real tasks is
Phase 1 work and is not claimed here.

**A finding worth keeping:** Groq's `gpt-oss` family rejects
`response_format={"type":"json_object"}` with a 400 unless the prompt itself
mentions JSON. The adapter passes the flag only when the provider supports it, so
a provider that rejects it fails cleanly and the gateway moves on.

## Fallback behaviour

`ModelGateway` tries the configured order and stops at the first provider that
answers. A quota or availability failure is recorded as a `model.provider.*`
ledger event and the next provider is tried. If every provider fails, the call
fails loudly: an empty answer is never invented, and there is no paid provider to
fall back to.

Every response carries `provider`, `model`, `fallback_used` and the route it took,
so a task that ran on the local fallback is visible in its own record.

## Health checks

`python -m sovereign_twin providers` reports, per provider, whether it is
reachable and whether the configured model is present in its own list. A model
name in a config file is not evidence that the model exists.
