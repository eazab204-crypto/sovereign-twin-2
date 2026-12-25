"""Approval persistence.

The store refuses to record a decision that does not validate against its
request, so an invalid approval cannot reach the policy engine by way of the
database.
"""

from __future__ import annotations

from ..clock import Clock, SystemClock
from ..contracts.approval import ApprovalDecision, ApprovalRequest, validate_decision
from ..contracts.enums import ApprovalStatus
from ..contracts.identity import ActorIdentity
from ._rows import format_dt, load_json, parse_dt
from .sqlite_db import Database


class ApprovalStore:
    def __init__(self, db: Database, *, clock: Clock | None = None) -> None:
        self.db = db
        self.clock = clock or SystemClock()

    def request(self, request: ApprovalRequest) -> ApprovalRequest:
        self.db.execute(
            """
            INSERT INTO approvals (approval_id, project_id, task_id, action_id, action_digest,
                                   risk, reason, requested_at, expires_at, status)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                request.approval_id,
                request.project_id,
                request.task_id,
                request.action_id,
                request.action_digest,
                request.risk.value,
                request.reason,
                format_dt(request.requested_at),
                format_dt(request.expires_at) if request.expires_at else None,
                request.status.value,
            ),
        )
        return request

    def get(self, approval_id: str) -> ApprovalRequest:
        row = self.db.query_one("SELECT * FROM approvals WHERE approval_id = ?", (approval_id,))
        if row is None:
            raise KeyError(approval_id)
        return ApprovalRequest(
            approval_id=row["approval_id"],
            project_id=row["project_id"],
            task_id=row["task_id"],
            action_id=row["action_id"],
            action_digest=row["action_digest"],
            risk=row["risk"],
            reason=row["reason"],
            requested_at=parse_dt(row["requested_at"]),
            expires_at=parse_dt(row["expires_at"]) if row["expires_at"] else None,
            status=ApprovalStatus(row["status"]),
        )

    def decide(self, decision: ApprovalDecision) -> ApprovalDecision:
        request = self.get(decision.approval_id)
        validate_decision(request, decision, at=self.clock.now())
        self.db.execute(
            """
            UPDATE approvals
               SET status = ?, decided_at = ?, decided_by = ?, decision_note = ?
             WHERE approval_id = ?
            """,
            (
                decision.decision.value,
                format_dt(decision.decided_at),
                decision.decided_by.to_canonical_json(),
                decision.note,
                decision.approval_id,
            ),
        )
        return decision

    def decision_for(self, approval_id: str) -> ApprovalDecision | None:
        row = self.db.query_one(
            "SELECT * FROM approvals WHERE approval_id = ? AND decided_at IS NOT NULL",
            (approval_id,),
        )
        if row is None:
            return None
        return ApprovalDecision(
            approval_id=row["approval_id"],
            decision=ApprovalStatus(row["status"]),
            action_digest=row["action_digest"],
            decided_by=ActorIdentity.from_json_dict(load_json(row["decided_by"])),
            decided_at=parse_dt(row["decided_at"]),
            note=row["decision_note"],
        )

    def pending(self) -> tuple[ApprovalRequest, ...]:
        rows = self.db.query_all(
            "SELECT * FROM approvals WHERE status = ? ORDER BY requested_at ASC",
            (ApprovalStatus.PENDING.value,),
        )
        return tuple(
            ApprovalRequest(
                approval_id=row["approval_id"],
                project_id=row["project_id"],
                task_id=row["task_id"],
                action_id=row["action_id"],
                action_digest=row["action_digest"],
                risk=row["risk"],
                reason=row["reason"],
                requested_at=parse_dt(row["requested_at"]),
                expires_at=parse_dt(row["expires_at"]) if row["expires_at"] else None,
                status=ApprovalStatus(row["status"]),
            )
            for row in rows
        )
