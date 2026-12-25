-- Phase 0 schema. Tasks, the audit ledger, operations and approvals.
CREATE TABLE IF NOT EXISTS projects (
    project_id   TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    meta         TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    task_id      TEXT PRIMARY KEY,
    project_id   TEXT NOT NULL REFERENCES projects(project_id),
    parent_id    TEXT REFERENCES tasks(task_id),
    goal         TEXT NOT NULL,
    status       TEXT NOT NULL,
    risk         TEXT NOT NULL DEFAULT 'low',
    tainted      INTEGER NOT NULL DEFAULT 0,
    taint_source TEXT,
    state        TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);

CREATE TABLE IF NOT EXISTS task_transitions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id      TEXT NOT NULL REFERENCES tasks(task_id),
    from_status  TEXT,
    to_status    TEXT NOT NULL,
    reason       TEXT,
    ts           TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_transitions_task ON task_transitions(task_id);

-- Append-only audit ledger. seq is contiguous; hash chains to prev_hash.
CREATE TABLE IF NOT EXISTS events (
    seq          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id     TEXT NOT NULL UNIQUE,
    ts           TEXT NOT NULL,
    task_id      TEXT,
    type         TEXT NOT NULL,
    actor        TEXT NOT NULL,
    causation_id TEXT,
    payload      TEXT NOT NULL,
    prev_hash    TEXT NOT NULL,
    hash         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_task ON events(task_id);
CREATE INDEX IF NOT EXISTS idx_events_type ON events(type);

-- One row per logical operation. idempotency_key is unique: the same logical
-- unit of work can be planned many times but exists once.
CREATE TABLE IF NOT EXISTS operations (
    operation_id    TEXT PRIMARY KEY,
    task_id         TEXT REFERENCES tasks(task_id),
    tool_name       TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    action_digest   TEXT NOT NULL,
    state           TEXT NOT NULL,
    attempt_count   INTEGER NOT NULL DEFAULT 0,
    result          TEXT,
    error           TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_operations_task ON operations(task_id);
CREATE INDEX IF NOT EXISTS idx_operations_state ON operations(state);

CREATE TABLE IF NOT EXISTS attempts (
    attempt_id   TEXT PRIMARY KEY,
    operation_id TEXT NOT NULL REFERENCES operations(operation_id),
    attempt_no   INTEGER NOT NULL,
    started_at   TEXT NOT NULL,
    ended_at     TEXT,
    outcome      TEXT,
    detail       TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_attempts_operation ON attempts(operation_id);

CREATE TABLE IF NOT EXISTS approvals (
    approval_id    TEXT PRIMARY KEY,
    task_id        TEXT REFERENCES tasks(task_id),
    operation_id   TEXT,
    tool_name      TEXT NOT NULL,
    action_digest  TEXT NOT NULL,
    risk           TEXT NOT NULL,
    summary        TEXT NOT NULL,
    arguments      TEXT NOT NULL DEFAULT '{}',
    status         TEXT NOT NULL,
    requested_at   TEXT NOT NULL,
    decided_at     TEXT,
    decided_by     TEXT,
    note           TEXT,
    consumed_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals(status);
CREATE INDEX IF NOT EXISTS idx_approvals_digest ON approvals(action_digest);

CREATE TABLE IF NOT EXISTS receipts (
    receipt_id     TEXT PRIMARY KEY,
    task_id        TEXT REFERENCES tasks(task_id),
    operation_id   TEXT,
    first_seq      INTEGER NOT NULL,
    last_seq       INTEGER NOT NULL,
    chain_head     TEXT NOT NULL,
    payload        TEXT NOT NULL,
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_receipts_task ON receipts(task_id);

CREATE TABLE IF NOT EXISTS artifacts (
    artifact_id  TEXT PRIMARY KEY,
    task_id      TEXT REFERENCES tasks(task_id),
    name         TEXT NOT NULL,
    path         TEXT NOT NULL,
    sha256       TEXT NOT NULL,
    byte_size    INTEGER NOT NULL,
    media_type   TEXT NOT NULL DEFAULT 'application/octet-stream',
    created_at   TEXT NOT NULL
);

-- Tool registrations: the allow-list. A tool that is not here cannot run.
CREATE TABLE IF NOT EXISTS tool_registrations (
    tool_name    TEXT PRIMARY KEY,
    source       TEXT NOT NULL,
    risk         TEXT NOT NULL,
    spec         TEXT NOT NULL,
    enabled      INTEGER NOT NULL DEFAULT 1,
    registered_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mcp_servers (
    server_id    TEXT PRIMARY KEY,
    name         TEXT NOT NULL UNIQUE,
    transport    TEXT NOT NULL,
    config       TEXT NOT NULL,
    status       TEXT NOT NULL,
    last_health  TEXT,
    registered_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recovery_records (
    recovery_id  TEXT PRIMARY KEY,
    operation_id TEXT NOT NULL REFERENCES operations(operation_id),
    reason       TEXT NOT NULL,
    status       TEXT NOT NULL,
    resolution   TEXT,
    detail       TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL,
    resolved_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_recovery_status ON recovery_records(status);
