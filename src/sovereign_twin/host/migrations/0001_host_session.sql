-- Phase 1 host session tables (T5). Additive: nothing in 0001 changes.
--
-- Three single-row tables. They exist so that the three facts the guard must
-- never lose - whether the owner has granted availability, who holds the
-- desktop lease, and what state the session is in - survive a restart.

CREATE TABLE IF NOT EXISTS host_desktop_availability (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    granted_at    TEXT    NOT NULL,
    expires_at    TEXT    NOT NULL,
    revoked_at    TEXT,
    revoke_reason TEXT
);

CREATE TABLE IF NOT EXISTS host_desktop_lease (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    holder      TEXT,
    acquired_at TEXT,
    heartbeat_at TEXT
);

CREATE TABLE IF NOT EXISTS host_session (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    state       TEXT NOT NULL,
    containment TEXT NOT NULL,
    operation_id TEXT,
    detail      TEXT NOT NULL DEFAULT '{}',
    updated_at  TEXT NOT NULL
);
