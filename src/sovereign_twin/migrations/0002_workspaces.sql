-- Phase 2, WP-1. The workspace: one row per filesystem root a Phase 2 tool may
-- touch, the trust class that decides whether code may run in it, and the
-- per-commit grants that let an untrusted workspace run code the owner named.
--
-- Additive only. No existing table or column changes.

CREATE TABLE IF NOT EXISTS workspaces (
    workspace_id   TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    root           TEXT NOT NULL,
    kind           TEXT NOT NULL,
    remote         TEXT,
    default_branch TEXT,
    trust          TEXT NOT NULL,
    meta           TEXT NOT NULL DEFAULT '{}',
    created_at     TEXT NOT NULL
);

-- One workspace per root. Two rows on one directory would be two trust
-- decisions on the same files, which is the confusion this table exists to
-- prevent.
CREATE UNIQUE INDEX IF NOT EXISTS idx_workspaces_root ON workspaces(root);

CREATE TABLE IF NOT EXISTS workspace_grants (
    grant_id     TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    kind         TEXT NOT NULL,
    commit_sha   TEXT NOT NULL,
    granted_by   TEXT NOT NULL,
    granted_at   TEXT NOT NULL,
    note         TEXT NOT NULL DEFAULT '',
    revoked_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_workspace_grants_lookup
    ON workspace_grants(workspace_id, kind, commit_sha);

CREATE TABLE IF NOT EXISTS task_workspaces (
    task_id      TEXT PRIMARY KEY REFERENCES tasks(task_id),
    workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
    bound_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_task_workspaces_ws ON task_workspaces(workspace_id);
