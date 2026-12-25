# Persistence, schema and migrations

Source: `st/store/sqlite_db.py`, `st/store/migrations.py`.

SQLite is the initial backend because the architecture says so and nothing in
Phase 0 contradicts it: one file, no service, no administrator rights, WAL for
concurrent readers and a single writer, and `VACUUM INTO` for consistent backups.

## Pragmas applied on every connection

| Pragma | Value | Why |
|---|---|---|
| `journal_mode` | `wal` | readers do not block the writer |
| `synchronous` | `full` | the last committed event survives a power cut |
| `foreign_keys` | `on` | tasks cannot point at a project that does not exist |
| `busy_timeout` | 15000 ms | wait for the writer rather than failing instantly |

`isolation_level=None` puts transaction control in our hands: every write path
issues `BEGIN IMMEDIATE` explicitly, so a write never starts as a reader and then
fails to upgrade under contention.

## Transactions

`Database.transaction()` is a context manager:

- depth 0 issues `BEGIN IMMEDIATE`, commits on success, rolls back on any
  exception and re-raises.
- a nested call opens a `SAVEPOINT` instead, so an inner failure rolls back only
  the inner block. This is what lets `TaskRepository.transition` call
  `EventLedger.append` inside its own transaction and still be atomic as a pair.
- `database is locked` is retried with jittered backoff, then surfaced as a
  `StoreError`. No write is dropped silently.

One connection per thread, created lazily. No connection is shared between
threads, so there is no lock ordering to get wrong inside `sqlite3`.

## Tables

| Table | Rows are | Key |
|---|---|---|
| `projects` | projects | `project_id` |
| `tasks` | the task projection, plus a `state` column holding the canonical JSON of the whole `Task` | `task_id` |
| `events` | the ledger | `seq` (primary key, gapless), unique `event_id`, unique `hash` |
| `operations` | one row per logical operation | `operation_id`, unique `idempotency_key` |
| `operation_attempts` | one row per try | `attempt_id`, unique `(operation_id, attempt_number)` |
| `approvals` | approval requests and their decision | `approval_id` |
| `receipts` | stored action receipts, body as canonical JSON | `receipt_id` |
| `integrity_checkpoints` | pinned chain heads | `checkpoint_id` |
| `schema_migrations` | applied migrations with checksum and timestamp | `version` |

Indexes cover the reads that exist: events by project, task and correlation;
tasks by project and status; operations by status and recovery state; receipts by
task and idempotency key; approvals by status.

Two triggers on `events` abort `UPDATE` and `DELETE` with an explicit message.
They are a guard against accident and casual tampering, not against an attacker
with the file: such an attacker drops the trigger first, which is exactly what
the tamper test does before measuring the hash chain.

## Migrations

`MIGRATIONS` is an ordered tuple of `Migration(version, name, up, down)`. Each
migration:

- must be contiguous (version n+1 follows n), or the runner raises;
- records its version, name, a sha256 checksum of the SQL and the applied time;
- runs inside a single `executescript` wrapped in `BEGIN IMMEDIATE ... COMMIT`,
  so a failure leaves the schema untouched;
- can be reversed. `rollback_to(0)` is exercised by a test on a **copy** of the
  database, then the copy is migrated forward again and used. The original is
  never rolled back.

A database whose recorded version is newer than the build is refused with
`MigrationError` instead of being migrated optimistically.

## Backup and recovery

`Database.backup_to(path)` uses `VACUUM INTO`, which writes a consistent copy
without stopping writers. A test backs up a live ledger, opens the copy, checks
`PRAGMA integrity_check` is `ok`, and asserts the copy has the same event count,
the same head hash and a chain that verifies.

`integrity_check()` returns the SQLite verdict (`ok` when healthy) and
`foreign_key_check()` is available for the same purpose.

## Replacing the backend

The domain contracts do not import the store, and the store does not import the
runtime. A future Postgres or file-backed backend reimplements the repository
methods (`ProjectRepository`, `TaskRepository`, `EventLedger`, `OperationStore`,
`ReceiptStore`, `ApprovalStore`, `CheckpointStore`) and nothing in
`st/contracts` or `st/security` changes.

The one property that is not free: a different backend must keep the same
serialisation guarantees (canonical JSON, UTC timestamps, gapless sequence) or
the hashes stop matching. That is written down here because it is the first thing
to get wrong.
