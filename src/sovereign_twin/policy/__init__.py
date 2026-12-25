"""Authorization: tool registration, risk classification, approvals."""

from .approvals import Approval, ApprovalService
from .engine import Decision, PolicyEngine
from .registry import Risk, SideEffect, ToolRegistry, ToolSpec

__all__ = ["Approval", "ApprovalService", "Decision", "PolicyEngine", "Risk", "SideEffect", "ToolRegistry", "ToolSpec"]
