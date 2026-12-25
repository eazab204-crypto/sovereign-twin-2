"""Approval contract and validation.

Two rules are structural rather than procedural:

1. Only the owner can decide. A decision recorded by anything else fails
   validation, so an agent cannot approve its own action by writing a row.
2. A decision is bound to one exact action digest. Approving "send the email"
   does not approve a different recipient, and re-using the approval for a
   modified action fails.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, StringConstraints, model_validator

from ..errors import ApprovalInvalid
from ..ids import ActionId, ApprovalId, ProjectId, TaskId
from .base import ContractModel, UtcDatetime
from .context import HASH_PATTERN
from .enums import ActorKind, ApprovalStatus, RiskClass
from .identity import ActorIdentity


class ApprovalRequest(ContractModel):
    approval_id: ApprovalId
    project_id: ProjectId
    task_id: TaskId
    action_id: ActionId
    action_digest: str = Field(pattern=HASH_PATTERN)
    risk: RiskClass
    reason: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    requested_at: UtcDatetime
    expires_at: UtcDatetime | None = None
    status: ApprovalStatus = ApprovalStatus.PENDING

    @model_validator(mode="after")
    def _expiry_after_request(self) -> "ApprovalRequest":
        if self.expires_at is not None and self.expires_at <= self.requested_at:
            raise ValueError("expires_at must be after requested_at")
        return self


class ApprovalDecision(ContractModel):
    approval_id: ApprovalId
    decision: ApprovalStatus
    action_digest: str = Field(pattern=HASH_PATTERN)
    decided_by: ActorIdentity
    decided_at: UtcDatetime
    note: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _only_owner_decides(self) -> "ApprovalDecision":
        if self.decided_by.kind is not ActorKind.OWNER:
            raise ValueError("only the owner can decide an approval")
        if self.decision not in {ApprovalStatus.APPROVED, ApprovalStatus.DENIED}:
            raise ValueError("a decision must be approved or denied")
        return self


def validate_decision(
    request: ApprovalRequest,
    decision: ApprovalDecision,
    *,
    at: UtcDatetime | None = None,
) -> ApprovalDecision:
    """Validate that ``decision`` authorises ``request`` right now."""

    if decision.approval_id != request.approval_id:
        raise ApprovalInvalid(
            "decision does not belong to this approval request",
            approval_id=request.approval_id,
            decision_approval_id=decision.approval_id,
        )
    if decision.action_digest != request.action_digest:
        raise ApprovalInvalid(
            "approval was granted for a different action",
            expected=request.action_digest,
            got=decision.action_digest,
        )
    if decision.decision is not ApprovalStatus.APPROVED:
        raise ApprovalInvalid(
            "approval was denied",
            approval_id=request.approval_id,
            decision=decision.decision.value,
        )
    if decision.decided_at < request.requested_at:
        raise ApprovalInvalid("decision predates the request", approval_id=request.approval_id)
    if request.expires_at is not None:
        reference = at or decision.decided_at
        if reference > request.expires_at:
            raise ApprovalInvalid(
                "approval expired before use",
                approval_id=request.approval_id,
                expires_at=request.expires_at.isoformat(),
            )
    return decision
