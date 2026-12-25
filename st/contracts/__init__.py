"""Core contracts.

These are the stable, versioned shapes every other component speaks. They are
deliberately independent of any model provider, workflow engine or execution
framework: nothing here imports LangGraph, MCP, Playwright, an HTTP client or a
model SDK.
"""

from .action import ActionReceipt, ActionRequest, ExecutionResult, ResultProvenance
from .approval import ApprovalDecision, ApprovalRequest, validate_decision
from .base import ContractModel, UtcDatetime
from .canonical import canonical_bytes, canonical_json, hash_document, sha256_hex
from .context import CorrelationIds, ExecutionContext
from .enums import (
    ActionStatus,
    ActorKind,
    ApprovalStatus,
    FailureClass,
    Permission,
    PermissionMode,
    ProvenanceKind,
    RecoveryState,
    RiskClass,
    SideEffectClass,
    TaskStatus,
    TrustLevel,
)
from .event import GENESIS_HASH, EventEnvelope
from .failure import FailureInfo, RecoveryStatus
from .identity import ActorIdentity, AgentIdentity, ToolIdentity
from .provenance import DEFAULT_TRUST, Provenance
from .task import ALLOWED_TRANSITIONS, Project, Task, TaskConstraints, ensure_transition
from .versioning import (
    CONTRACT_SCHEMA_VERSION,
    EVENT_SCHEMA_VERSION,
    SUPPORTED_EVENT_SCHEMA_VERSIONS,
    migrate_event_payload,
)

__all__ = [
    "ActionReceipt",
    "ActionRequest",
    "ActionStatus",
    "ActorIdentity",
    "ActorKind",
    "AgentIdentity",
    "ALLOWED_TRANSITIONS",
    "ApprovalDecision",
    "ApprovalRequest",
    "ApprovalStatus",
    "CONTRACT_SCHEMA_VERSION",
    "ContractModel",
    "CorrelationIds",
    "DEFAULT_TRUST",
    "EVENT_SCHEMA_VERSION",
    "EventEnvelope",
    "ExecutionContext",
    "ExecutionResult",
    "FailureClass",
    "FailureInfo",
    "GENESIS_HASH",
    "Permission",
    "PermissionMode",
    "Project",
    "Provenance",
    "ProvenanceKind",
    "RecoveryState",
    "RecoveryStatus",
    "ResultProvenance",
    "RiskClass",
    "SUPPORTED_EVENT_SCHEMA_VERSIONS",
    "SideEffectClass",
    "Task",
    "TaskConstraints",
    "TaskStatus",
    "ToolIdentity",
    "TrustLevel",
    "UtcDatetime",
    "canonical_bytes",
    "canonical_json",
    "ensure_transition",
    "hash_document",
    "migrate_event_payload",
    "sha256_hex",
    "validate_decision",
]
