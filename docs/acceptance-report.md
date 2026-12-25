# Acceptance report

Run at 2026-12-25T11:20:02.353332Z on Linux-7.3.4-x86_64-with-glibc2.35, Python 3.10.12, 1 CPU(s). Total wall time 12.0 s, peak RSS 143.8 MB.

This file is generated from the JSON the run produced (`acceptance-report.json`), not written by hand.

## Definition of done

| Item | Status | Evidence |
|---|---|---|
| `approval_and_default_deny` | **PASS** | high-risk action paused for an owner decision; unregistered tools are refused by the registry |
| `audit_and_receipts` | **PASS** | ledger verified over 54 events; 0 receipt(s) verified |
| `end_to_end` | **PASS** | final task status done |
| `langgraph_orchestration` | **PASS** | planned by provided; interrupted for approval; resumed in a separate process |
| `limitations_documented` | **PASS** | known limitations and unresolved risks recorded |
| `mcp_gateway` | **PASS** | discovered and invoked a tool over the official MCP SDK |
| `model_gateway` | **PASS** | gemini available=True model=gemini-flash-lite-latest; local fallback configured=False |
| `ollama_local` | **INCOMPLETE** | unreachable at http://127.0.0.1:11434: ConnectError |
| `openhands` | **INCOMPLETE** | mode=local available=False detail=openhands-sdk is not installed (pip install '.[openhands]') |
| `persistence_recovery` | **PASS** | workflow resumed from a checkpoint in a new process; uncertain operation reconciled from evidence without repeating the effect |
| `playwright` | **PASS** | real Chromium page read with a screenshot artifact |
| `single_runtime` | **PASS** | one composition root builds every service; one CLI entry point |
| `windows_compatibility` | **INCOMPLETE** | this run executed on Linux 7.3.4; Windows evidence comes from the windows-2022 CI job |

Overall: **INCOMPLETE** - 10 of 13 items passed.

## What actually ran

### Phase 1 - start (process 1)

- Task `tsk_01MAPEVVYFH3Q7RGHM30CEH1VT`, plan source `provided`.
- MCP servers: workspace=ready (4 tools).
- Steps executed:
  - `model.complete` -> executed, verified=True
  - `mcp.workspace.write_note` -> executed, verified=True
  - `browser.extract` -> executed, verified=True
- Paused on approval `apr_01MAPEW03KC40R2PYEXNPVPZE1` for `demo.record_effect` at risk `high`.
- Interrupt payload digest: `3b6201ad00aaadcc...`

### Phase 2 - resume (a different process)

- Exit 0 after 3.55 s, final status `done`.
- Steps executed 4, verified=True, tainted=True.
- The workflow continued from the LangGraph checkpoint written by process 1; nothing was re-planned.

### Phase 3 - crash and recovery

- A child process performed an irreversible effect and exited 9 before recording the outcome.
- Effect lines present after the crash: 1.
- Recovery records found: 1; resolved: 1.
- Replay of the same logical operation: cached=True, same_operation=True.
- Effect lines after the replay: 1 (duplicate effect: False).

### Phase 4 - verification

- Ledger: ok=True over 54 events, head `e0b949b09d2ce419...`.
- Receipts verified: 0, all ok: None.
- Artifacts verified: 1, all ok: True.
- Task status `done`, tainted=True from `tool:browser.extract`.
- Operations: model.complete=committed/1 attempt(s), mcp.workspace.write_note=committed/1 attempt(s), browser.extract=committed/1 attempt(s), demo.record_effect=committed/1 attempt(s).

## What did not pass, and why

- **ollama_local** (INCOMPLETE): unreachable at http://127.0.0.1:11434: ConnectError
- **openhands** (INCOMPLETE): mode=local available=False detail=openhands-sdk is not installed (pip install '.[openhands]')
- **windows_compatibility** (INCOMPLETE): this run executed on Linux 7.3.4; Windows evidence comes from the windows-2022 CI job

## Provider evidence

| Provider | Available | Detail |
|---|---|---|
| gemini | True | 50 models listed; configured model present |
| ollama | False | unreachable at http://127.0.0.1:11434: ConnectError |
| openrouter | True | 452 models; configured model present |
