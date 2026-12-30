"""The bridge between an execution engine and the kernel's tool boundary.

OpenHands decides what to do; the kernel decides whether it may happen. This is
the only place the two meet. Every action the engine proposes becomes one kernel
tool call, with the kernel's policy, approval, operation record, verification and
receipt. There is no second execution path, and no bypass mode: an action the
kernel refuses comes back to the engine as a refusal observation it has to live
with.

The engine's conversation is engine state. It is written as an artifact when a
run ends, never into the task's state, so a restarted engine cannot rewrite the
record of what the task did.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..errors import ApprovalRequired, PolicyDenied, SovereignError


@dataclass(frozen=True)
class Action:
    """One thing the engine wants to do."""

    tool: str
    arguments: dict


@dataclass(frozen=True)
class Observation:
    """What came back, in the shape an engine can read."""

    tool: str
    ok: bool
    result: dict | None = None
    refusal: str | None = None
    paused_for_approval: str | None = None


@dataclass
class RunBudget:
    """A run stops when it has spent its actions or its time, and says which."""

    max_actions: int = 20
    max_wall_clock_s: float = 600.0
    actions: int = 0
    spent_s: float = 0.0

    def charge(self, seconds: float) -> None:
        self.actions += 1
        self.spent_s += max(seconds, 0.0)

    def exhausted(self) -> str | None:
        if self.actions >= self.max_actions:
            return "action budget"
        if self.spent_s >= self.max_wall_clock_s:
            return "wall-clock budget"
        return None


class GovernedToolExecutor:
    """The kernel's executor, seen through the narrow shape an engine needs."""

    def __init__(self, *, executor, allowed_tools: set[str], budget: RunBudget | None = None):
        self.executor = executor
        self.allowed_tools = set(allowed_tools)
        self.budget = budget or RunBudget()

    def call(self, task, action: Action, *, seconds: float = 0.0) -> Observation:
        if action.tool not in self.allowed_tools:
            # The run's own allowlist is narrower than the registry: an engine
            # cannot reach a tool its run was not granted.
            return Observation(tool=action.tool, ok=False,
                               refusal=f"{action.tool} is outside this run's allowed tools")
        stopped = self.budget.exhausted()
        if stopped is not None:
            return Observation(tool=action.tool, ok=False, refusal=f"the run stopped at its {stopped}")
        self.budget.charge(seconds)
        try:
            result = self.executor.execute(task, action.tool, action.arguments)
        except ApprovalRequired as needed:
            # Pausing is not failing: the engine gets an observation it can
            # resume from once the owner decides.
            return Observation(tool=action.tool, ok=False, paused_for_approval=needed.approval_id,
                               refusal=f"approval required: {needed.approval_id}")
        except PolicyDenied as denied:
            return Observation(tool=action.tool, ok=False, refusal=denied.reason)
        except SovereignError as exc:
            return Observation(tool=action.tool, ok=False, refusal=f"{type(exc).__name__}: {exc}")
        return Observation(tool=action.tool, ok=True, result=result.result)
