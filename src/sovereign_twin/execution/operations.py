"""Logical operations, attempts and idempotency.

A logical operation is one intended effect. An attempt is one try at it. The
distinction is what makes recovery honest:

* The operation row is written *before* the side effect and committed *after*.
* A crash between those two points leaves the row in `attempted`. That state
  means "we do not know", so recovery refuses to run the effect again.
* `idempotency_key` is unique, so a retry of the same logical work finds the
  existing row instead of creating a second effect.

This is the part LangGraph does not give us. Its checkpoint replays a node after
an interruption, which is correct for graph state and wrong for money, messages
and file writes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from ..clock import iso
from ..errors import SovereignError
from ..ids import new_id, sha256_text
from ..ledger import EventLedger
from ..store import Database

PLANNED = "planned"
ATTEMPTED = "attempted"
COMMITTED = "committed"
FAILED = "failed"
UNCERTAIN = "uncertain"


@dataclass(frozen=True)
class Operation:
    operation_id: str
    task_id: str | None
    tool_name: str
    idempotency_key: str
    action_digest: str
    state: str
    attempt_count: int
    result: dict | None
    error: str | None
    created_at: str
    updated_at: str

    def to_dict(self) -> dict:
        return {
            "operation_id": self.operation_id,
            "task_id": self.task_id,
            "tool_name": self.tool_name,
            "idempotency_key": self.idempotency_key,
            "action_digest": self.action_digest,
            "state": self.state,
            "attempt_count": self.attempt_count,
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def default_key(task_id: str, tool_name: str, arguments: dict, step: int | None = None) -> str:
    material = json.dumps(
        {"task": task_id, "tool": tool_name, "arguments": arguments, "step": step},
        sort_keys=True, separators=(",", ":"), default=str,
    )
    return f"op-{sha256_text(material)[:40]}"


class OperationService:
    def __init__(self, db: Database, ledger: EventLedger):
        self.db = db
        self.ledger = ledger

    def _row(self, row) -> Operation:
        return Operation(
            operation_id=row["operation_id"],
            task_id=row["task_id"],
            tool_name=row["tool_name"],
            idempotency_key=row["idempotency_key"],
            action_digest=row["action_digest"],
            state=row["state"],
            attempt_count=row["attempt_count"],
            result=json.loads(row["result"]) if row["result"] else None,
            error=row["error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get(self, operation_id: str) -> Operation:
        row = self.db.query_one("SELECT * FROM operations WHERE operation_id = ?", (operation_id,))
        if row is None:
            raise SovereignError(f"unknown operation: {operation_id}")
        return self._row(row)

    def find(self, idempotency_key: str) -> Operation | None:
        row = self.db.query_one("SELECT * FROM operations WHERE idempotency_key = ?", (idempotency_key,))
        return self._row(row) if row else None

    def plan(self, *, task_id: str, tool_name: str, arguments: dict, action_digest: str,
             idempotency_key: str) -> Operation:
        """Create the operation, or return the existing one for the same key."""
        existing = self.find(idempotency_key)
        if existing is not None:
            return existing
        operation_id = new_id("op")
        now = iso()
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO operations (operation_id, task_id, tool_name, idempotency_key, action_digest, state,"
                " attempt_count, result, error, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 0, NULL, NULL, ?, ?)",
                (operation_id, task_id, tool_name, idempotency_key, action_digest, PLANNED, now, now),
            )
            self.ledger.append(
                "operation.planned",
                task_id=task_id,
                payload={"operation_id": operation_id, "tool": tool_name,
                         "idempotency_key": idempotency_key, "digest": action_digest},
            )
        return self.get(operation_id)

    def begin_attempt(self, operation_id: str) -> str:
        operation = self.get(operation_id)
        if operation.state in {COMMITTED, UNCERTAIN}:
            raise SovereignError(f"operation {operation_id} is {operation.state}; it cannot be attempted again")
        attempt_id = new_id("att")
        now = iso()
        attempt_no = operation.attempt_count + 1
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO attempts (attempt_id, operation_id, attempt_no, started_at, outcome) VALUES (?, ?, ?, ?, NULL)",
                (attempt_id, operation_id, attempt_no, now),
            )
            self.db.execute(
                "UPDATE operations SET state = ?, attempt_count = ?, updated_at = ? WHERE operation_id = ?",
                (ATTEMPTED, attempt_no, now, operation_id),
            )
            self.ledger.append(
                "operation.attempted",
                task_id=operation.task_id,
                payload={"operation_id": operation_id, "attempt_id": attempt_id, "attempt_no": attempt_no,
                         "tool": operation.tool_name},
            )
        return attempt_id

    def commit(self, operation_id: str, *, attempt_id: str, result: dict) -> Operation:
        now = iso()
        with self.db.transaction():
            self.db.execute(
                "UPDATE operations SET state = ?, result = ?, error = NULL, updated_at = ? WHERE operation_id = ?",
                (COMMITTED, json.dumps(result, sort_keys=True, default=str), now, operation_id),
            )
            self.db.execute(
                "UPDATE attempts SET ended_at = ?, outcome = ?, detail = ? WHERE attempt_id = ?",
                (now, "committed", json.dumps({"result_digest": sha256_text(json.dumps(result, sort_keys=True, default=str))}),
                 attempt_id),
            )
            operation = self.get(operation_id)
            self.ledger.append(
                "operation.committed",
                task_id=operation.task_id,
                payload={"operation_id": operation_id, "attempt_id": attempt_id, "tool": operation.tool_name,
                         "result_digest": sha256_text(json.dumps(result, sort_keys=True, default=str))},
            )
        return self.get(operation_id)

    def fail(self, operation_id: str, *, attempt_id: str, error: str) -> Operation:
        now = iso()
        with self.db.transaction():
            self.db.execute(
                "UPDATE operations SET state = ?, error = ?, updated_at = ? WHERE operation_id = ?",
                (FAILED, error, now, operation_id),
            )
            self.db.execute(
                "UPDATE attempts SET ended_at = ?, outcome = ?, detail = ? WHERE attempt_id = ?",
                (now, "failed", json.dumps({"error": error}), attempt_id),
            )
            operation = self.get(operation_id)
            self.ledger.append(
                "operation.failed",
                task_id=operation.task_id,
                payload={"operation_id": operation_id, "attempt_id": attempt_id, "error": error},
            )
        return self.get(operation_id)

    def mark_uncertain(self, operation_id: str, *, reason: str) -> Operation:
        now = iso()
        with self.db.transaction():
            self.db.execute(
                "UPDATE operations SET state = ?, error = ?, updated_at = ? WHERE operation_id = ?",
                (UNCERTAIN, reason, now, operation_id),
            )
            operation = self.get(operation_id)
            self.ledger.append(
                "operation.uncertain",
                task_id=operation.task_id,
                payload={"operation_id": operation_id, "reason": reason},
            )
        return self.get(operation_id)

    def in_flight(self) -> list[Operation]:
        rows = self.db.query("SELECT * FROM operations WHERE state IN (?, ?) ORDER BY created_at", (PLANNED, ATTEMPTED))
        return [self._row(r) for r in rows]

    def attempts(self, operation_id: str) -> list[dict]:
        return [dict(r) for r in self.db.query(
            "SELECT * FROM attempts WHERE operation_id = ? ORDER BY attempt_no", (operation_id,))]

    def by_task(self, task_id: str) -> list[Operation]:
        return [self._row(r) for r in self.db.query(
            "SELECT * FROM operations WHERE task_id = ? ORDER BY created_at", (task_id,))]

    def for_tool(self, tool_name: str) -> list[Operation]:
        return [self._row(r) for r in self.db.query(
            "SELECT * FROM operations WHERE tool_name = ? ORDER BY created_at", (tool_name,))]
