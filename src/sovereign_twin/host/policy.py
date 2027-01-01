"""Risk classification for the host's actions (T8).

The Phase 0 policy engine decides by tool: a tool either needs an approval or it
does not. That is enough for a tool whose every call is the same act, and not
enough for ``host.windows_act``, where one call is a harmless click on a button
and the next closes a document with unsaved work in it.

So this is a subclass, not a second engine: the same registry, the same
approvals, the same digest, and the same refusal when approvals are disabled.
The only addition is that the arguments are inspected before the decision is
returned, and a sensitive call is escalated to the approval ladder.

The rules are also written into the tool description, so a planner can avoid
them rather than discover them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..errors import PolicyDenied
from ..policy.engine import Decision
from ..policy.registry import Risk
from ..software.policy import SoftwarePolicy
from ..tasks import Task
from .windows_tools import ACT, PROCESS

#: Accelerators that destroy or escape the current state. Refused without an
#: approval, whatever the field they land in.
DESTRUCTIVE_ACCELERATORS = frozenset({
    "alt+f4", "ctrl+w", "ctrl+q", "ctrl+shift+esc", "win+r", "ctrl+alt+delete",
    "shift+delete", "alt+shift+f4",
})

#: Words in a control's name or automation id that mark a path or command field.
PATH_FIELD_WORDS = ("path", "command", "cmd", "shell", "address", "filename",
                    "file name", "run", "location", "target")

#: Text that looks like a path or a command rather than a sentence.
PATH_TEXT_MARKERS = ("\\", "/", "://", ".exe", ".bat", ".cmd", ".ps1", ".dll",
                     "cmd.", "powershell", "reg add", "schtasks", "net user")


@dataclass(frozen=True)
class Finding:
    """What the classifier saw in one call."""

    sensitive: bool = False
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"sensitive": self.sensitive, "reasons": list(self.reasons)}


def _looks_like_a_path_or_command(text: str) -> bool:
    lowered = text.strip().lower()
    if not lowered:
        return False
    if any(marker in lowered for marker in PATH_TEXT_MARKERS):
        return True
    # A bare drive path such as C:notes.txt, or a UNC path.
    return len(lowered) > 2 and lowered[1] == ":" and lowered[0].isalpha()


def classify_act(arguments: dict) -> Finding:
    """Is this particular call one of the three sensitive shapes?"""
    reasons: list[str] = []
    for step in arguments.get("steps") or []:
        action = str(step.get("action") or "")
        if action == "close_window":
            reasons.append(
                "close_window can discard unsaved work: it is treated as sensitive "
                "for every window, not only the ones that look like documents"
            )
        if action in ("type", "set_value"):
            text = str(step.get("text") or "")
            if _looks_like_a_path_or_command(text):
                reasons.append(f"{action} writes a path or a command")
        if action in ("keypress", "key"):
            keys = step.get("keys") or []
            pressed = "+".join(str(key) for key in keys).lower().replace(" ", "")
            if pressed in DESTRUCTIVE_ACCELERATORS:
                reasons.append(f"{pressed} is a destructive accelerator")
    return Finding(sensitive=bool(reasons), reasons=reasons)


def classify_process(arguments: dict) -> Finding:
    """Is this particular process call one of the sensitive shapes?

    Inspecting a process this host launched is a read of a record we already own,
    so it stays at the tool's own risk class. Terminating signals processes, so it
    goes to the approval ladder, and the approval digest covers the exact call,
    which names the process reference.
    """
    if str(arguments.get("action") or "") == "terminate":
        return Finding(sensitive=True, reasons=[
            "terminate signals every process in the launched tree: it needs an owner "
            "approval bound to this process reference"
        ])
    return Finding()


def finding_for(tool_name: str, arguments: dict) -> Finding:
    if tool_name == ACT:
        return classify_act(arguments)
    if tool_name == PROCESS:
        return classify_process(arguments)
    return Finding()


class HostPolicyEngine(SoftwarePolicy):
    """The runtime's own engine, plus the per-call classifier for ``host.windows_act``.

    It extends ``SoftwarePolicy``, not the bare ``PolicyEngine``, on purpose. The
    host tools are registered by the runtime now, so this classifier sits in front
    of a runtime that also runs the software tools: extending the plain engine
    would have dropped the command-argument rules and let a denied command reach
    process creation. A subclass keeps one chain of authority, with the host
    classification added at the end of it.
    """

    def evaluate(self, *, task: Task, tool_name: str, arguments: dict) -> Decision:
        decision = super().evaluate(task=task, tool_name=tool_name, arguments=arguments)
        finding = finding_for(tool_name, arguments)
        if not finding.sensitive:
            return decision
        if decision.requires_approval:
            decision.reasons.extend(finding.reasons)
            return decision
        if not self.approvals_enabled:
            raise PolicyDenied(
                "this action is sensitive and approvals are disabled; refusing rather than allowing",
                tool=tool_name, detail={"reasons": finding.reasons},
            )
        decision.requires_approval = True
        if decision.risk.rank < Risk.HIGH.rank:
            decision.risk = Risk.HIGH
        decision.reasons.extend(finding.reasons)
        decision.reasons.append("a sensitive action needs an owner approval bound to these exact steps")
        return decision


def install_host_policy(runtime: Any) -> HostPolicyEngine:
    """Put the classifier in front of every path that evaluates policy.

    The runtime builds the plain engine; the host entry point replaces the three
    references to it, so the workflow nodes and the executor cannot disagree
    about whether a call is sensitive.
    """
    engine = HostPolicyEngine(runtime.registry, approvals_enabled=runtime.settings.approvals_enabled)
    runtime.policy = engine
    runtime.executor.policy = engine
    runtime.nodes.policy = engine
    return engine
