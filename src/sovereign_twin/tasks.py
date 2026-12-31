"""Task and project lifecycle.

The task is the unit of resumption, approval and delivery. Its status changes
are explicit, recorded twice (state and ledger) and impossible to skip: an
unknown transition raises instead of being written.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .clock import iso
from .errors import SovereignError
from .ids import new_id
from .ledger import EventLedger
from .store import Database

QUEUED = "queued"
RUNNING = "running"
WAITING_APPROVAL = "waiting_approval"
BLOCKED = "blocked"
DONE = "done"
FAILED = "failed"
CANCELLED = "cancelled"

STATUSES = (QUEUED, RUNNING, WAITING_APPROVAL, BLOCKED, DONE, FAILED, CANCELLED)
TERMINAL = frozenset({DONE, FAILED, CANCELLED})

ALLOWED: dict[str, frozenset[str]] = {
    QUEUED: frozenset({RUNNING, BLOCKED, FAILED, CANCELLED}),
    RUNNING: frozenset({WAITING_APPROVAL, BLOCKED, DONE, FAILED, CANCELLED}),
    WAITING_APPROVAL: frozenset({RUNNING, BLOCKED, FAILED, CANCELLED}),
    BLOCKED: frozenset({RUNNING, FAILED, CANCELLED}),
    DONE: frozenset(),
    FAILED: frozenset(),
    CANCELLED: frozenset(),
}


@dataclass(frozen=True)
class Task:
    task_id: str
    project_id: str
    parent_id: str | None
    goal: str
    status: str
    risk: str
    tainted: bool
    taint_source: str | None
    state: dict
    created_at: str
    updated_at: str

    @property
    def terminal(self) -> bool:
        return self.status in TERMINAL

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "project_id": self.project_id,
            "parent_id": self.parent_id,
            "goal": self.goal,
            "status": self.status,
            "risk": self.risk,
            "tainted": self.tainted,
            "taint_source": self.taint_source,
            "state": self.state,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class TaskService:
    def __init__(self, db: Database, ledger: EventLedger):
        self.db = db
        self.ledger = ledger

    # -- projects ----------------------------------------------------------
    def create_project(self, name: str, meta: dict | None = None) -> dict:
        project_id = new_id("prj")
        now = iso()
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO projects (project_id, name, meta, created_at) VALUES (?, ?, ?, ?)",
                (project_id, name, json.dumps(meta or {}, sort_keys=True), now),
            )
            self.ledger.append("project.created", payload={"project_id": project_id, "name": name})
        return {"project_id": project_id, "name": name, "meta": meta or {}, "created_at": now}

    def get_project(self, project_id: str) -> dict | None:
        row = self.db.query_one("SELECT * FROM projects WHERE project_id = ?", (project_id,))
        if row is None:
            return None
        return {"project_id": row["project_id"], "name": row["name"],
                "meta": json.loads(row["meta"]), "created_at": row["created_at"]}

    # -- workspace binding -------------------------------------------------
    def bind_workspace(self, task_id: str, workspace_id: str) -> str:
        """Bind a task to the workspace it may touch. One workspace per task."""
        task = self.get(task_id)
        if task.terminal:
            raise SovereignError(f"task {task_id} is {task.status}; it cannot be bound to a workspace")
        if self.db.query_one("SELECT 1 FROM workspaces WHERE workspace_id = ?", (workspace_id,)) is None:
            # Imported here so the task service does not depend on the software
            # package at import time, which would close a cycle through policy.
            from .software.workspace import WorkspaceError

            raise WorkspaceError(f"unknown workspace: {workspace_id}")
        now = iso()
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO task_workspaces (task_id, workspace_id, bound_at) VALUES (?, ?, ?)"
                " ON CONFLICT(task_id) DO UPDATE SET workspace_id = excluded.workspace_id,"
                " bound_at = excluded.bound_at",
                (task_id, workspace_id, now),
            )
            self.ledger.append("task.workspace_bound", task_id=task_id,
                               payload={"workspace_id": workspace_id})
        return workspace_id

    def workspace_for_task(self, task_id: str) -> str | None:
        row = self.db.query_one("SELECT workspace_id FROM task_workspaces WHERE task_id = ?", (task_id,))
        return row["workspace_id"] if row else None

    # -- tasks -------------------------------------------------------------
    def create(
        self,
        *,
        project_id: str,
        goal: str,
        risk: str = "low",
        parent_id: str | None = None,
        state: dict | None = None,
        status: str = QUEUED,
    ) -> Task:
        if self.get_project(project_id) is None:
            raise SovereignError(f"unknown project: {project_id}")
        task_id = new_id("tsk")
        now = iso()
        payload_state = state or {}
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO tasks (task_id, project_id, parent_id, goal, status, risk, tainted, taint_source,"
                " state, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 0, NULL, ?, ?, ?)",
                (task_id, project_id, parent_id, goal, status, risk,
                 json.dumps(payload_state, sort_keys=True, default=str), now, now),
            )
            self.db.execute(
                "INSERT INTO task_transitions (task_id, from_status, to_status, reason, ts) VALUES (?, NULL, ?, ?, ?)",
                (task_id, status, "created", now),
            )
            self.ledger.append(
                "task.created",
                task_id=task_id,
                payload={"project_id": project_id, "goal": goal, "risk": risk, "parent_id": parent_id},
            )
        return self.get(task_id)

    def get(self, task_id: str) -> Task:
        row = self.db.query_one("SELECT * FROM tasks WHERE task_id = ?", (task_id,))
        if row is None:
            raise SovereignError(f"unknown task: {task_id}")
        return Task(
            task_id=row["task_id"],
            project_id=row["project_id"],
            parent_id=row["parent_id"],
            goal=row["goal"],
            status=row["status"],
            risk=row["risk"],
            tainted=bool(row["tainted"]),
            taint_source=row["taint_source"],
            state=json.loads(row["state"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list(self, *, project_id: str | None = None, status: str | None = None) -> list[Task]:
        sql, params = "SELECT task_id FROM tasks", []
        clauses = []
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at"
        return [self.get(r["task_id"]) for r in self.db.query(sql, params)]

    def transition(self, task_id: str, to_status: str, reason: str = "") -> Task:
        if to_status not in STATUSES:
            raise SovereignError(f"unknown task status: {to_status}")
        task = self.get(task_id)
        if to_status != task.status and to_status not in ALLOWED[task.status]:
            raise SovereignError(f"illegal transition {task.status} -> {to_status} for {task_id}")
        now = iso()
        with self.db.transaction():
            self.db.execute("UPDATE tasks SET status = ?, updated_at = ? WHERE task_id = ?", (to_status, now, task_id))
            self.db.execute(
                "INSERT INTO task_transitions (task_id, from_status, to_status, reason, ts) VALUES (?, ?, ?, ?, ?)",
                (task_id, task.status, to_status, reason, now),
            )
            self.ledger.append(
                "task.transition",
                task_id=task_id,
                payload={"from": task.status, "to": to_status, "reason": reason},
            )
        return self.get(task_id)

    def update_state(self, task_id: str, patch: dict[str, Any]) -> Task:
        """Merge a patch into the task's free-form state (workflow mirror)."""
        task = self.get(task_id)
        merged = dict(task.state)
        merged.update(patch)
        with self.db.transaction():
            self.db.execute(
                "UPDATE tasks SET state = ?, updated_at = ? WHERE task_id = ?",
                (json.dumps(merged, sort_keys=True, default=str), iso(), task_id),
            )
        return self.get(task_id)

    def taint(self, task_id: str, source: str, *, note: str = "") -> Task:
        """Mark a task as having consumed untrusted content.

        Taint is sticky: it is never cleared inside a task, because content that
        was read once cannot be un-read.
        """
        task = self.get(task_id)
        if task.tainted and task.taint_source == source:
            return task
        with self.db.transaction():
            self.db.execute(
                "UPDATE tasks SET tainted = 1, taint_source = ?, updated_at = ? WHERE task_id = ?",
                (source, iso(), task_id),
            )
            self.ledger.append("task.tainted", task_id=task_id, payload={"source": source, "note": note})
        return self.get(task_id)

    def history(self, task_id: str) -> list[dict]:
        return [
            {"from": r["from_status"], "to": r["to_status"], "reason": r["reason"], "ts": r["ts"]}
            for r in self.db.query("SELECT * FROM task_transitions WHERE task_id = ? ORDER BY id", (task_id,))
        ]
