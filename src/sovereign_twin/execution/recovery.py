"""Crash recovery.

Recovery never re-runs an uncertain effect. It marks the operation uncertain,
records why, and waits for a resolution that comes from evidence: either the
effect is visible (confirmed applied) or it is not (confirmed not applied, which
allows a retry under the same idempotency key).

The rule the brief asks for - never blindly repeat an irreversible operation
after an uncertain crash - is enforced here and not in the caller.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from ..clock import iso
from ..errors import SovereignError
from ..ids import new_id
from ..ledger import EventLedger
from ..store import Database
from .operations import ATTEMPTED, COMMITTED, FAILED, PLANNED, UNCERTAIN, OperationService

OPEN = "open"
RESOLVED = "resolved"

CONFIRMED_APPLIED = "confirmed_applied"
CONFIRMED_NOT_APPLIED = "confirmed_not_applied"


@dataclass(frozen=True)
class RecoveryRecord:
    recovery_id: str
    operation_id: str
    reason: str
    status: str
    resolution: str | None
    detail: dict
    created_at: str
    resolved_at: str | None

    def to_dict(self) -> dict:
        return {
            "recovery_id": self.recovery_id,
            "operation_id": self.operation_id,
            "reason": self.reason,
            "status": self.status,
            "resolution": self.resolution,
            "detail": self.detail,
            "created_at": self.created_at,
            "resolved_at": self.resolved_at,
        }


class RecoveryService:
    def __init__(self, db: Database, ledger: EventLedger, operations: OperationService):
        self.db = db
        self.ledger = ledger
        self.operations = operations

    def _row(self, row) -> RecoveryRecord:
        return RecoveryRecord(
            recovery_id=row["recovery_id"],
            operation_id=row["operation_id"],
            reason=row["reason"],
            status=row["status"],
            resolution=row["resolution"],
            detail=json.loads(row["detail"]),
            created_at=row["created_at"],
            resolved_at=row["resolved_at"],
        )

    def scan(self) -> list[RecoveryRecord]:
        """Find operations left in flight by a previous process."""
        found: list[RecoveryRecord] = []
        for operation in self.operations.in_flight():
            if operation.state == PLANNED:
                # Nothing was attempted, so nothing can have happened. Safe to
                # treat as a no-op rather than a recovery case.
                continue
            existing = self.db.query_one(
                "SELECT * FROM recovery_records WHERE operation_id = ? AND status = ?",
                (operation.operation_id, OPEN),
            )
            if existing:
                found.append(self._row(existing))
                continue
            reason = (
                f"operation {operation.operation_id} ({operation.tool_name}) was in state "
                f"'{operation.state}' with {operation.attempt_count} attempt(s) when the process stopped; "
                "its side effect may or may not have happened"
            )
            recovery_id = new_id("rec")
            now = iso()
            with self.db.transaction():
                self.db.execute(
                    "INSERT INTO recovery_records (recovery_id, operation_id, reason, status, detail, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (recovery_id, operation.operation_id, reason, OPEN,
                     json.dumps({"attempts": self.operations.attempts(operation.operation_id)}, default=str), now),
                )
                self.ledger.append(
                    "recovery.required",
                    task_id=operation.task_id,
                    payload={"recovery_id": recovery_id, "operation_id": operation.operation_id,
                             "tool": operation.tool_name, "reason": reason},
                )
                self.operations.mark_uncertain(operation.operation_id, reason=reason)
            found.append(self._row(self.db.query_one(
                "SELECT * FROM recovery_records WHERE recovery_id = ?", (recovery_id,))))
        return found

    def resolve(self, recovery_id: str, *, resolution: str, evidence: str, resolved_by: str) -> RecoveryRecord:
        if resolution not in {CONFIRMED_APPLIED, CONFIRMED_NOT_APPLIED}:
            raise SovereignError(f"unknown resolution: {resolution}")
        if not evidence.strip():
            raise SovereignError("a recovery resolution needs evidence; a guess is not a resolution")
        record = self._row(self.db.query_one("SELECT * FROM recovery_records WHERE recovery_id = ?", (recovery_id,)))
        if record.status == RESOLVED:
            raise SovereignError(f"recovery {recovery_id} is already resolved")
        operation = self.operations.get(record.operation_id)
        now = iso()
        with self.db.transaction():
            self.db.execute(
                "UPDATE recovery_records SET status = ?, resolution = ?, resolved_at = ?, detail = ? WHERE recovery_id = ?",
                (RESOLVED, resolution, now,
                 json.dumps({**record.detail, "evidence": evidence, "resolved_by": resolved_by}, default=str),
                 recovery_id),
            )
            if resolution == CONFIRMED_APPLIED:
                self.db.execute(
                    "UPDATE operations SET state = ?, updated_at = ? WHERE operation_id = ?",
                    (COMMITTED, now, record.operation_id),
                )
            else:
                self.db.execute(
                    "UPDATE operations SET state = ?, updated_at = ? WHERE operation_id = ?",
                    (FAILED, now, record.operation_id),
                )
            self.ledger.append(
                "recovery.resolved",
                task_id=operation.task_id,
                actor=resolved_by,
                payload={"recovery_id": recovery_id, "operation_id": record.operation_id,
                         "resolution": resolution, "evidence": evidence},
            )
        return self._row(self.db.query_one("SELECT * FROM recovery_records WHERE recovery_id = ?", (recovery_id,)))

    def open_records(self) -> list[RecoveryRecord]:
        return [self._row(r) for r in self.db.query(
            "SELECT * FROM recovery_records WHERE status = ? ORDER BY created_at", (OPEN,))]

    def all_records(self) -> list[RecoveryRecord]:
        return [self._row(r) for r in self.db.query("SELECT * FROM recovery_records ORDER BY created_at")]
