"""Policy engine: the approval ladder, implemented to fail closed.

Every decision is computed from the registry, the mode's static grant table and
validated owner approvals. Nothing in this module reads model output or a
caller-supplied flag, which is what "authorisation must be independent of
model-generated decisions" means in practice.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import Field

from ..contracts.approval import ApprovalDecision, ApprovalRequest, validate_decision
from ..contracts.base import ContractModel, UtcDatetime
from ..contracts.context import ExecutionContext
from ..contracts.enums import Permission, PermissionMode, RiskClass
from ..errors import ApprovalInvalid
from .registry import ToolSpec


class PolicyVerdict(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


#: What each mode grants. ``SHELL_UNSANDBOXED`` appears nowhere: full access
#: means full filesystem, never unsandboxed execution.
MODE_PERMISSIONS: dict[PermissionMode, frozenset[Permission]] = {
    PermissionMode.READ_ONLY: frozenset({Permission.FS_READ, Permission.NETWORK}),
    PermissionMode.GUARDED: frozenset(
        {Permission.FS_READ, Permission.FS_WRITE, Permission.SHELL_SANDBOX, Permission.NETWORK,
         Permission.BROWSER}
    ),
    PermissionMode.WORKSPACE: frozenset(
        {Permission.FS_READ, Permission.FS_WRITE, Permission.SHELL_SANDBOX, Permission.NETWORK,
         Permission.BROWSER}
    ),
    PermissionMode.FULL: frozenset(
        {Permission.FS_READ, Permission.FS_WRITE, Permission.SHELL_SANDBOX, Permission.NETWORK,
         Permission.BROWSER, Permission.SPEND, Permission.MESSAGE}
    ),
}

#: Risk classes that need a human decision before they run, per mode.
MODE_APPROVAL_RISK: dict[PermissionMode, frozenset[RiskClass]] = {
    PermissionMode.READ_ONLY: frozenset({RiskClass.HIGH, RiskClass.CRITICAL}),
    PermissionMode.GUARDED: frozenset({RiskClass.HIGH, RiskClass.CRITICAL}),
    PermissionMode.WORKSPACE: frozenset({RiskClass.CRITICAL}),
    PermissionMode.FULL: frozenset({RiskClass.CRITICAL}),
}

#: Modes where a high-risk action is expected to pass an LLM reviewer rather
#: than the owner. Recorded in the decision so the reviewer step can be added
#: later without re-deciding policy.
MODE_LLM_REVIEW_RISK: dict[PermissionMode, frozenset[RiskClass]] = {
    PermissionMode.WORKSPACE: frozenset({RiskClass.HIGH}),
}

#: Capabilities that turn untrusted input into an exfiltration or spend path.
TAINT_SENSITIVE_PERMISSIONS = frozenset(
    {Permission.SPEND, Permission.MESSAGE, Permission.FS_WRITE}
)


def mode_permissions(mode: PermissionMode) -> frozenset[Permission]:
    return MODE_PERMISSIONS[mode]


class PolicyDecision(ContractModel):
    verdict: PolicyVerdict
    rule: str
    reasons: tuple[str, ...] = ()
    requires_llm_review: bool = False
    approval_required: bool = False

    @classmethod
    def allow(cls, rule: str, *reasons: str, requires_llm_review: bool = False) -> "PolicyDecision":
        return cls(
            verdict=PolicyVerdict.ALLOW,
            rule=rule,
            reasons=reasons,
            requires_llm_review=requires_llm_review,
        )

    @classmethod
    def deny(cls, rule: str, *reasons: str) -> "PolicyDecision":
        return cls(verdict=PolicyVerdict.DENY, rule=rule, reasons=reasons)

    @classmethod
    def require_approval(cls, rule: str, *reasons: str) -> "PolicyDecision":
        return cls(
            verdict=PolicyVerdict.REQUIRE_APPROVAL,
            rule=rule,
            reasons=reasons,
            approval_required=True,
        )

    @property
    def allowed(self) -> bool:
        return self.verdict is PolicyVerdict.ALLOW


class PolicyEngine:
    """Stateless evaluator. Given the same inputs it always decides the same way."""

    def __init__(self, mode: PermissionMode = PermissionMode.GUARDED) -> None:
        self.mode = mode

    def evaluate(
        self,
        *,
        spec: ToolSpec,
        context: ExecutionContext,
        approval_request: ApprovalRequest | None = None,
        approval_decision: ApprovalDecision | None = None,
        now: datetime | None = None,
    ) -> PolicyDecision:
        mode = context.permission_mode
        granted = MODE_PERMISSIONS[mode]

        # 1. Task-level tool allowlist.
        if context.tool_allowlist and spec.name not in context.tool_allowlist:
            return PolicyDecision.deny(
                "task.tool_allowlist",
                f"tool {spec.name!r} is not in this task's allowlist",
            )

        # 2. Deadline.
        if context.deadline is not None and now is not None and now > context.deadline:
            return PolicyDecision.deny("context.deadline_passed", "the task deadline has passed")

        # 3. Permissions, fail closed on anything the mode does not grant.
        missing = sorted(p.value for p in spec.permissions if p not in granted)
        if missing:
            return PolicyDecision.deny(
                "permission.not_granted",
                f"mode {mode.value!r} does not grant: {', '.join(missing)}",
            )

        # 4. Sandbox requirement.
        if Permission.SHELL_SANDBOX in spec.permissions and not context.sandboxed:
            return PolicyDecision.deny(
                "sandbox.required", "shell tools may only run inside the sandbox"
            )

        # 5. Taint rule: untrusted input plus an egress or spend path needs a human.
        taint_sensitive = bool(spec.permissions & TAINT_SENSITIVE_PERMISSIONS) or spec.egress
        taint_requires_approval = context.has_untrusted_input() and taint_sensitive

        # 6. Risk ladder.
        risk_requires_approval = spec.risk in MODE_APPROVAL_RISK[mode]
        llm_review = spec.risk in MODE_LLM_REVIEW_RISK.get(mode, frozenset())

        needs_approval = risk_requires_approval or taint_requires_approval
        if not needs_approval:
            reasons = [f"risk {spec.risk.value} does not require approval in {mode.value!r}"]
            if llm_review:
                reasons.append("an LLM reviewer pass is expected for this risk class")
            return PolicyDecision.allow("risk.below_threshold", *reasons, requires_llm_review=llm_review)

        # 7. Approval, or refusal. There is no third option.
        if approval_request is None or approval_decision is None:
            reasons = []
            if risk_requires_approval:
                reasons.append(f"risk {spec.risk.value} requires owner approval in {mode.value!r}")
            if taint_requires_approval:
                reasons.append(
                    "task contains untrusted input and this tool can spend, send or write"
                )
            return PolicyDecision.require_approval("approval.missing", *reasons)

        try:
            validate_decision(approval_request, approval_decision, at=now)
        except ApprovalInvalid as exc:
            return PolicyDecision.deny("approval.invalid", str(exc.message))

        return PolicyDecision.allow(
            "approval.valid",
            f"approved by {approval_decision.decided_by.identifier}",
            requires_llm_review=llm_review,
        )
