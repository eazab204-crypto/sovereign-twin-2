# Acceptance report

Run at 2026-12-25T11:25:25.985752Z on Linux-7.3.4-x86_64-with-glibc2.35, Python 3.10.12, 1 CPU(s). Wall time 8.2 s, peak RSS 143.8 MB.

Generated from the JSON the run produced (`acceptance-report.json`), not written by hand.

## Definition of done

| Item | Status | Evidence |
|---|---|---|
| `approval_and_default_deny` | **PASS** | high-risk action paused for an owner decision; unregistered tools are refused by the registry |
| `audit_and_receipts` | **PASS** | ledger verified over 54 events; 1 receipt(s) verified |
| `end_to_end` | **PASS** | final task status done |
| `langgraph_orchestration` | **PASS** | planned by provided; interrupted for approval; resumed in a separate process |
| `limitations_documented` | **PASS** | known limitations and unresolved risks recorded |
| `mcp_gateway` | **PASS** | discovered and invoked a tool over the official MCP SDK |
| `model_gateway` | **PASS** | providers: gemini=True, openrouter=True, groq=True, ollama=False; gemini model=gemini-flash-lite-latest |
| `ollama_local` | **INCOMPLETE** | unreachable at http://127.0.0.1:11434: ConnectError |
| `openhands` | **INCOMPLETE** | mode=local available=False detail=openhands-sdk is not installed (pip install '.[openhands]') |
| `persistence_recovery` | **PASS** | workflow resumed from a checkpoint in a new process; uncertain operation reconciled from evidence without repeating the effect |
| `playwright` | **PASS** | real Chromium page read with a screenshot artifact |
| `single_runtime` | **PASS** | one composition root builds every service; one CLI entry point |
| `windows_compatibility` | **INCOMPLETE** | this run executed on Linux 7.3.4; Windows evidence comes from the windows-2022 CI job |

Overall: **INCOMPLETE** — 10 of 13 items passed, 3 incomplete for environmental reasons stated below.

## What ran

**Phase 1, process 1.** Task `tsk_01MAPF5QY6AJY3QEJZ4G3XF19J`, plan source `provided`. MCP: workspace=ready (4 tools). Steps executed:
- `model.complete` → executed, verified=True
- `mcp.workspace.write_note` → executed, verified=True
- `browser.extract` → executed, verified=True

Paused on approval `apr_01MAPF5RVBPGR0C17YR7ZFCZCB` for `demo.record_effect` at risk `high` (digest `dfdb98c756c0f35e…`).

**Phase 2, a different process.** Exit 0 after 3.59 s, final status `done`, 4 step(s) executed, verified=True, tainted=True. The run continued from the checkpoint written by process 1; nothing was re-planned.

**Phase 3, crash and recovery.** A child process performed an irreversible effect and exited 9 before recording the outcome. Effect lines after the crash: 1. Recovery records: 1, resolved: 1. Replay cached=True, same operation=True, effect lines afterwards: 1 (duplicate effect: False).

**Phase 4, verification.** Ledger ok=True over 54 events (head `b4092b07e5d21cde…`), receipts verified: 1 (all ok: True), artifacts verified: 1 (all ok: True), task status `done`, tainted=True from `tool:browser.extract`.

Operations: `model.complete`=committed/1 attempt(s), `mcp.workspace.write_note`=committed/1 attempt(s), `browser.extract`=committed/1 attempt(s), `demo.record_effect`=committed/1 attempt(s).

## What did not pass, and why

- **ollama_local** (INCOMPLETE): unreachable at http://127.0.0.1:11434: ConnectError
- **openhands** (INCOMPLETE): mode=local available=False detail=openhands-sdk is not installed (pip install '.[openhands]')
- **windows_compatibility** (INCOMPLETE): this run executed on Linux 7.3.4; Windows evidence comes from the windows-2022 CI job

## Provider evidence

| Provider | Available | Detail |
|---|---|---|
| gemini | True | 50 models listed; configured model present |
| groq | True | 11 models; configured model present |
| ollama | False | unreachable at http://127.0.0.1:11434: ConnectError |
| openrouter | True | 452 models; configured model present |

## OpenHands, closed by CI

The local run could not execute OpenHands (the SDK needs Python >= 3.12 and the
build environment is 3.10). The `openhands.yml` workflow did: `windows-2022`,
Python 3.12.10, `openhands-sdk` 1.73.1, direct mode, one bounded task, result
`ok: true` with `created_files: ["NOTES.md"]` (SHA-256 `6c938a9c…`) in 8.3 s over
6 agent events. Artifact `openhands-task` on run 51777889122.

## Windows

This run is not Windows evidence. The `windows-2022` workflow in `.github/workflows/windows.yml` runs the same test suite and acceptance scenario on Windows Server 2022 with Python 3.12; its result is the Windows evidence for this phase.
