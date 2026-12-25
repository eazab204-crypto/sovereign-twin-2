# Phase 0 acceptance report

Scope: the foundation milestone of Sovereign Twin 2.0. This report states, item
by item, what was required, what exists, and where the evidence is. Where
something was not done, it says so instead of rephrasing it.

## 4A. Core contracts

| Requirement | Status | Evidence |
|---|---|---|
| Stable, typed, documented contracts for Task, Task ID, Project ID, agent identity, tool identity, execution context, action request, action receipt, approval request, execution result, failure and recovery state, event envelope, correlation and idempotency identifiers | Done | `st/contracts/`, specified in `docs/contracts.md` |
| Explicit schemas and validation | Done | Pydantic v2 models, `extra="forbid"`, `frozen=True`, field constraints; `tests/test_contracts.py`, `tests/test_schema_validation.py` |
| Lifecycle states and permitted transitions | Done | `ALLOWED_TRANSITIONS`, 8 states, `ensure_transition` |
| Invalid transitions rejected | Done | `InvalidTransition` with current, requested and allowed states |
| Consistent serialisation and deserialisation | Done | canonical JSON, round-trip tests for events and tasks |
| Versioning and migration compatibility | Done | `CONTRACT_SCHEMA_VERSION`, `EVENT_SCHEMA_VERSION`, registered payload migrators, `UnsupportedSchemaVersion` |
| No circular dependencies | Done | `st/contracts` imports nothing from `st/store`, `st/security` or `st/runtime`; the dependency direction is contracts <- store <- security <- runtime |
| Interfaces independent of model providers and execution frameworks | Done | no provider, HTTP, LangGraph, MCP or browser import anywhere in `st/`; asserted by `tests/test_windows_compat.py::test_no_network_libraries` |

## 4B. Immutable event ledger

| Requirement | Status | Evidence |
|---|---|---|
| Durable, auditable event recording | Done | SQLite with `synchronous=FULL`, append-only triggers, gapless sequence primary key |
| Every meaningful action represented as an event | Done | 23 event types; every task transition, attempt, result, denial and recovery step writes one |
| Envelope covers event id, type, UTC timestamp, local timezone, actor, task, project, correlation, logical operation, attempt, payload, schema version, previous hash, current hash | Done | `EventEnvelope`, all fields validated |
| Hash covers the canonical serialisation of the whole envelope except the hash field | Done | `computed_hash()`, `hash_body()`, asserted by `test_hash_covers_every_field_but_itself` |
| Chain verified during integrity checks | Done | `verify_chain()`, `assert_intact()`, `kernel.verify_integrity()` |
| Missing, modified, reordered and inconsistent events detected | Done | four reasons implemented and each has a test |
| No claim that a hash chain alone prevents a full rewrite | Done | `test_rewritten_chain_passes_hash_verification` proves the opposite and `docs/event-ledger.md` states it |
| External integrity checkpoint mechanism designed | Done, not yet signed | checkpoint table with `signature`, `signer`, `external_ref`; verification implemented; signing and anchoring are Phase 1 work and documented as such |
| Credentials kept out of payloads | Done | `SecretInPayload` refusal with paths, plus value patterns; 3 tests |
| Timezone-aware timestamps | Done | `UtcDatetime`, offset cross-checked against the zone |

## 4C. Reliable persistence

| Requirement | Status | Evidence |
|---|---|---|
| SQLite as the initial backend | Done | `st/store/sqlite_db.py` |
| Explicit transaction boundaries | Done | `BEGIN IMMEDIATE`, savepoints for nesting, rollback on any exception |
| Schema migrations | Done | versioned, checksummed, reversible; `tests/test_migrations.py` |
| Safe initialisation | Done | `Database.migrate()` is idempotent; a newer database is refused |
| Consistent write behaviour | Done | one writer, WAL, retry with backoff, no silent drops |
| Concurrency and locking tests | Done | 6 threads, 72 appends, one gapless chain; 4 threads, one side effect |
| Backup and recovery strategy | Done | `VACUUM INTO` backup, restore test compares count, head hash and chain |
| Integrity verification | Done | `PRAGMA integrity_check`, `foreign_key_check`, chain verification |
| Crash-safe persistence | Done | attempt committed before the side effect; real process kill in tests |
| Replaceable persistence layer | Done by construction | contracts do not import the store; the caveat about serialisation guarantees is documented |

## 4D. Idempotency and retry safety

| Requirement | Status | Evidence |
|---|---|---|
| Logical operation id, idempotency key and attempt id kept separate | Done | `CorrelationIds`, `OperationRecord`, `AttemptRecord` |
| Key stable across retries | Done | derived from project, logical operation, tool and arguments only |
| Attempt ids unique per attempt | Done | ULID per attempt, unique index on `(operation_id, attempt_number)` |
| Attempt id or number never used to derive a new key | Done | the key function has no attempt parameter; a test changes every other input to prove sensitivity |
| Designed for side effect + crash + restart | Done | attempt row committed before the call; recovery scan at start |
| No blind repeat of an irreversible operation | Done | `requires_manual_review` when the effect cannot be verified |
| Explicit reconciliation state | Done | 5 recovery states, per operation, plus an event for each transition |
| Which operations need tool-level idempotency or verification | Done | `docs/idempotency-and-recovery.md` section "Which operations need tool-level idempotency or verification" |

## 4E. Security foundation

| Requirement | Status | Evidence |
|---|---|---|
| Deny by default | Done | registry miss, missing permission, missing approval all deny |
| Unknown tools never execute automatically | Done | `ToolNotRegistered`, no other code path executes a tool |
| Unknown permissions never implicitly approved | Done | enum rejects unknown permission strings at registration |
| Unregistered tool servers rejected | Done | `McpToolRegistry.get()` raises `UnregisteredServer` |
| Invalid or conflicting schemas rejected | Done | `assert_supported`, `SchemaConflict` on conflicting re-registration and on schema change |
| Authorisation independent of model decisions | Done | policy reads registry, mode table, task context, validated approval; `approved: true` in a request fails validation |
| External content treated as untrusted input | Done | provenance per origin, task taint, taint-sensitive capabilities need approval |
| Provenance and trust metadata | Done | 9 provenance kinds, 3 trust levels, default map, `TaintSet` |
| No reliance on quoting or fencing as injection defence | Done | trust is structural, documented in `docs/security.md` |
| Foundation for taint tracking and data-flow restriction | Partly | per-task taint implemented and enforced; propagation across artifacts is not (listed in `docs/limitations.md`) |
| No fake sandbox, no untested security claims | Done | there is no sandbox and the documents say so; `SHELL_UNSANDBOXED` cannot be registered and no mode grants it |

## 5. Windows-first

| Requirement | Status | Evidence |
|---|---|---|
| Windows-native compatibility | Executed on Windows in CI | GitHub Actions `windows-2022`, Python 3.12.10: 145 tests passed, acceptance scenario green. Run: https://github.com/eazab204-crypto/sovereign-twin-2/actions/runs/51772526483. Plus `tests/test_windows_compat.py` static checks |
| No unnecessary Docker, WSL2 or heavy infrastructure | Done | stdlib SQLite, one process, no services |
| No administrator privileges | Done | venv install, user-writable database |
| Reasonable memory and CPU | Done | the full suite plus the demo run in about 7 seconds and under 100 MB |
| Reproducible setup | Done | pinned `requirements.txt`, documented steps |
| Platform limitations documented honestly | Done | `docs/windows-guide.md` and limitation 1 |

## 6. Engineering quality

Clear module boundaries, type annotations throughout, input validation at every
boundary, structured JSON logging with redaction, meaningful exception hierarchy
rooted at `StError` with stable codes, deterministic tests (a `FixedClock` where
time matters), pinned dependencies, documentation matching the code, no fake
implementations, no silent exception swallowing (the executor records any
unexpected exception as a permanent failure with the type and message), no
hardcoded credentials, no unnecessary dependencies.

One deviation worth naming: `pytest` 9.2.0 is a test-only dependency and is not
pinned by a lock file. `docs/dependencies.md` records that a lock file is a
Phase 1 task.

## 7. Testing and acceptance

All twelve required test categories exist and pass:

| # | Category | File |
|---|---|---|
| 1 | Unit tests for all core contracts | `test_contracts.py` |
| 2 | Schema validation tests | `test_schema_validation.py` |
| 3 | Event creation and serialisation | `test_events.py` |
| 4 | Hash-chain integrity | `test_hash_chain.py` |
| 5 | Tampering detection | `test_tampering.py` |
| 6 | Idempotency and retry | `test_idempotency.py` |
| 7 | Crash recovery and reconciliation | `test_crash_recovery.py` |
| 8 | SQLite transactions and migrations | `test_sqlite_transactions.py`, `test_migrations.py` |
| 9 | Concurrency and locking | `test_concurrency.py` |
| 10 | Security default-deny | `test_security_default_deny.py` |
| 11 | Windows compatibility | `test_windows_compat.py` (static) |
| 12 | End-to-end integration | `test_e2e_foundation.py` |

The required demonstration (initialise a project, create a task, record lifecycle
events, execute an operation, retry it, verify the key is stable, interrupt an
operation, restart, reconcile, verify the chain, detect tampering, produce a
receipt) runs in `st.runtime.demo` and is asserted by `test_e2e_foundation.py`.
Observed results are in `docs/test-report.md`.

## 8. Implementation rules

Work was confined to this repository. The legacy `sovereign-twin` repository was
not touched. No existing work was overwritten because there was none: this
repository started empty. No framework was integrated, which is what the brief
asked for at this stage. Small, logically grouped commits were used on a branch;
nothing was merged to `main`.

## 9. Deliverables

| # | Deliverable | Where |
|---|---|---|
| 1 | Implemented source code | `st/`, 145 tests in `tests/` |
| 2 | Updated repository architecture documentation | `docs/architecture-overview.md` |
| 3 | Core contracts specification | `docs/contracts.md` |
| 4 | Event ledger and integrity specification | `docs/event-ledger.md` |
| 5 | Database schema and migration documentation | `docs/persistence.md` |
| 6 | Idempotency and recovery documentation | `docs/idempotency-and-recovery.md` |
| 7 | Security assumptions and limitations | `docs/security.md` |
| 8 | Dependency and licence register | `docs/dependencies.md` |
| 9 | Windows installation and execution guide | `docs/windows-guide.md` |
| 10 | Complete test report with actual results | `docs/test-report.md` |
| 11 | Known limitations and unresolved risks | `docs/limitations.md` |
| 12 | Phase acceptance report | this document |

## 10. Definition of done

| Criterion | Verdict |
|---|---|
| The foundation runs | Yes: `python -m st.runtime.demo` completes and prints evidence |
| It persists data | Yes: events, tasks, operations, receipts and checkpoints survive process restart |
| It survives the required recovery tests | Yes: two real child-process crashes, both reconciled, no side effect repeated |
| It enforces its security defaults | Yes: unknown tool, missing permission, missing approval and taint rules all deny, each with a test |
| It detects integrity violations | Yes: modified, missing and reordered events detected at the right sequence; a full rewrite is detected by the checkpoint |
| It produces verifiable execution records | Yes: receipts carry a digest that recomputes, and the chain head they were built against |
| No unresolved critical security defect | None known in the implemented scope. The gaps in `docs/limitations.md` are absences of features, not defects in what exists |

**Verdict: Phase 0 is complete for the scope defined in the brief.** Acceptance
on Windows is measured in CI (145 tests, acceptance scenario green, run
https://github.com/eazab204-crypto/sovereign-twin-2/actions/runs/51772526483). The only surface not yet measured is the owner's own
laptop, which the Windows guide addresses step by step.
