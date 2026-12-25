"""Failure and recovery state contracts."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, StringConstraints

from .base import ContractModel, UtcDatetime
from .enums import FailureClass, RecoveryState

FailureCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")]


class FailureInfo(ContractModel):
    code: FailureCode
    message: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    failure_class: FailureClass = FailureClass.UNKNOWN
    retryable: bool = False
    detail: dict = Field(default_factory=dict)

    @classmethod
    def transient(cls, code: str, message: str, **detail) -> "FailureInfo":
        return cls(
            code=code,
            message=message,
            failure_class=FailureClass.TRANSIENT,
            retryable=True,
            detail=detail,
        )

    @classmethod
    def permanent(cls, code: str, message: str, **detail) -> "FailureInfo":
        return cls(
            code=code,
            message=message,
            failure_class=FailureClass.PERMANENT,
            retryable=False,
            detail=detail,
        )


class RecoveryStatus(ContractModel):
    """Where an interrupted operation stands, and what evidence supports that.

    ``REQUIRES_MANUAL_REVIEW`` is a real state, not an error: it is what the
    kernel reports when it cannot prove whether an irreversible side effect
    happened. The one thing it never does is guess and repeat.
    """

    state: RecoveryState = RecoveryState.NOT_REQUIRED
    reason: str = Field(default="", max_length=2000)
    updated_at: UtcDatetime
    evidence: dict = Field(default_factory=dict)

    @property
    def blocks_retry(self) -> bool:
        return self.state in {
            RecoveryState.NEEDS_RECONCILIATION,
            RecoveryState.REQUIRES_MANUAL_REVIEW,
        }
