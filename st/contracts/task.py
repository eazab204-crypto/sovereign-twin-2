"""Task and project contracts.

A task is the unit of resumption, of approval and of delivery. It is also the
unit that accumulates taint: once untrusted content has entered a task, the
fact is on the task record itself, not only in a variable somewhere in a loop.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, StringConstraints, model_validator

from ..errors import InvalidTransition
from ..ids import CorrelationId, ProjectId, TaskId
from .base import ContractModel, UtcDatetime
from .enums import ProvenanceKind, TaskStatus
from .identity import ActorIdentity

AgentRole = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,31}$")]
Goal = Annotated[str, StringConstraints(min_length=1, max_length=4000)]

#: Permitted lifecycle transitions. Anything not listed here is refused.
ALLOWED_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.QUEUED: frozenset({TaskStatus.RUNNING, TaskStatus.CANCELLED}),
    TaskStatus.RUNNING: frozenset(
        {
            TaskStatus.WAITING_APPROVAL,
            TaskStatus.BLOCKED,
            TaskStatus.STALLED,
            TaskStatus.DONE,
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
        }
    ),
    TaskStatus.WAITING_APPROVAL: frozenset(
        {TaskStatus.RUNNING, TaskStatus.FAILED, TaskStatus.CANCELLED}
    ),
    TaskStatus.BLOCKED: frozenset({TaskStatus.RUNNING, TaskStatus.FAILED, TaskStatus.CANCELLED}),
    TaskStatus.STALLED: frozenset({TaskStatus.RUNNING, TaskStatus.FAILED, TaskStatus.CANCELLED}),
    TaskStatus.DONE: frozenset(),
    TaskStatus.FAILED: frozenset(),
    TaskStatus.CANCELLED: frozenset(),
}

TERMINAL_STATUSES = frozenset({TaskStatus.DONE, TaskStatus.FAILED, TaskStatus.CANCELLED})


def ensure_transition(current: TaskStatus, new: TaskStatus) -> None:
    """Raise :class:`InvalidTransition` unless ``current -> new`` is permitted."""

    if new not in ALLOWED_TRANSITIONS[current]:
        allowed = ", ".join(sorted(s.value for s in ALLOWED_TRANSITIONS[current])) or "none"
        raise InvalidTransition(
            f"illegal task transition {current.value} -> {new.value}",
            current=current.value,
            requested=new.value,
            allowed=allowed,
        )


class TaskConstraints(ContractModel):
    deadline: UtcDatetime | None = None
    budget_steps: int = Field(default=40, ge=1, le=1000)
    allowed_tools: tuple[str, ...] = ()
    max_risk: str = Field(default="critical", pattern=r"^(low|medium|high|critical)$")


class Project(ContractModel):
    project_id: ProjectId
    name: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    created_at: UtcDatetime
    created_by: ActorIdentity


class Task(ContractModel):
    task_id: TaskId
    project_id: ProjectId
    parent_task_id: TaskId | None = None
    goal: Goal
    agent_role: AgentRole
    inputs: dict = Field(default_factory=dict)
    constraints: TaskConstraints = Field(default_factory=TaskConstraints)
    status: TaskStatus = TaskStatus.QUEUED
    artifacts: tuple[str, ...] = ()
    tainted: bool = False
    taint_sources: tuple[ProvenanceKind, ...] = ()
    correlation_id: CorrelationId
    created_at: UtcDatetime
    updated_at: UtcDatetime

    @model_validator(mode="after")
    def _taint_consistent(self) -> "Task":
        if self.tainted != bool(self.taint_sources):
            raise ValueError(
                "tainted flag and taint_sources disagree; both are set by the kernel together"
            )
        return self

    def can_transition_to(self, new: TaskStatus) -> bool:
        return new in ALLOWED_TRANSITIONS[self.status]

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES

    def tool_allowed(self, tool_name: str) -> bool:
        """An empty allowlist means "no extra limit beyond policy"."""

        return not self.constraints.allowed_tools or tool_name in self.constraints.allowed_tools
