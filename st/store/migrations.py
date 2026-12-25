"""Database schema and its migrations.

Migrations are forward-only in production and reversible for tests. Each one is
a named SQL script with a checksum recorded when it is applied, so a database
that was migrated by a different build can be spotted instead of trusted.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..contracts.base import ContractModel
from ..contracts.canonical import sha256_hex


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    up: str
    down: str


class MigrationReport(ContractModel):
    applied: tuple[int, ...] = ()
    reverted: tuple[int, ...] = ()
    current_version: int
    target_version: int

    @property
    def changed(self) -> bool:
        return bool(self.applied or self.reverted)


def checksum(migration: Migration) -> str:
    return "sha256:" + sha256_hex((migration.up + "\n--\n" + migration.down).encode("utf-8"))


V1_UP = """
CREATE TABLE projects (
    project_id  TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    created_by  TEXT NOT NULL
);

CREATE TABLE tasks (
    task_id         TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(project_id),
    parent_task_id  TEXT REFERENCES tasks(task_id),
    status          TEXT NOT NULL,
    agent_role      TEXT NOT NULL,
    correlation_id  TEXT NOT NULL,
    state           TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX idx_tasks_project_status ON tasks(project_id, status);

CREATE TABLE events (
    seq                       INTEGER PRIMARY KEY,
    event_id                  TEXT NOT NULL UNIQUE,
    event_type                TEXT NOT NULL,
    schema_version            INTEGER NOT NULL,
    occurred_at               TEXT NOT NULL,
    local_tz                  TEXT NOT NULL,
    local_utc_offset_minutes  INTEGER NOT NULL,
    actor                     TEXT NOT NULL,
    project_id                TEXT NOT NULL,
    task_id                   TEXT,
    correlation_id            TEXT NOT NULL,
    logical_operation_id      TEXT,
    attempt_id                TEXT,
    payload                   TEXT NOT NULL,
    prev_hash                 TEXT NOT NULL,
    hash                      TEXT NOT NULL,
    recorded_at               TEXT NOT NULL
);
CREATE INDEX idx_events_project_seq ON events(project_id, seq);
CREATE INDEX idx_events_task_seq ON events(task_id, seq);
CREATE INDEX idx_events_correlation ON events(correlation_id);
CREATE UNIQUE INDEX idx_events_hash ON events(hash);

CREATE TRIGGER events_no_update BEFORE UPDATE ON events
BEGIN
    SELECT RAISE(ABORT, 'the event ledger is append-only: UPDATE is refused');
END;

CREATE TRIGGER events_no_delete BEFORE DELETE ON events
BEGIN
    SELECT RAISE(ABORT, 'the event ledger is append-only: DELETE is refused');
END;

CREATE TABLE operations (
    operation_id      TEXT PRIMARY KEY,
    project_id        TEXT NOT NULL,
    task_id           TEXT NOT NULL,
    tool_name         TEXT NOT NULL,
    idempotency_key   TEXT NOT NULL UNIQUE,
    arguments_digest  TEXT NOT NULL,
    arguments         TEXT NOT NULL,
    side_effect       TEXT NOT NULL,
    risk              TEXT NOT NULL,
    status            TEXT NOT NULL,
    recovery_state    TEXT NOT NULL,
    recovery_reason   TEXT NOT NULL DEFAULT '',
    attempt_count     INTEGER NOT NULL DEFAULT 0,
    result            TEXT,
    failure           TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX idx_operations_recovery ON operations(status, recovery_state);

CREATE TABLE operation_attempts (
    attempt_id      TEXT PRIMARY KEY,
    operation_id    TEXT NOT NULL REFERENCES operations(operation_id),
    attempt_number  INTEGER NOT NULL,
    status          TEXT NOT NULL,
    started_at      TEXT NOT NULL,
    finished_at     TEXT,
    error_code      TEXT,
    event_seq       INTEGER,
    UNIQUE (operation_id, attempt_number)
);

CREATE TABLE approvals (
    approval_id    TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL,
    task_id        TEXT NOT NULL,
    action_id      TEXT NOT NULL,
    action_digest  TEXT NOT NULL,
    risk           TEXT NOT NULL,
    reason         TEXT NOT NULL,
    requested_at   TEXT NOT NULL,
    expires_at     TEXT,
    status         TEXT NOT NULL,
    decided_at     TEXT,
    decided_by     TEXT,
    decision_note  TEXT
);
CREATE INDEX idx_approvals_status ON approvals(status, requested_at);

CREATE TABLE receipts (
    receipt_id       TEXT PRIMARY KEY,
    action_id        TEXT NOT NULL,
    project_id       TEXT NOT NULL,
    task_id          TEXT NOT NULL,
    attempt_id       TEXT NOT NULL,
    status           TEXT NOT NULL,
    idempotency_key  TEXT NOT NULL,
    body             TEXT NOT NULL,
    created_at       TEXT NOT NULL
);
CREATE INDEX idx_receipts_task ON receipts(task_id, created_at);
CREATE INDEX idx_receipts_key ON receipts(idempotency_key);

CREATE TABLE integrity_checkpoints (
    checkpoint_id  TEXT PRIMARY KEY,
    created_at     TEXT NOT NULL,
    upto_seq       INTEGER NOT NULL,
    head_hash      TEXT NOT NULL,
    algorithm      TEXT NOT NULL,
    signature      TEXT,
    signer         TEXT,
    external_ref   TEXT
);
"""

V1_DOWN = """
DROP TABLE IF EXISTS integrity_checkpoints;
DROP TABLE IF EXISTS receipts;
DROP TABLE IF EXISTS approvals;
DROP TABLE IF EXISTS operation_attempts;
DROP TABLE IF EXISTS operations;
DROP TRIGGER IF EXISTS events_no_delete;
DROP TRIGGER IF EXISTS events_no_update;
DROP TABLE IF EXISTS events;
DROP TABLE IF EXISTS tasks;
DROP TABLE IF EXISTS projects;
"""

MIGRATIONS: tuple[Migration, ...] = (
    Migration(version=1, name="foundation", up=V1_UP, down=V1_DOWN),
)
