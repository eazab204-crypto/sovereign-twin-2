# Phase 2, the provider fallback chain

Gemini, then Groq, then OpenRouter, then the local model. This document records
the order, why it is that order, what makes the chain move on, and what the chain
does not do.

The commit named below is the last commit that changes code; the commits
after it add documentation only, so this document does not go stale when one
lands (`documentation-conventions.md`).

## The order, and why

The order is by strength for this workload - tool calling, multi-step agentic
runs, and staying up under load - not by the order the names were first said.

| Rank | Provider | Why it is here |
|---|---|---|
| 1 | **Gemini** | The only one of the three whose free tier is meant for sustained programmatic use: per-project quotas that reset daily at midnight Pacific, a 1M-token context (an engine conversation carries the system prompt, every tool schema and every observation), and first-class function calling. |
| 2 | **Groq** | Fast, tool-capable, and its limits are published per model and per organisation. It sits second because its free allowance is small and it rate-limits hard: the published base table (which Groq labels Developer-plan) shows `openai/gpt-oss-120b` at 10 requests/minute, 100 requests/day, 8K tokens/minute, 200K tokens/day, and the free plan is lower still - only his console shows the exact numbers. A single long agentic run can spend that. |
| 3 | **OpenRouter** | The strongest *models* of the three on the free list - all 14 `:free` models advertise `tools` in `supported_parameters` (read from their public models API on 31 December: 491 models, 14 free, 14 with tools) - and the weakest *continuity*. Its own limits page gives a free model **20 requests/minute and 50 requests/day** until the account has bought 10 credits all-time, then 1000/day. Fifty requests a day is one or two engine runs. Free routing can also put a different model behind the same request as capacity shifts, which is bad for a run that has to be reproducible. |

Sources, read 31 December 2026: `openrouter.ai/docs/api-reference/limits`
(free-model table: 20 RPM, 50 RPD under 10 credits all-time, 1000 RPD at or above),
`openrouter.ai/api/v1/models` (free models and their `tools` support),
`console.groq.com/docs/rate-limits` (per-model RPM/RPD/TPM/TPD table, labelled as
Developer-plan base limits), `ai.google.dev/gemini-api/docs/rate-limits` and
`.../docs/pricing` (free tier exists, quotas per project, RPD resets at midnight
Pacific, spend-based limits apply to paid tiers only).

**The gap in that evidence**: Google's public pages do not publish the per-model
free-tier RPM/RPD for his project; AI Studio does. The ranking does not depend on
the exact number - Gemini is first on tool calling, context and quota shape - but
anyone quoting a specific Gemini RPD should take it from his console, not from
this document.

## What makes the chain move on

Nothing is decided by reading an error message. Each provider's failure is
classified from structure: the HTTP status, the provider's own error code, and the
rate-limit headers.

| Class | Meaning | Chain | How it is detected |
|---|---|---|---|
| `quota_exhausted` | the allowance is spent | advance | Gemini: `error.status == RESOURCE_EXHAUSTED` with no `RATE_LIMIT_EXCEEDED` reason. Groq: 429 with `x-ratelimit-remaining-requests` or `-tokens` at 0. OpenRouter: 402, or 429 with `error.metadata.limit_source == free_model_daily_requests` |
| `rate_limited` | too many requests now, allowance intact | advance | Gemini: 429 with `RATE_LIMIT_EXCEEDED` in `error.details[].reason`. Groq: 429 with remaining above 0. OpenRouter: 429 without a daily/credit limit source |
| `auth_failed` | key absent, revoked, rejected, or not allowed | advance | 401 or 403 from any provider |
| `model_unavailable` | the key cannot use that model | advance | 404, or Groq's `model_not_found` / `model_decommissioned` code |
| `transient` | the provider failed and may work next time | advance | 5xx, timeout, refused connection |
| `bad_request` | the request itself is wrong | **stop** | 400 |
| `unknown` | the provider failed and did not say why | advance | anything else |

`bad_request` is the only class that stops the chain. A malformed request would be
refused by every provider, and retrying it down the line spends the other
providers' allowance to hide a bug of ours behind a provider's name.

## What the chain guarantees

- **A key problem never fails a run by itself.** A provider with no credential is
  skipped with a recorded reason (`provider.skipped`, "no credential configured
  for this provider"), and the chain moves on. A rejected key is recorded as
  `auth_failed` and the chain moves on. Only when nothing is left does the run
  fail.
- **A switch is loud.** When the answering provider is not the first in the order,
  the record carries `provider.switched` with the provider that answered, the ones
  it passed over, and the classified reason for each. A task that ran on a weaker
  provider is visible as such, never silently different work.
- **No paid path is retried.** The chain contains no paid provider, and every
  entry in the order is a free or local one. A provider that is configured but has
  no credential is not attempted at all.
- **Nothing available fails loudly.** The error names every provider in the order
  with its class, e.g. `gemini: quota_exhausted; groq: auth_failed; openrouter: no_credential`.
  It does not return an empty answer and it does not hang.
- **The conversation is not lost on a switch.** The whole message list is re-sent
  to the provider that answers, so context carries across a switch at the request
  level (tested).

## Mid-conversation: what actually happens

At the request level the chain is transparent: the same canonical message list is
sent to whichever provider answers, so a switch mid-conversation keeps the
conversation.

For the **engine** (WP-11) the switch is between runs, not inside one: an engine
conversation holds provider-specific tool-call state that is not portable between
vendors, so a run that loses its provider stops and is restarted on the next one
with the instruction and the workspace as they stand. The record says which
provider ran which part. Restarting the engine mid-conversation on a different
vendor is not implemented, and pretending otherwise would be the kind of quiet
change of meaning this phase exists to avoid.

## The first real calls, 31 December

Live, on the free tiers, with the owner's keys from the vault. Nothing was spent.

| Call | Provider | Model | Result |
|---|---|---|---|
| one completion through the runtime gateway | Gemini | `gemini-flash-lite-latest` | answered, text `ready`, route `['gemini:ok']`, no fallback |
| an engine conversation with kernel tools | Gemini | `gemini/gemini-flash-lite-latest` | the model called `software.file_list`, then `software.file_read` on `README.md`, and answered `sovereign twin says hello` - the file's exact first line. Two kernel calls, both `ok`, 7.9s |
| model probe | Gemini | `gemini-2.5-flash` | **404, class `model_unavailable`**: the key lists the model but cannot use it |
| model probe | Gemini | `gemini-3.5-flash` | **503, class `transient`** (busy) |
| model probe | OpenRouter | `z-ai/glm-5.3:free` | **429, class `rate_limited`** - classified from the status and the body's `code` |
| model probe | OpenRouter | `liquid/lfm-3-1.7b:free` | answered (empty text at a 16-token cap) |
| key state | OpenRouter | - | `is_free_tier: true`, `usage: 0`, `free_model_daily_requests: {used: 0, limit: 50}` - the key is valid and on the free tier |
| one completion | Groq | `openai/gpt-oss-120b` | answered in 0.2 s (empty text at a 16-token cap: it is a reasoning model) |
| a tool-calling request | Groq | `openai/gpt-oss-120b` | **returned a real tool call**: `software_file_read {"path": "README.md"}`, 2.4 s |
| an engine conversation | Groq | `groq/openai/gpt-oss-20b` | **failed, class `bad_request`**: the OpenHands SDK sends `prompt_cache_key`, an OpenAI-only parameter, and Groq rejects it with 400 `property 'prompt_cache_key' is unsupported` |

The classification was exercised on real responses, not only on fixtures: a real
404 became `model_unavailable`, a real 503 became `transient`, and a real
OpenRouter 429 became `rate_limited`.

## Groq, after the owner granted sandbox use

The vault refused sandbox use for the Groq key at first and asked the owner; he
allowed it, and the calls below were made with it.

- The key reaches **11 models**, including `openai/gpt-oss-120b`,
  `openai/gpt-oss-20b`, `qwen/qwen3.8-27b` and `allam-2-7b`.
- `llama-3.3-70b-versatile` is **not** on it: 404, class `model_unavailable`.
- **Tool calling works at the model level.** A request with a tool schema
  returned `software_file_read {"path": "README.md"}` in 2.4 s.
- **The engine cannot run on Groq today, and the reason is a real
  incompatibility, not a rate limit.** The OpenHands SDK sends `prompt_cache_key`
  - an OpenAI-only parameter - and Groq rejects the request with
  `400 property 'prompt_cache_key' is unsupported`. The SDK only sends that
  parameter when it believes the provider accepts it, and it believes that
  because Groq's model ids begin with the vendor prefix `openai/`
  (`openai/gpt-oss-120b`). The chain classified it `bad_request`, which is the
  class that stops the chain, and stopping is right here: the same request would
  fail the same way everywhere, and the fix is ours, not Groq's.

That is an open defect on the engine path, not a limitation of the free tier. The
fix is to strip `prompt_cache_key` for providers that are not OpenAI before the
call leaves the SDK - a change to the bridge, with a test that asserts Groq never
receives it.

## What is not proven

- **The engine has never completed a run on Groq or on OpenRouter.** Gemini is the
  only provider where a real engine conversation has finished; the Groq path stops
  at the `prompt_cache_key` incompatibility above, and the OpenRouter path has not
  been tried with the engine at all.
- **No long run.** Every real call here is one or two requests. Nothing here says
  how the chain behaves after an hour of work, or across a mid-run switch on a
  real engine conversation.
- **Groq's free-plan numbers** are not published; the console shows them.
- **Gemini's per-model free RPM/RPD** are not published on the pages read here.
- **OpenRouter's key state** is unconfirmed: the earlier key was deleted by
  mistake and what was sent afterwards was never verified. The chain treats a
  rejected key as `auth_failed` and moves on, so a dead key costs one attempt, not
  the run.
