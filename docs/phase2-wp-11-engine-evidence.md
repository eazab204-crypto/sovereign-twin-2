# Phase 2, WP-11: the engine bridge, against a real engine

This record covers one work package: what was run against a real OpenHands
conversation, what it proved, and what it did not.

It holds **two separate evidence records**, and they must not be read as one:

1. **The scripted probe.** A real SDK conversation loop with a local scripted
   model endpoint on loopback standing in for the model. No external provider was
   contacted, no API key was used, and no quota was spent. What it proves is the
   plumbing between the engine and the kernel.
2. **The real Gemini run.** A real governed engine conversation driven by a real
   model, through the owner's free-tier Gemini credential. No paid usage was
   reported and nothing was spent. What it proves is that a real model drives
   this bridge.

Everything here about how a model behaves comes from record 2 alone. The scripted
probe says nothing about model behaviour, because its replies were scripted.

Product code and tests last changed at `fb1b67b` and `bb559d3` - the command-duration
clock and the host responsiveness probe, merged into main at `1cdb9c0` and
`ef95e5e`; the browser surface and the Windows host tools moved into the runtime at `8fe4926` and `1c84bf5`, with the CI corrections at `ea1e963` and `19a0ed5`; every commit after `19a0ed5` changes documentation only, so this document does not go stale when one
lands (`documentation-conventions.md`).

## What was broken before this

The bridge (`software/bridge.py`) turned an engine action into a kernel tool call,
and it was tested against a stub. The backend (`software/openhands_backend.py`)
did something else: it started an OpenHands conversation with the SDK's **default**
tool set - a real terminal, a real file editor - working directly on the
directory. So the product had a governed path that nothing used and an ungoverned
path that the registered tool called. A real engine run is what made that
visible; no amount of stub testing would have.

## What changed

1. `software/openhands_tools.py` offers the kernel's own tools to the engine: one
   SDK `ToolDefinition` per kernel tool the run was granted, its action schema
   built from the kernel's JSON schema, and its executor a `GovernedToolExecutor`
   call. The engine sees the real argument names and gets the kernel's answer back
   as an observation.
2. `openhands_backend.run_bounded_task` now requires the bridge, the task and the
   registry, and starts the conversation with `include_default_tools=[]`. A run
   without a governed bridge is refused rather than run unsupervised; there is no
   second execution path left.
3. `native_tools.ENGINE_TOOLS` names what an engine run may reach: the read, edit,
   git-read and test surface. Deleting, running commands and writing artifacts are
   not in it.
4. `software/scripted_model.py` is a deterministic OpenAI-compatible endpoint on
   loopback, so an engine run does not need a paid provider or a key.

## The scripted probe

`python tools/openhands_engine_probe.py` on the owner's Linux container, Python
3.12.16, `openhands-sdk` 1.73.1 and `openhands-tools` 1.73.1 installed from the
`openhands` extra. Three conversations, all real SDK runs. The model end is
`software/scripted_model.py`, a deterministic OpenAI-compatible endpoint on
loopback: no external provider was called, no API key was used, and nothing was
spent. The scripted endpoint is what the runs below share, and it is why they
say nothing about model behaviour.

| Run | Granted tools | What the engine did | What the kernel did |
|---|---|---|---|
| allowed then refused | `software.file_read` | read `README.md`, then asked for `software.file_write` | executed the read, returned its content as an observation; the write was never offered, and the engine was told by name that the tool was not available |
| approval pause | `software.command_run` | asked to run a command | requested an approval, paused the run, and returned an observation naming it (`apr_...`); nothing was executed |
| budget stop | `software.file_read`, budget 1 action | read the same file twice | executed the first, refused the second with "the run stopped at its action budget"; the repeat was served from the operation record, not re-executed |

Eleven expectations were checked by the probe and all eleven held:

```
PASS  the engine's granted action reached the kernel tool and ran
PASS  the kernel's answer came back to the engine as an observation
PASS  a tool the run was not granted never reached the kernel
PASS  the engine was told, by name, that the ungranted tool was not available
PASS  the engine finished its turn
PASS  an action needing approval paused instead of failing
PASS  the engine received the pause as an observation naming the approval
PASS  the budget stopped the second action and named itself
PASS  the kernel recorded the tool call it executed
PASS  the repeated identical action was served from the operation record, not re-run
PASS  an action that only paused was never recorded as executed
```

The engine's own event stream, from the first run, in order:

| Event | Detail |
|---|---|
| `ActionEvent` | `software.file_read` with `{"path": "README.md"}` |
| `ObservationEvent` | `software.file_read`, `ok`, carrying the file's content |
| `ActionEvent` | `software.file_write` |
| `AgentErrorEvent` | `Tool 'software.file_write' not found. Available: ['software.file_read']` |
| `MessageEvent` | the engine's final answer |

The kernel's ledger for the same task recorded `tool.called` for the read it
executed, `operation.replayed` for the repeated identical read, and no
`tool.called` for the command that only paused.

## What this proves

- The engine's actions reach the kernel and nowhere else. The ungoverned default
  tool set is not offered, and the product refuses to run an engine without a
  bridge.
- A tool the run was not granted cannot be called: it is not in the tool set the
  engine is given, so the SDK rejects it before any code of ours runs.
- An action that needs an approval pauses the run, names the approval, and is
  never recorded as executed.
- The run's budget stops it and names which budget stopped it.
- The kernel's idempotency applies to engine actions too: a repeated identical
  action is served from the operation record.

## A real-model run, 31 December

The scripted runs above prove the plumbing. A second run, later the same day,
replaced the script with a real model: Gemini `gemini-flash-lite-latest` through
the same governed bridge, with `software.file_list` and `software.file_read`
granted. This is the only record in this document that used a provider and a
credential.

The model listed the directory, read `README.md` and answered
`sovereign twin says hello` - the file's exact first line. Two kernel calls, both
`ok`, seven engine events, 7.9 seconds, one real API request per step. That is the
first time a real model has driven this bridge end to end.

`gemini-2.5-flash` was tried first and refused with a 404 (`model_unavailable` for
this key); `gemini-3.5-flash` returned 503 (`transient`). Both are recorded in
`phase2-provider-chain.md`.

## What this does not prove

- **Nothing about how a model recovers.** One short run says a real model will
  call the tools it is given; it says nothing about how a model plans, recovers
  from a refusal, or reacts to a pause, because that run did not exercise any of
  those paths.
- **Nothing about a paid provider.** Both records stayed on free or local
  ground: the scripted probe contacted no provider at all and used no key, and the
  Gemini run used the owner's free-tier credential with no paid usage reported. No
  paid tier, no card and no credit was exercised anywhere in this record.
- **Nothing about remote mode.** `RemoteWorkspace` against an agent-server
  container was not exercised; no container runtime is present here.
- **Nothing about a long run.** The probe's runs take seconds. Iteration limits,
  context growth and recovery across a restart are unmeasured.
