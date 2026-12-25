# Performance and resource report

Measured during the acceptance run on Linux-7.3.4-x86_64-with-glibc2.35 (1 CPU, Python 3.10.12). Build environment, not the target laptop.

| Metric | Value |
|---|---|
| Total wall time | 8.2 s |
| Peak resident memory (POSIX `ru_maxrss`) | 143.8 MB |
| Phase 2, separate process (resume + remaining steps) | 3.59 s |
| Crash phase, child process | 1.4 s |
| Ledger events | 55 |

## Where the time goes

- Chromium launch plus one page read: 1 to 3 s. The browser is opened per action and closed, so this is paid per browser step instead of holding roughly 300 MB between steps.
- A free-tier model call: 0.1 to 5 s depending on the provider (Groq `qwen/qwen3.8-27b` answered in 0.1 s; Gemini flash-lite in about 4.6 s).
- MCP stdio server start: about 1 s per runtime, once.
- SQLite writes: sub-millisecond; one SHA-256 per ledger event.

## Budget on the target machine

Default configuration (no Ollama, no container): a SQLite connection, the MCP client process and, briefly, one Chromium. Peak here was under 200 MB. Ollama with a 0.5B model adds roughly 1 GB while serving; an OpenHands container adds 2 to 4 GB. Neither runs unless asked for.

## Lazy and on-demand

- No browser is launched and no OpenHands conversation exists until a tool asks for one.
- MCP servers start with the runtime because discovery must precede planning; a failed server is recorded and its tools are absent.
- Checkpoints are written per graph step; there is no background worker.
