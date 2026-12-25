"""The policy engine: one place that decides whether an action may run.

The order matters and is deliberate:

1. Unknown or disabled tool -> deny. There is no "default allow" path.
2. Arguments that do not match the declared schema -> deny.
3. A tainted task (it has consumed outside content) escalates any write, send,
   spend or irreversible action to at least `high`, which requires approval.
4. A risk class at or above `high`, or a tool marked as needing approval,
   requires an owner decision bound to the exact action digest.
5. If approvals are disabled, anything that would need one is denied rather
   than allowed. Fail closed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..errors import PolicyDenied
from ..ids import action_digest
from ..tasks import Task
from .registry import Risk, SideEffect, ToolRegistry, ToolSpec

_UNTRUSTED_SENSITIVE = frozenset({SideEffect.WRITE, SideEffect.IRREVERSIBLE, SideEffect.SPEND, SideEffect.SEND})


@dataclass
class Decision:
    allowed: bool
    requires_approval: bool
    risk: Risk
    digest: str
    reasons: list[str] = field(default_factory=list)
    tool: str = ""
    side_effect: SideEffect = SideEffect.NONE

    def to_dict(self) -> dict:
        return {
            "allowed": self.allowed,
            "requires_approval": self.requires_approval,
            "risk": self.risk.value,
            "digest": self.digest,
            "reasons": self.reasons,
            "tool": self.tool,
            "side_effect": self.side_effect.value,
        }


class PolicyEngine:
    def __init__(self, registry: ToolRegistry, *, approvals_enabled: bool = True):
        self.registry = registry
        self.approvals_enabled = approvals_enabled

    def evaluate(self, *, task: Task, tool_name: str, arguments: dict) -> Decision:
        spec: ToolSpec = self.registry.require(tool_name)
        digest = action_digest(tool_name, arguments, task.task_id)
        reasons: list[str] = []

        if task.terminal:
            raise PolicyDenied(f"task is {task.status}; no further actions are allowed", tool=tool_name)

        allowed_tools = task.state.get("allowed_tools")
        if isinstance(allowed_tools, list) and tool_name not in allowed_tools:
            raise PolicyDenied(f"{tool_name} is not in this task's allowed tool set", tool=tool_name)

        self.registry.validate_arguments(tool_name, arguments)

        risk = spec.risk
        if task.tainted and spec.side_effect in _UNTRUSTED_SENSITIVE and risk.rank < Risk.HIGH.rank:
            risk = Risk.HIGH
            reasons.append(f"task tainted by {task.taint_source}; side effect escalated to high")

        requires = spec.requires_approval or risk.rank >= Risk.HIGH.rank
        if requires:
            reasons.append(f"risk {risk.value} requires an owner approval")

        if requires and not self.approvals_enabled:
            raise PolicyDenied(
                f"{tool_name} needs approval but approvals are disabled; refusing rather than allowing",
                tool=tool_name,
            )

        return Decision(
            allowed=True,
            requires_approval=requires,
            risk=risk,
            digest=digest,
            reasons=reasons,
            tool=tool_name,
            side_effect=spec.side_effect,
        )
