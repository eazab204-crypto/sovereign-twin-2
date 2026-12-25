# Persistence, idempotency and recovery

Two different stores, on purpose.

| Store | File | Mutability | Purpose |
|---|---|---|---|
| Ledger and state | `ST_DB_PATH` | append-only ledger, mutable state tables | evidence and task state |
| Workflow checkpoints | `ST_CHECKPOINT_PATH` | rewritten constantly | LangGraph engine state |

## Logical operation vs attempt

```
operations: one row per intended effect, idempotency_key UNIQUE
attempts:   one row per try, with its own attempt id
```

The operation row is written **before** the side effect and committed **after**.
The gap between those two writes is the only place a crash can create ambiguity,
and it is exactly what recovery looks at.

## What happens on a crash

1. `recover` scans for operations in `attempted`.
2. Each becomes `uncertain`, gets a `recovery_records` row and a
   `recovery.required` ledger event.
3. Nothing runs. Ever. Not automatically, not "because it probably didn't happen".
4. A human supplies evidence and a resolution:
   `confirmed_applied` -> the operation is committed;
   `confirmed_not_applied` -> the operation is failed, and a retry is allowed.
5. A retry of an irreversible action still needs a fresh owner approval, because
   recovery restores consistency, not authority.

## Replay

`ToolExecutor` looks up the idempotency key before doing anything. A committed
operation returns its recorded result with `cached: true` and no second side
effect. That is what makes a retried workflow step safe.

## Migrations and backup

Migrations are numbered SQL files with a recorded SHA-256. An edited migration is
refused rather than silently skipped; a fix is a new file. `Database.backup_to`
uses SQLite's backup API to produce a consistent copy while the database is open.

## Evidence

`tests/test_recovery.py` covers: an interrupted effect being marked uncertain, a
resolution without evidence being refused, `confirmed_applied` then replay
producing exactly one effect, `confirmed_not_applied` then retry producing the
effect once, and a planned-but-never-attempted operation not being treated as a
recovery case.
