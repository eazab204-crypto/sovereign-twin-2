"""Execution context and the identifier triple.

Three identifiers are kept strictly separate, because conflating them is how
systems repeat side effects:

* ``correlation_id`` - one user-visible request. Spans tasks.
* ``logical_operation_id`` - one operation that must happen at most once.
* ``attempt_id`` - one try at that operation. Unique per try, never an input to
  the idempotency key.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, StringConstraints

from ..ids import AttemptId, CorrelationId, OperationId, ProjectId, TaskId
from .base import ContractModel, UtcDatetime
from .enums import PermissionMode
from .identity import ActorIdentity, AgentIdentity
from .provenance import Provenance

HASH_PATTERN = r"^sha256:[0-9a-f]{64}$"
IdempotencyKey = Annotated[str, StringConstraints(pattern=HASH_PATTERN)]


class CorrelationIds(ContractModel):
    correlation_id: CorrelationId
    logical_operation_id: OperationId | None = None
    attempt_id: AttemptId | None = None
    idempotency_key: IdempotencyKey | None = None


class ExecutionContext(ContractModel):
    """Everything policy needs to decide, and nothing it does not.

    Note what is absent: no model output, no self-declared permission and no
    caller-supplied approval flag. Approval arrives as a validated
    :class:`~st.contracts.approval.ApprovalDecision` or not at all.
    """

    project_id: ProjectId
    task_id: TaskId
    agent: AgentIdentity
    owner: ActorIdentity
    permission_mode: PermissionMode = PermissionMode.GUARDED
    correlation: CorrelationIds
    deadline: UtcDatetime | None = None
    sandboxed: bool = True
    taint: tuple[Provenance, ...] = Field(default_factory=tuple)
    tool_allowlist: tuple[str, ...] = ()

    def taint_kinds(self) -> tuple[str, ...]:
        return tuple(sorted({p.kind.value for p in self.taint}))

    def has_untrusted_input(self) -> bool:
        return any(p.is_untrusted() for p in self.taint)
