# Sovereign Twin 2.0

A private, local-first autonomous AI workforce. This repository is the kernel:
the part that decides what may run, records what happened, and survives being
interrupted.

**Status: Phase 0 complete.** The foundation builds, persists, enforces its
security defaults, detects integrity violations and produces verifiable
execution records. 145 tests pass on Linux (Python 3.10.12) and on Windows
(`windows-2022`, Python 3.12.10) in CI. See `docs/phase-0-acceptance.md` for the
evidence and `docs/limitations.md` for what is deliberately not built yet.

## What Phase 0 contains

| Area | Module | What it does |
|---|---|---|
| Core contracts | `st/contracts/` | Typed, versioned, immutable schemas for tasks, actions, approvals, events, receipts and identifiers |
| Event ledger | `st/store/events.py` | Append-only, hash-chained, gap-free audit log with tamper detection |
| Persistence | `st/store/` | SQLite with WAL, explicit transactions, versioned migrations, backup and integrity checks |
| Idempotent execution | `st/runtime/executor.py` | One logical operation runs at most once, even across retries and restarts |
| Crash recovery | `st/runtime/recovery.py` | Interrupted operations are reconciled, or handed to a human, never blindly repeated |
| Security foundation | `st/security/` | Deny by default, tool registry, permission ladder, approval validation, provenance and taint |
| Kernel | `st/runtime/kernel.py` | The single authority: resolves tools, validates arguments, evaluates policy, then executes |

Nothing in this milestone imports a model provider, a workflow engine, a browser
or an MCP client. Those interfaces are defined; the integrations are Phase 1+.

## Quick start

Windows 10 or later, Python 3.12:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
python -m pytest tests -q
python -m st.runtime.demo --db .\data\st.db
```

Linux or macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest tests -q
python -m st.runtime.demo --db ./data/st.db
```

The demo runs the acceptance scenario: it creates a project and a task, executes
an operation, retries it, gets blocked by an approval, kills a child process in
the middle of an irreversible transfer, restarts, reconciles, verifies the
chain, detects a tampered event and prints an execution receipt. It prints the
evidence as JSON.

## Layout

```
st/
  contracts/     immutable, versioned schemas and their validation
  store/         SQLite, migrations, event ledger, operation records
  security/      registry, policy engine, provenance, redaction, MCP boundary
  runtime/       kernel, executor, recovery, receipts, demo
tests/           145 tests across 15 files
docs/            specifications, guides, registers and the acceptance report
docs/architecture/  the approved architecture documents this milestone follows
scripts/         one-command acceptance runs for PowerShell and POSIX shells
```

## Rules the kernel enforces

- No tool runs unless it is registered, its arguments validate against its
  declared schema, and policy allows it.
- A critical action needs an owner approval that is bound to the exact action
  digest. Approvals cannot be reused for a different action.
- Content that came from outside (a page, a file, an MCP server) marks the task
  as tainted. A tainted task cannot spend, send or write without approval.
- Every attempt is recorded before its side effect runs. If the process dies,
  the operation is reconciled, not repeated.
- Every event is hashed into a chain. Deleting, editing or reordering an event
  is detected at the first divergence.

## Documentation

| Document | Contents |
|---|---|
| `docs/architecture-overview.md` | How the Phase 0 modules map onto the approved architecture |
| `docs/contracts.md` | Core contracts, fields, invariants and lifecycle rules |
| `docs/event-ledger.md` | Event envelope, hashing, verification and checkpoints |
| `docs/persistence.md` | Schema, migrations, transactions, backup, concurrency |
| `docs/idempotency-and-recovery.md` | Identifier design and crash reconciliation |
| `docs/security.md` | Threat model, permission ladder, assumptions, limits |
| `docs/dependencies.md` | Dependency and licence register |
| `docs/windows-guide.md` | Windows installation, execution and known platform notes |
| `docs/test-report.md` | Actual test results, commands and the defects they caught |
| `docs/limitations.md` | Known limitations and unresolved risks |
| `docs/phase-0-acceptance.md` | Acceptance criteria against evidence |

## Requirements

Python 3.10 or later (3.12 recommended and the target), `pydantic` 2.14.4 and
`tzdata`. No paid API, no subscription, no Docker, no WSL2, no administrator
rights. The database is a single SQLite file.
