"""Action request, execution result and action receipt.

Three shapes, three jobs:

* ``ActionRequest`` - what the kernel is about to do, with the identifiers and
  the declared risk attached before anything runs.
* ``ExecutionResult`` - what the tool returned, with its provenance.
* ``ActionReceipt`` - the kernel's record that the action happened, bound to the
  ledger event that proves it.

Keeping them apart is what lets a receipt stay trustworthy even when a tool
returns nonsense.
"""

from __future__ import annotations

from pydantic import Field, model_validator

from ..ids import ActionId, AttemptId, CorrelationId, OperationId, ProjectId, ReceiptId, TaskId
from .action_helpers import require_consistent_status
from .base import ContractModel, UtcDatetime
from .context import HASH_PATTERN, IdempotencyKey
from .enums import ActionStatus, RiskClass, SideEffectClass
from .failure import FailureInfo
from .identity import ActorIdentity, ToolIdentity
from .provenance import Provenance


class ActionRequest(ContractModel):
    action_id: ActionId
    project_id: ProjectId
    task_id: TaskId
    tool: ToolIdentity
    arguments: dict = Field(default_factory=dict)
    risk: RiskClass = RiskClass.LOW
    side_effect: SideEffectClass = SideEffectClass.NONE
    logical_operation_id: OperationId
    attempt_id: AttemptId | None = None
    idempotency_key: IdempotencyKey
    correlation_id: CorrelationId
    requested_at: UtcDatetime
    requested_by: ActorIdentity
    taint: tuple[Provenance, ...] = Field(default_factory=tuple)
    approval_id: str | None = Field(default=None, pattern=r"^apr_[0-9A-HJKMNP-TV-Z]{26}$")

    def action_digest(self) -> str:
        """Digest that an approval is bound to.

        It covers the tool, its pinned schema, the arguments and the risk class.
        Change any of them and the approval no longer matches.
        """

        from .canonical import hash_document

        return hash_document(
            {
                "project_id": self.project_id,
                "task_id": self.task_id,
                "tool": self.tool.to_json_dict(),
                "arguments": self.arguments,
                "risk": self.risk.value,
                "side_effect": self.side_effect.value,
            }
        )


class ResultProvenance(ContractModel):
    server_id: str = Field(default="native", max_length=80)
    transport: str = Field(default="native", pattern=r"^(native|stdio|http|sandbox)$")
    trusted: bool = False


class ExecutionResult(ContractModel):
    status: ActionStatus
    output: dict | None = None
    error: FailureInfo | None = None
    artifacts: tuple[str, ...] = ()
    duration_ms: int = Field(default=0, ge=0)
    provenance: ResultProvenance = Field(default_factory=ResultProvenance)

    @model_validator(mode="after")
    def _status_matches_body(self) -> "ExecutionResult":
        require_consistent_status(self.status, self.error)
        return self


class ActionReceipt(ContractModel):
    receipt_id: ReceiptId
    action_id: ActionId
    project_id: ProjectId
    task_id: TaskId
    attempt_id: AttemptId
    status: ActionStatus
    output: dict | None = None
    error: FailureInfo | None = None
    started_at: UtcDatetime
    finished_at: UtcDatetime
    duration_ms: int = Field(default=0, ge=0)
    idempotency_key: IdempotencyKey
    side_effect_committed: bool = False
    event_hash: str = Field(
        pattern=HASH_PATTERN, description="hash of the ledger event that records this action"
    )
    reconciled: bool = False

    @model_validator(mode="after")
    def _status_matches_body(self) -> "ActionReceipt":
        require_consistent_status(self.status, self.error)
        if self.finished_at < self.started_at:
            raise ValueError("finished_at is before started_at")
        return self
