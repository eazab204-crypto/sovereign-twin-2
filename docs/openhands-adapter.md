# OpenHands adapter

## Modes

| Mode | Config | What runs | Guarantee |
|---|---|---|---|
| `local` (default) | `ST_OPENHANDS_MODE=local` | `LocalWorkspace`: the agent executes on this machine as the current OS user | **No sandbox.** The boundary is the OS account |
| `remote` | `ST_OPENHANDS_MODE=remote`, `ST_OPENHANDS_HOST`, `ST_OPENHANDS_API_KEY` | `RemoteWorkspace` against an OpenHands agent-server container | Isolation is the container's, not ours; verify it before trusting it |

Both are behind one interface (`run_bounded_task`), so switching is one line of
configuration.

## What direct mode means

In direct mode the agent can read, modify and delete anything the logged-in
Windows user can reach. That is a documented property of the mode, not a bug, and
it is why:

- the tool that wraps the adapter is registered as `high` risk with
  `requires_approval = true`, so **every** run pauses for the owner;
- the adapter still confines the *instruction* to a scope directory and takes a
  before/after SHA-256 snapshot of that directory so the result is inspectable;
- the report never claims sandbox-grade isolation for this mode.

Upstream's own documentation verifies direct mode on Windows 11. The owner's
machine is Windows 10 Pro 22H2, so the first real run there is the actual proof;
this repository does not assert compatibility beyond the evidence it has.

## What the adapter does

```
probe()                -> python version, sdk version, docker socket, reachability
run_bounded_task(...)  -> snapshot scope -> build LLM/Agent/workspace
                          -> Conversation.send_message + run()
                          -> snapshot scope again -> created/modified files
                          -> final message, event count, duration
```

The LLM is configured as `gemini/<model>` with the free-tier key, passed through
`pydantic.SecretStr` and never logged. Tool set resolution goes through
`openhands.tools.preset.default.get_default_tools` when `openhands-tools` is
installed, with a minimal fallback to `Tool(name="terminal")` and
`Tool(name="file_editor")`.

## Availability in this build

`openhands-sdk` requires Python >= 3.12 and the build environment for this phase
runs 3.10, so the adapter could not execute here. `python -m sovereign_twin
openhands-probe` reports exactly that, and the acceptance run marks the
Definition-of-Done item INCOMPLETE with that evidence rather than faking a pass.
CI installs the extra on Python 3.12 and runs the probe; see
`.github/workflows/windows.yml`.
