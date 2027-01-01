# Phase 2, the provider fallback chain

Gemini, then Groq, then OpenRouter, then the local model. This document records
the order, why it is that order, what makes the chain move on, and what the chain
does not do.

Product code and tests last changed at `fb1b67b`, `bb559d3` and `8286bdc` - the
command-duration clock, the host responsiveness probe, and verification bound to a
task's diff with one receipt per run - merged into main at `1cdb9c0`, `ef95e5e` and
`70b1bb4`; the browser surface and the Windows host tools moved into the runtime at `8fe4926` and `1c84bf5`, with the CI corrections at `ea1e963` and `19a0ed5`; every commit after `19a0ed5` changes documentation only, so this document
does not go stale when one lands (`documentation-conventions.md`).

Three of those four entries have been run for real, end to end, through the
engine: Gemini, Groq and OpenRouter. The fourth, the local model, is configured
and has not been: no local server was present in this environment, so nothing
here speaks for local inference under the engine. That distinction is kept
explicitly in "What is proven, provider by provider" below, and nothing in this
document should be read as a claim that the local entry passed the same test.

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
- **The engine could not run on Groq at first, and the reason was a real
  incompatibility, not a rate limit.** The OpenHands SDK sent `prompt_cache_key`
  - an OpenAI-only parameter - and Groq rejected the request with
  `400 property 'prompt_cache_key' is unsupported`. The SDK sends that parameter
  when it believes the provider accepts it, and it believed that because Groq's
  model ids begin with the vendor prefix `openai/` (`openai/gpt-oss-120b`). The
  chain classified it `bad_request`, the class that stops the chain, and stopping
  was right: the same request would fail the same way everywhere.

**Fixed.** `software/openhands_llm.py` builds the SDK's LLM through a guard that
removes `prompt_cache_key` for every provider that rejects it (Groq, Gemini,
OpenRouter, Ollama) and leaves it alone for OpenAI, so OpenAI's prompt caching is
not turned off by a fix meant for someone else. Two tests hold both sides: the
parameter is absent for a Groq model and present for an OpenAI one.

With the guard in place, the engine ran on Groq for real:

| Field | Value |
|---|---|
| Model | `groq/openai/gpt-oss-20b` |
| Kernel call | `software.file_read {"path": "README.md"}` - executed by the kernel, `ok` |
| Engine events | `SystemPromptEvent`, `MessageEvent`, `ActionEvent`, `ObservationEvent`, `MessageEvent` |
| Final answer | `groq says hello from the file` - the file's exact content |
| Wall clock | 50.9 s, of which 10.5 s was the conversation; one 429 was retried and succeeded |

## Which models each key reaches

Recorded because a default that is not on the key looks like a broken chain:

| Provider | Models this key reaches | Notes |
|---|---|---|
| Gemini | 54 `generateContent` models, including `gemini-flash-lite-latest`, `gemini-2.5-flash` (listed), `gemini-3.5-flash`, `gemini-3.1-pro-preview` | `gemini-2.5-flash` is listed but answers 404: listed is not the same as usable. `gemini-flash-lite-latest` is the default and answers |
| Groq | 11: `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `openai/gpt-oss-safeguard-20b`, `qwen/qwen3.8-27b`, `allam-2-7b`, `whisper-large-v3`, `whisper-large-v3-turbo`, `meta-llama/llama-prompt-guard-2-22m`, `-86m`, `canopylabs/orpheus-v1-english`, `canopylabs/orpheus-arabic-saudi` | **`llama-3.3-70b-versatile` is not on it** (404, `model_unavailable`). The configured default `qwen/qwen3.8-27b` is on it |
| OpenRouter | the 14 `:free` models, all tool-capable; `nvidia/nemotron-3.5-super-vl:free` is the configured default and is in that list | `z-ai/glm-5.3:free` was rate-limited on the day; `liquid/lfm-3-1.7b:free` answered |

The chain now names its plan before it runs: `gateway.describe()["plan"]` lists
each provider in order with the model it would use and whether it is configured at
all, so a reader sees `gemini / gemini-flash-lite-latest`, `groq /
qwen/qwen3.8-27b`, `openrouter / nvidia/nemotron-3.5-super-vl:free` and so on
rather than having to guess.

## What is proven, provider by provider

| Provider | Gateway completion | Model-level tool calling | Full engine conversation |
|---|---|---|---|
| Gemini | **yes** - answered, `gemini-flash-lite-latest` | **yes** - real tool call in a real conversation | **yes** - two kernel tools, file's exact content returned |
| Groq | **yes** - answered in 0.2 s | **yes** - `software_file_read` returned as a tool call in 2.4 s | **yes** - after the `prompt_cache_key` guard, one kernel tool call and the file's content |
| OpenRouter | **yes** - one model answered, one was rate-limited | **yes** - real tool call in a real conversation | **yes** - one kernel tool call, the file's exact content returned |
| Local (Ollama) | configured, **not verified** - no local server was present | **not verified** | **not verified** - no engine conversation was run on it |

Read that table as two groups, because the difference matters:

- **Demonstrated real end-to-end engine conversations: Gemini, Groq, OpenRouter.**
  Each was a real conversation, on the owner's free-tier key, in which the model
  called a kernel tool and answered with the file's content.
- **Configured, and unverified end to end: the local model (Ollama).** It is the
  fourth and last entry in the order and `gateway.describe()` lists it, and that
  is the whole of its status here. No gateway completion, no tool-calling request
  and no engine conversation was run against it in this record, because no local
  server was present (`model-providers.md` records the same gap). Configured is
  not the same as proven, and the local entry is the one place in this chain
  where only the first is true.

The configured order and the fallback design are unchanged by that: the chain
still ends with the local model, and a run that reaches it is recorded as having
switched, exactly like any other switch.

## The engine on OpenRouter, measured

| Field | Value |
|---|---|
| Model | `openrouter/liquid/lfm-3-1.7b:free` |
| Kernel call | `software.file_read {"path": "README.md"}` - executed by the kernel, `ok` |
| Final answer | "The first line of `README.md` is: `openrouter says hello from the file`" |
| Wall clock | 50.1 s, of which 11.8 s was the conversation; one free-tier 429 was retried and succeeded |
| Free allowance | 50 requests/day on this account; this run and its retry used a handful, and the remainder is not touched |

`nvidia/nemotron-3.5-super-vl:free`, the configured default, did not finish inside
the harness's 105-second window on the first attempt; the run was not retried into
a wall, and a smaller free model was used instead. That is a timeout of ours, not a
provider failure, and it is recorded rather than smoothed over.

## What is not proven

- **A long run, on any provider.** Every engine conversation and every real call
  here is seconds long and one or two requests. Nothing here says how the chain
  behaves after an hour of work, or across a mid-run switch on a real engine
  conversation.
- **The local provider under the engine.** The fourth entry in the order has no
  gateway completion, no tool-calling request and no engine conversation measured
  here, because no local server was present. It is configured and unverified, not
  proven.
- **Groq's free-plan numbers** are not published; the console shows them.
- **Gemini's per-model free RPM/RPD** are not published on the pages read here.
- **OpenRouter's key state** was verified on 31 December: the key reports
  `is_free_tier: true`, `usage: 0` and 50 free requests a day, and the engine run
  recorded above was made with it. The allowance is small and that run used a
  handful of it; how far it stretches is unmeasured. The chain treats a rejected
  key as `auth_failed` and moves on, so a dead key costs one attempt, not the run.
