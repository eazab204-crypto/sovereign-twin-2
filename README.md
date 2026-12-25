# Sovereign Twin 2.0

A local-first autonomous AI workforce. This repository is the **kernel**: the part
that decides what may run, records what happened, and survives being interrupted.
The engines that do the actual work are upstream projects, integrated rather than
reimplemented.

**Status: Phase 0 (reuse-first foundation).** LangGraph orchestrates workflows,
the official MCP SDK provides tool transport, Playwright drives the browser,
OpenHands is the software-engineering backend, and a provider gateway routes to
free-tier cloud models with Ollama as the local fallback. Everything they do
passes through one policy boundary and one append-only ledger.

## What is here

| Area | Module | Reused from |
|---|---|---|
| Workflow orchestration | `sovereign_twin/workflow/` | LangGraph 1.2.25 + `langgraph-checkpoint-sqlite` 3.1.3 |
| Tool protocol | `sovereign_twin/mcp_gateway/` | `mcp` 2.3.0 (official Python SDK) |
| Browser automation | `sovereign_twin/browser/` | Playwright 1.66.1 |
| Software engineering | `sovereign_twin/software/` | OpenHands SDK 1.73.x (optional extra) |
| Model routing | `sovereign_twin/providers/` | Gemini, OpenRouter, Groq REST APIs; Ollama HTTP API |
| Schema validation | `sovereign_twin/policy/registry.py` | `jsonschema` 4.26.0 |
| Logging | `sovereign_twin/logging.py` | `structlog` 26.1.0 |
| Identifiers | `sovereign_twin/ids.py` | `python-ulid` 4.0.1 |
| Task lifecycle, policy, approvals | `sovereign_twin/tasks.py`, `policy/` | ours: no upstream provides this shape |
| Hash-chained audit ledger | `sovereign_twin/ledger.py` | ours: verified, see `docs/integration-register.md` |
| At-most-once execution, recovery | `sovereign_twin/execution/` | ours: LangGraph replays nodes, which is wrong for side effects |

## Quick start (Windows 10, Python 3.12)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
python -m playwright install chromium
Copy-Item .env.example .env      # then fill in your own values
python -m sovereign_twin init
python -m sovereign_twin providers
python -m sovereign_twin acceptance
```

Linux and macOS are the same with `python3 -m venv`. See
`docs/windows-install.md` for the full guide, including the WSL2 + Docker steps
needed only for the isolated OpenHands mode.

## Rules the kernel enforces

- No tool runs unless it is registered, its arguments validate against its
  declared JSON Schema, and policy allows it. Unknown tools and unregistered MCP
  servers are refused, not defaulted.
- Anything at risk class `high` or above, or irreversible, needs an owner
  approval bound to the exact action digest. Approvals are single-use.
- A task that has read outside content is tainted; a tainted task cannot write,
  send, spend or run an irreversible action without approval.
- Every attempt is recorded before its side effect. If the process dies, the
  operation is reconciled from evidence, never repeated.
- Every event is hashed into a chain. Editing, deleting or reordering an event is
  detected at the first divergence, and receipts bind a range of events to a
  chain head.

## Documentation

| Document | Contents |
|---|---|
| `docs/architecture.md` | The unified architecture and which component owns what |
| `docs/integration-register.md` | Every upstream component: version, licence, module, method, modifications |
| `docs/dependency-license-register.md` | Dependency and licence register |
| `docs/model-providers.md` | Provider configuration and the models that were actually tested |
| `docs/langgraph-integration.md` | Graph shape, checkpointing, interrupts, resumption |
| `docs/mcp-gateway.md` | Registration, discovery, validation, invocation, deny-by-default |
| `docs/openhands-adapter.md` | Both execution modes and what each one does and does not guarantee |
| `docs/playwright-adapter.md` | Browser adapter and its boundaries |
| `docs/persistence-recovery.md` | Checkpoints vs ledger, idempotency, crash reconciliation |
| `docs/security-approval.md` | Threat model, risk ladder, taint, known limits |
| `docs/windows-install.md` | Installation, environment, WSL2 + Docker for isolated mode |
| `docs/acceptance-report.md` | The end-to-end run: what passed, what did not, with evidence |
| `docs/performance.md` | Timing and memory measured during acceptance |
| `docs/limitations.md` | Known limitations and unresolved risks |
| `docs/phase-0-report.md` | The combined Phase 0 report |

## Requirements

Python 3.10+ (3.12 is the target and what CI uses; the OpenHands extra needs
3.12+). No paid service is used or enabled. No Docker or WSL2 unless the isolated
OpenHands mode is selected. The database is a single SQLite file.
