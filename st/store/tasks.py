"""Project and task persistence.

The task row is a projection. The events are the truth. Every method here writes
both inside one transaction, and :meth:`TaskRepository.replay` rebuilds the task
from the events alone so a test can prove the projection is faithful rather than
assert that it is.
"""

from __future__ import annotations

from typing import Iterable

from ..clock import Clock, SystemClock
from ..contracts.enums import ProvenanceKind, TaskStatus
from ..contracts.event import EventEnvelope
from ..contracts.identity import ActorIdentity
from ..contracts.task import Project, Task, TaskConstraints, ensure_transition
from ..errors import ContractViolation, StoreError
from ..ids import new_id
from ._rows import format_dt, load_json, parse_dt
from .events import EventLedger
from .sqlite_db import Database


class ProjectRepository:
    def __init__(self, db: Database, ledger: EventLedger, *, clock: Clock | None = None) -> None:
        self.db = db
        self.ledger = ledger
        self.clock = clock or SystemClock()

    def create(self, name: str, *, actor: ActorIdentity, correlation_id: str) -> Project:
        project = Project(
            project_id=new_id("prj"),
            name=name,
            created_at=self.clock.now(),
            created_by=actor,
        )
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO projects (project_id, name, created_at, created_by) VALUES (?,?,?,?)",
                (
                    project.project_id,
                    project.name,
                    format_dt(project.created_at),
                    project.created_by.to_canonical_json(),
                ),
            )
            self.ledger.append(
                event_type="project.created",
                actor=actor,
                project_id=project.project_id,
                correlation_id=correlation_id,
                payload={"project": project.to_json_dict()},
                occurred_at=project.created_at,
            )
        return project

    def get(self, project_id: str) -> Project:
        row = self.db.query_one("SELECT * FROM projects WHERE project_id = ?", (project_id,))
        if row is None:
            raise StoreError("project not found", project_id=project_id)
        return Project(
            project_id=row["project_id"],
            name=row["name"],
            created_at=parse_dt(row["created_at"]),
            created_by=ActorIdentity.from_json_dict(load_json(row["created_by"])),
        )

    def find_by_name(self, name: str) -> Project | None:
        row = self.db.query_one(
            "SELECT * FROM projects WHERE name = ? ORDER BY created_at ASC LIMIT 1", (name,)
        )
        if row is None:
            return None
        return Project(
            project_id=row["project_id"],
            name=row["name"],
            created_at=parse_dt(row["created_at"]),
            created_by=ActorIdentity.from_json_dict(load_json(row["created_by"])),
        )

    def exists(self, project_id: str) -> bool:
        return (
            self.db.query_one("SELECT 1 FROM projects WHERE project_id = ?", (project_id,))
            is not None
        )


class TaskRepository:
    def __init__(self, db: Database, ledger: EventLedger, *, clock: Clock | None = None) -> None:
        self.db = db
        self.ledger = ledger
        self.clock = clock or SystemClock()

    # --- writes --------------------------------------------------------------

    def create(
        self,
        *,
        project_id: str,
        goal: str,
        actor: ActorIdentity,
        correlation_id: str,
        agent_role: str = "worker",
        inputs: dict | None = None,
        constraints: TaskConstraints | None = None,
        parent_task_id: str | None = None,
    ) -> Task:
        now = self.clock.now()
        task = Task(
            task_id=new_id("tsk"),
            project_id=project_id,
            parent_task_id=parent_task_id,
            goal=goal,
            agent_role=agent_role,
            inputs=inputs or {},
            constraints=constraints or TaskConstraints(),
            status=TaskStatus.QUEUED,
            correlation_id=correlation_id,
            created_at=now,
            updated_at=now,
        )
        with self.db.transaction():
            self.db.execute(
                """
                INSERT INTO tasks (task_id, project_id, parent_task_id, status, agent_role,
                                   correlation_id, state, created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (
                    task.task_id,
                    task.project_id,
                    task.parent_task_id,
                    task.status.value,
                    task.agent_role,
                    task.correlation_id,
                    task.to_canonical_json(),
                    format_dt(task.created_at),
                    format_dt(task.updated_at),
                ),
            )
            self.ledger.append(
                event_type="task.created",
                actor=actor,
                project_id=project_id,
                task_id=task.task_id,
                correlation_id=correlation_id,
                payload={"task": task.to_json_dict()},
                occurred_at=now,
            )
        return task

    def transition(
        self,
        task_id: str,
        new_status: TaskStatus,
        *,
        actor: ActorIdentity,
        reason: str = "",
    ) -> Task:
        task = self.get(task_id)
        ensure_transition(task.status, new_status)
        now = self.clock.now()
        updated = task.model_copy(update={"status": new_status, "updated_at": now})
        with self.db.transaction():
            self._store(updated)
            self.ledger.append(
                event_type="task.transitioned",
                actor=actor,
                project_id=task.project_id,
                task_id=task_id,
                correlation_id=task.correlation_id,
                payload={
                    "from": task.status.value,
                    "to": new_status.value,
                    "reason": reason,
                },
                occurred_at=now,
            )
        return updated

    def mark_tainted(
        self,
        task_id: str,
        sources: Iterable[ProvenanceKind],
        *,
        actor: ActorIdentity,
        source_ref: str | None = None,
    ) -> Task:
        task = self.get(task_id)
        incoming = tuple(sorted({ProvenanceKind(s) for s in sources}, key=str))
        if not incoming:
            return task
        merged = tuple(sorted(set(task.taint_sources) | set(incoming), key=str))
        now = self.clock.now()
        updated = task.model_copy(
            update={"tainted": True, "taint_sources": merged, "updated_at": now}
        )
        with self.db.transaction():
            self._store(updated)
            self.ledger.append(
                event_type="task.tainted",
                actor=actor,
                project_id=task.project_id,
                task_id=task_id,
                correlation_id=task.correlation_id,
                payload={"sources": [s.value for s in incoming], "source_ref": source_ref},
                occurred_at=now,
            )
        return updated

    def record_artifact(self, task_id: str, artifact_ref: str, *, actor: ActorIdentity) -> Task:
        task = self.get(task_id)
        if artifact_ref in task.artifacts:
            return task
        now = self.clock.now()
        updated = task.model_copy(
            update={"artifacts": (*task.artifacts, artifact_ref), "updated_at": now}
        )
        with self.db.transaction():
            self._store(updated)
            self.ledger.append(
                event_type="task.artifact_recorded",
                actor=actor,
                project_id=task.project_id,
                task_id=task_id,
                correlation_id=task.correlation_id,
                payload={"artifact": artifact_ref},
                occurred_at=now,
            )
        return updated

    # --- reads ---------------------------------------------------------------

    def get(self, task_id: str) -> Task:
        row = self.db.query_one("SELECT * FROM tasks WHERE task_id = ?", (task_id,))
        if row is None:
            raise StoreError("task not found", task_id=task_id)
        return Task.model_validate(load_json(row["state"]))

    def list(
        self, *, project_id: str | None = None, status: TaskStatus | None = None
    ) -> tuple[Task, ...]:
        clauses: list[str] = []
        params: list[object] = []
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        if status:
            clauses.append("status = ?")
            params.append(status.value)
        sql = "SELECT * FROM tasks"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at ASC"
        return tuple(
            Task.model_validate(load_json(row["state"]))
            for row in self.db.query_all(sql, tuple(params))
        )

    def events(self, task_id: str) -> tuple[EventEnvelope, ...]:
        return tuple(self.ledger.iter_events(task_id=task_id))

    def replay(self, task_id: str) -> Task:
        """Rebuild the task from its events only. Raises if the log is inconsistent."""

        events = self.events(task_id)
        if not events:
            raise StoreError("no events for task", task_id=task_id)
        created = events[0]
        if created.event_type != "task.created":
            raise ContractViolation(
                "the first event for a task must be task.created",
                task_id=task_id,
                first_event=created.event_type,
            )
        payload = self.ledger.migrated_payload(created)
        task = Task.model_validate(payload["task"])

        for envelope in events[1:]:
            if envelope.event_type == "task.transitioned":
                body = self.ledger.migrated_payload(envelope)
                if body["from"] != task.status.value:
                    raise ContractViolation(
                        "transition event does not match the replayed state",
                        task_id=task_id,
                        seq=envelope.sequence,
                        replayed=task.status.value,
                        event_from=body["from"],
                    )
                task = task.model_copy(
                    update={
                        "status": TaskStatus(body["to"]),
                        "updated_at": envelope.occurred_at,
                    }
                )
            elif envelope.event_type == "task.tainted":
                body = self.ledger.migrated_payload(envelope)
                merged = tuple(
                    sorted(
                        set(task.taint_sources) | {ProvenanceKind(s) for s in body["sources"]},
                        key=str,
                    )
                )
                task = task.model_copy(
                    update={
                        "tainted": True,
                        "taint_sources": merged,
                        "updated_at": envelope.occurred_at,
                    }
                )
            elif envelope.event_type == "task.artifact_recorded":
                body = self.ledger.migrated_payload(envelope)
                artifact = body["artifact"]
                if artifact not in task.artifacts:
                    task = task.model_copy(
                        update={
                            "artifacts": (*task.artifacts, artifact),
                            "updated_at": envelope.occurred_at,
                        }
                    )
        return task

    def assert_replay_matches(self, task_id: str) -> bool:
        """True when the replayed task is byte-identical to the stored projection."""

        stored = self.get(task_id)
        replayed = self.replay(task_id)
        return stored.to_canonical_json() == replayed.to_canonical_json()

    # --- internals -----------------------------------------------------------

    def _store(self, task: Task) -> None:
        self.db.execute(
            """
            UPDATE tasks
               SET status = ?, agent_role = ?, state = ?, updated_at = ?
             WHERE task_id = ?
            """,
            (
                task.status.value,
                task.agent_role,
                task.to_canonical_json(),
                format_dt(task.updated_at),
                task.task_id,
            ),
        )
