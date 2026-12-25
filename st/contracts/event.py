"""The event envelope.

Every meaningful thing the kernel does becomes one of these. The envelope is
the unit of audit: if an action is not represented here, the kernel's position
is that it did not happen.

Hashing rule (deliberately narrow): the hash covers the canonical serialisation
of the whole envelope with the ``hash`` field removed, and nothing else. Any
field added later therefore changes the hash of every new event, which is the
correct behaviour: it is a different envelope shape.
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field, StringConstraints, field_validator, model_validator

from ..clock import offset_minutes
from ..errors import ContractViolation
from ..ids import AttemptId, CorrelationId, EventId, OperationId, ProjectId, TaskId
from .base import ContractModel, UtcDatetime
from .canonical import canonical_json, hash_document
from .context import HASH_PATTERN
from .enums import ActorKind
from .identity import ActorIdentity
from .versioning import EVENT_SCHEMA_VERSION, SUPPORTED_EVENT_SCHEMA_VERSIONS

GENESIS_HASH = "sha256:" + ("0" * 64)

EventType = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")]

#: The closed set of event types this build understands. A typo is a contract
#: violation rather than a row that silently means nothing to any reader.
KNOWN_EVENT_TYPES = frozenset(
    {
        "kernel.started",
        "project.created",
        "task.created",
        "task.transitioned",
        "task.tainted",
        "task.artifact_recorded",
        "tool.registered",
        "mcp.server_registered",
        "action.requested",
        "action.approval_required",
        "action.approval_decided",
        "action.denied",
        "action.attempt_started",
        "action.completed",
        "action.failed",
        "action.deduplicated",
        "recovery.scan_completed",
        "recovery.reconciliation_required",
        "recovery.reconciled",
        "recovery.retry_scheduled",
        "recovery.manual_review_required",
        "integrity.checkpoint_created",
        "ledger.verified",
    }
)


class EventEnvelope(ContractModel):
    event_id: EventId
    event_type: EventType
    schema_version: int = Field(default=EVENT_SCHEMA_VERSION, ge=1)
    sequence: int = Field(ge=1, description="1-based position in the ledger, gapless")
    occurred_at: UtcDatetime
    local_tz: str = Field(min_length=1, max_length=64)
    local_utc_offset_minutes: int = Field(ge=-840, le=840)
    actor: ActorIdentity
    project_id: ProjectId
    task_id: TaskId | None = None
    correlation_id: CorrelationId
    logical_operation_id: OperationId | None = None
    attempt_id: AttemptId | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str = Field(pattern=HASH_PATTERN)
    hash: str = Field(pattern=HASH_PATTERN)

    @field_validator("event_type")
    @classmethod
    def _known_type(cls, value: str) -> str:
        if value not in KNOWN_EVENT_TYPES:
            raise ValueError(f"unknown event type {value!r}")
        return value

    @field_validator("schema_version")
    @classmethod
    def _supported_version(cls, value: int) -> int:
        if value not in SUPPORTED_EVENT_SCHEMA_VERSIONS:
            raise ValueError(f"unsupported event schema version {value}")
        return value

    @field_validator("payload")
    @classmethod
    def _payload_is_canonicalisable(cls, value: dict[str, Any]) -> dict[str, Any]:
        try:
            canonical_json(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"event payload is not JSON-serialisable: {exc}") from exc
        return value

    @model_validator(mode="after")
    def _timezone_consistent(self) -> "EventEnvelope":
        try:
            expected = offset_minutes(self.local_tz, self.occurred_at)
        except ContractViolation as exc:
            raise ValueError(str(exc)) from exc
        if expected != self.local_utc_offset_minutes:
            raise ValueError(
                "local_utc_offset_minutes does not match local_tz at occurred_at "
                f"(expected {expected}, got {self.local_utc_offset_minutes})"
            )
        return self

    def hash_body(self) -> dict[str, Any]:
        """The exact object that is hashed: the whole envelope minus the hash."""

        return self.model_dump(mode="json", exclude={"hash"})

    def computed_hash(self) -> str:
        return hash_document(self.hash_body())

    def verify_hash(self) -> bool:
        return self.computed_hash() == self.hash

    @classmethod
    def seal(cls, **fields: Any) -> "EventEnvelope":
        """Build an envelope and compute its hash."""

        draft = cls(hash=GENESIS_HASH, **fields)
        return draft.model_copy(update={"hash": draft.computed_hash()})

    @property
    def is_genesis(self) -> bool:
        return self.sequence == 1 and self.prev_hash == GENESIS_HASH

    def summary(self) -> str:
        return f"#{self.sequence} {self.event_type} {self.event_id}"


def event_hash_of(envelope: EventEnvelope) -> str:
    return envelope.hash


#: Actors that may write to the ledger. Anything else has to arrive as an owner
#: decision through the approval path, not as a raw append.
LEDGER_ACTOR_KINDS = frozenset(
    {ActorKind.KERNEL, ActorKind.OWNER, ActorKind.SYSTEM, ActorKind.AGENT, ActorKind.TOOL}
)
