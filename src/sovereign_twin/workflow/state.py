"""Workflow state.

Kept small and JSON-serialisable, because it is written to the checkpoint store
on every step. Anything that belongs in the audit ledger is not duplicated here:
the state carries what the next node needs, the ledger carries what happened.
"""

from __future__ import annotations

from typing import Any, TypedDict


class PlanStep(TypedDict, total=False):
    tool: str
    arguments: dict
    why: str


class WorkflowState(TypedDict, total=False):
    task_id: str
    project_id: str
    goal: str
    plan: list[PlanStep]
    plan_source: str
    plan_hint: list[PlanStep]
    step: int
    results: list[dict[str, Any]]
    pending: dict[str, Any] | None
    approval: dict[str, Any] | None
    approval_id: str | None
    approved: bool | None
    status: str
    tainted: bool
    route: dict[str, Any] | None
    error: str | None
    report: dict[str, Any] | None
    #: The workspace as it was before the task ran, so verification can tell
    #: what the task changed from what was already there.
    workspace_snapshot: dict[str, Any] | None
