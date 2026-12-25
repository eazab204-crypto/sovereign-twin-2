# Performance and resource report

Measured during the acceptance run on Linux-7.3.4-x86_64-with-glibc2.35 (1 CPU, Python 3.10.12). These are measurements from the build environment, not the target laptop; the Windows CI job records the same numbers on windows-2022.

| Metric | Value |
|---|---|
| Total wall time | 12.0 s |
| Peak resident memory (whole process tree, POSIX `ru_maxrss`) | 143.8 MB |
| Phase 2 (separate process: resume + 2 remaining steps) | 3.55 s |
| Crash phase (child process) | 1.36 s |
| Ledger events written | 54 |
| Operations | 4 |

## Where the time goes

- Chromium launch plus one page read: about 1 to 3 s. The browser is opened per action and closed, so this cost is paid per browser step, deliberately, instead of holding ~300 MB of RAM between steps.
- A free-tier cloud model call: 1 to 5 s depending on the provider.
- SQLite writes are sub-millisecond; the ledger adds one hash per event.
- MCP server startup: about 1 s for a Python stdio server, once per runtime.

## Budget on the target machine

With the default configuration (no Ollama, no container) the runtime holds a SQLite connection, the MCP client process and, briefly, one Chromium. Measured peak here was under 200 MB. Ollama with a 0.5B model adds roughly 1 GB while serving; an OpenHands container adds 2 to 4 GB. The configuration does not run those unless asked to.

## Lazy and on-demand behaviour

- Specialist backends are constructed at start-up but not started: no browser is launched and no OpenHands conversation exists until a tool asks for one.
- MCP servers start with the runtime because tool discovery has to happen before planning; a server that fails to start is recorded and its tools are simply absent.
- Checkpoints are written per graph step; there is no background worker.
