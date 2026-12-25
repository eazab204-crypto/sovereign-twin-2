"""Approvals bound to one exact action.

An approval names the action digest it was granted for. Consumption is
single-use: once an approval has authorised an execution it cannot authorise a
second one, which stops a replay from becoming a second side effect.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta

from ..clock import iso, parse, utcnow
from ..errors import ApprovalInvalid
from ..ids import action_digest, new_id
from ..ledger import EventLedger
from ..store import Database
from .registry import Risk, ToolSpec

PENDING = "pending"
APPROVED = "approved"
DENIED = "denied"
EXPIRED = "expired"


@dataclass(frozen=True)
class Approval:
    approval_id: str
    task_id: str | None
    operation_id: str | None
    tool_name: str
    action_digest: str
    risk: str
    summary: str
    arguments: dict
    status: str
    requested_at: str
    decided_at: str | None
    decided_by: str | None
    note: str | None
    consumed_at: str | None

    @property
    def usable(self) -> bool:
        return self.status == APPROVED and self.consumed_at is None

    def to_dict(self) -> dict:
        return {
            "approval_id": self.approval_id,
            "task_id": self.task_id,
            "operation_id": self.operation_id,
            "tool_name": self.tool_name,
            "action_digest": self.action_digest,
            "risk": self.risk,
            "summary": self.summary,
            "arguments": self.arguments,
            "status": self.status,
            "requested_at": self.requested_at,
            "decided_at": self.decided_at,
            "decided_by": self.decided_by,
            "note": self.note,
            "consumed_at": self.consumed_at,
        }


class ApprovalService:
    def __init__(self, db: Database, ledger: EventLedger, *, ttl_s: int = 3600):
        self.db = db
        self.ledger = ledger
        self.ttl_s = ttl_s

    def _row(self, row) -> Approval:
        return Approval(
            approval_id=row["approval_id"],
            task_id=row["task_id"],
            operation_id=row["operation_id"],
            tool_name=row["tool_name"],
            action_digest=row["action_digest"],
            risk=row["risk"],
            summary=row["summary"],
            arguments=json.loads(row["arguments"]),
            status=row["status"],
            requested_at=row["requested_at"],
            decided_at=row["decided_at"],
            decided_by=row["decided_by"],
            note=row["note"],
            consumed_at=row["consumed_at"],
        )

    def get(self, approval_id: str) -> Approval:
        row = self.db.query_one("SELECT * FROM approvals WHERE approval_id = ?", (approval_id,))
        if row is None:
            raise ApprovalInvalid(f"unknown approval: {approval_id}")
        return self._row(row)

    def request(self, *, task_id: str, tool_name: str, arguments: dict, spec: ToolSpec,
                risk: Risk | str, summary: str) -> Approval:
        """Create (or reuse) the pending approval for this exact action."""
        digest = action_digest(tool_name, arguments, task_id)
        existing = self.db.query_one(
            "SELECT * FROM approvals WHERE action_digest = ? AND status = ? ORDER BY requested_at DESC LIMIT 1",
            (digest, PENDING),
        )
        if existing:
            return self._row(existing)
        approval_id = new_id("apr")
        now = iso()
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO approvals (approval_id, task_id, operation_id, tool_name, action_digest, risk, summary,"
                " arguments, status, requested_at) VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?)",
                (approval_id, task_id, tool_name, digest,
                 risk.value if isinstance(risk, Risk) else str(risk), summary,
                 json.dumps(arguments, sort_keys=True, default=str), PENDING, now),
            )
            self.ledger.append(
                "approval.requested",
                task_id=task_id,
                actor="kernel",
                payload={"approval_id": approval_id, "tool": tool_name, "digest": digest,
                         "risk": risk.value if isinstance(risk, Risk) else str(risk), "summary": summary},
            )
        return self.get(approval_id)

    def decide(self, approval_id: str, *, approved: bool, decided_by: str, note: str | None = None) -> Approval:
        approval = self.get(approval_id)
        if approval.status != PENDING:
            raise ApprovalInvalid(f"approval {approval_id} is already {approval.status}")
        if decided_by.strip().lower() in {"", "agent", "kernel", "system", "model"}:
            raise ApprovalInvalid("an approval must come from the owner, not from the system")
        status = APPROVED if approved else DENIED
        now = iso()
        with self.db.transaction():
            self.db.execute(
                "UPDATE approvals SET status = ?, decided_at = ?, decided_by = ?, note = ? WHERE approval_id = ?",
                (status, now, decided_by, note, approval_id),
            )
            self.ledger.append(
                "approval.decided",
                task_id=approval.task_id,
                actor=decided_by,
                payload={"approval_id": approval_id, "decision": status, "digest": approval.action_digest,
                         "note": note or ""},
            )
        return self.get(approval_id)

    def expire_stale(self) -> list[str]:
        """Mark pending approvals past their TTL as expired. Returns their ids."""
        cutoff = utcnow() - timedelta(seconds=self.ttl_s)
        expired: list[str] = []
        for row in self.db.query("SELECT * FROM approvals WHERE status = ?", (PENDING,)):
            if parse(row["requested_at"]) < cutoff:
                with self.db.transaction():
                    self.db.execute("UPDATE approvals SET status = ? WHERE approval_id = ?", (EXPIRED, row["approval_id"]))
                    self.ledger.append("approval.expired", task_id=row["task_id"],
                                       payload={"approval_id": row["approval_id"]})
                expired.append(row["approval_id"])
        return expired

    def validate(self, approval_id: str, *, tool_name: str, arguments: dict, task_id: str) -> Approval:
        approval = self.get(approval_id)
        digest = action_digest(tool_name, arguments, task_id)
        if approval.action_digest != digest:
            raise ApprovalInvalid(
                "approval does not cover this action: the digest differs, so the arguments or tool changed"
            )
        if approval.status != APPROVED:
            raise ApprovalInvalid(f"approval {approval_id} is {approval.status}")
        if approval.consumed_at is not None:
            raise ApprovalInvalid(f"approval {approval_id} was already used for another execution")
        if approval.task_id != task_id:
            raise ApprovalInvalid("approval belongs to a different task")
        return approval

    def consume(self, approval_id: str) -> Approval:
        with self.db.transaction():
            self.db.execute("UPDATE approvals SET consumed_at = ? WHERE approval_id = ?", (iso(), approval_id))
        approval = self.get(approval_id)
        self.ledger.append(
            "approval.consumed",
            task_id=approval.task_id,
            actor="kernel",
            payload={"approval_id": approval_id, "digest": approval.action_digest},
        )
        return approval

    def pending(self, task_id: str | None = None) -> list[Approval]:
        if task_id:
            rows = self.db.query("SELECT * FROM approvals WHERE status = ? AND task_id = ? ORDER BY requested_at",
                                 (PENDING, task_id))
        else:
            rows = self.db.query("SELECT * FROM approvals WHERE status = ? ORDER BY requested_at", (PENDING,))
        return [self._row(r) for r in rows]
