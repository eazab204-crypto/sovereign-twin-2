"""Enumerations shared by the contracts.

String values are the persisted form. Renaming a member is a schema change and
needs a migration; adding one does not.
"""

from __future__ import annotations

from enum import Enum


class TaskStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    BLOCKED = "blocked"
    STALLED = "stalled"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ActorKind(str, Enum):
    OWNER = "owner"
    KERNEL = "kernel"
    AGENT = "agent"
    SYSTEM = "system"
    TOOL = "tool"
    EXTERNAL = "external"


class RiskClass(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class SideEffectClass(str, Enum):
    """How bad a repeat of this action would be.

    This drives crash recovery, so it is a property of the tool, declared at
    registration and never inferred at call time.
    """

    NONE = "none"  # pure read; repeating is harmless
    IDEMPOTENT = "idempotent"  # safe to repeat by contract
    REVERSIBLE = "reversible"  # repeat has an undo path
    IRREVERSIBLE = "irreversible"  # money, messages, deletes: never auto-repeat


class Permission(str, Enum):
    FS_READ = "fs.read"
    FS_WRITE = "fs.write"
    SHELL_SANDBOX = "shell.sandbox"
    NETWORK = "network"
    BROWSER = "browser"
    SPEND = "spend"
    MESSAGE = "message"
    #: Never granted by any mode. Present so that a tool asking for it is
    #: denied loudly instead of silently matching nothing.
    SHELL_UNSANDBOXED = "shell.unsandboxed"


class PermissionMode(str, Enum):
    READ_ONLY = "read_only"
    GUARDED = "guarded"
    WORKSPACE = "workspace"
    FULL = "full"


class ActionStatus(str, Enum):
    OK = "ok"
    ERROR = "error"
    DENIED = "denied"
    TIMEOUT = "timeout"
    RECONCILED = "reconciled"
    SKIPPED_DUPLICATE = "skipped_duplicate"


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    EXPIRED = "expired"


class OperationStatus(str, Enum):
    """Lifecycle of one logical operation, keyed by its idempotency key."""

    PENDING = "pending"
    IN_FLIGHT = "in_flight"
    SUCCEEDED = "succeeded"
    FAILED_RETRYABLE = "failed_retryable"
    FAILED_PERMANENT = "failed_permanent"
    CANCELLED = "cancelled"


class FailureClass(str, Enum):
    TRANSIENT = "transient"
    PERMANENT = "permanent"
    DENIED = "denied"
    TIMEOUT = "timeout"
    INTEGRITY = "integrity"
    UNKNOWN = "unknown"


class RecoveryState(str, Enum):
    NOT_REQUIRED = "not_required"
    NEEDS_RECONCILIATION = "needs_reconciliation"
    RECONCILED_SUCCEEDED = "reconciled_succeeded"
    RECONCILED_NOT_EXECUTED = "reconciled_not_executed"
    REQUIRES_MANUAL_REVIEW = "requires_manual_review"


class ProvenanceKind(str, Enum):
    """Where a piece of content came from.

    Tracked structurally, by origin, not by looking for phrases in the text.
    Quoting or fencing external text is formatting; this is the actual control.
    """

    OWNER_INSTRUCTION = "owner_instruction"
    SYSTEM_POLICY = "system_policy"
    AGENT_OUTPUT = "agent_output"
    MODEL_SUMMARY = "model_summary"
    BROWSER_CONTENT = "browser_content"
    FILE_DOCUMENT = "file_document"
    MCP_RESPONSE = "mcp_response"
    EXTERNAL_AGENT_OUTPUT = "external_agent_output"
    TOOL_OUTPUT = "tool_output"


class TrustLevel(str, Enum):
    TRUSTED = "trusted"
    SEMI_TRUSTED = "semi_trusted"
    UNTRUSTED = "untrusted"
