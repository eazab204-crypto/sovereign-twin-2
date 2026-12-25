"""Operation records: the crash-recovery bookkeeping.

One row per *logical operation*, keyed by the idempotency key, plus one row per
attempt. The rule that makes recovery safe is the order of writes: the attempt
row is committed **before** the side effect runs, so after a crash the kernel
knows an attempt started and cannot tell whether it completed. That "cannot
tell" is recorded as a state rather than resolved by guessing.
"""

from __future__ import annotations

from ..clock import Clock, SystemClock
from ..contracts.base import ContractModel, UtcDatetime
from ..contracts.context import IdempotencyKey
from ..contracts.enums import OperationStatus, RecoveryState, RiskClass, SideEffectClass
from ..contracts.failure import FailureInfo
from ..ids import new_id
from ._rows import dump_json, format_dt, load_json, parse_dt
from .sqlite_db import Database


class OperationRecord(ContractModel):
    operation_id: str
    project_id: str
    task_id: str
    tool_name: str
    idempotency_key: IdempotencyKey
    arguments_digest: str
    arguments: dict
    side_effect: SideEffectClass
    risk: RiskClass
    status: OperationStatus
    recovery_state: RecoveryState = RecoveryState.NOT_REQUIRED
    recovery_reason: str = ""
    attempt_count: int = 0
    result: dict | None = None
    failure: FailureInfo | None = None
    created_at: UtcDatetime
    updated_at: UtcDatetime

    @property
    def is_terminal(self) -> bool:
        return self.status in {
            OperationStatus.SUCCEEDED,
            OperationStatus.FAILED_PERMANENT,
            OperationStatus.CANCELLED,
        }

    @property
    def may_retry(self) -> bool:
        return self.status in {
            OperationStatus.PENDING,
            OperationStatus.FAILED_RETRYABLE,
        } and self.recovery_state not in {
            RecoveryState.NEEDS_RECONCILIATION,
            RecoveryState.REQUIRES_MANUAL_REVIEW,
        }


class AttemptRecord(ContractModel):
    attempt_id: str
    operation_id: str
    attempt_number: int
    status: OperationStatus
    started_at: UtcDatetime
    finished_at: UtcDatetime | None = None
    error_code: str | None = None
    event_seq: int | None = None


class OperationStore:
    def __init__(self, db: Database, *, clock: Clock | None = None) -> None:
        self.db = db
        self.clock = clock or SystemClock()

    # --- creation and lookup -------------------------------------------------

    def find_by_key(self, idempotency_key: str) -> OperationRecord | None:
        row = self.db.query_one(
            "SELECT * FROM operations WHERE idempotency_key = ?", (idempotency_key,)
        )
        return _row_to_operation(row) if row else None

    def get(self, operation_id: str) -> OperationRecord:
        row = self.db.query_one(
            "SELECT * FROM operations WHERE operation_id = ?", (operation_id,)
        )
        if row is None:
            raise KeyError(operation_id)
        return _row_to_operation(row)

    def create(
        self,
        *,
        operation_id: str,
        project_id: str,
        task_id: str,
        tool_name: str,
        idempotency_key: str,
        arguments: dict,
        arguments_digest: str,
        side_effect: SideEffectClass,
        risk: RiskClass,
    ) -> OperationRecord:
        now = self.clock.now()
        record = OperationRecord(
            operation_id=operation_id,
            project_id=project_id,
            task_id=task_id,
            tool_name=tool_name,
            idempotency_key=idempotency_key,
            arguments_digest=arguments_digest,
            arguments=arguments,
            side_effect=side_effect,
            risk=risk,
            status=OperationStatus.PENDING,
            created_at=now,
            updated_at=now,
        )
        self.db.execute(
            """
            INSERT INTO operations (
                operation_id, project_id, task_id, tool_name, idempotency_key,
                arguments_digest, arguments, side_effect, risk, status, recovery_state,
                recovery_reason, attempt_count, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                record.operation_id,
                record.project_id,
                record.task_id,
                record.tool_name,
                record.idempotency_key,
                record.arguments_digest,
                dump_json(record.arguments),
                record.side_effect.value,
                record.risk.value,
                record.status.value,
                record.recovery_state.value,
                record.recovery_reason,
                0,
                format_dt(record.created_at),
                format_dt(record.updated_at),
            ),
        )
        return record

    # --- attempts ------------------------------------------------------------

    def start_attempt(self, operation_id: str) -> AttemptRecord:
        """Commit an attempt row and flip the operation to ``in_flight``.

        The caller runs this in its own transaction *before* invoking the tool.
        Everything after this point may be lost in a crash, and the recovery
        scanner will see ``in_flight`` and refuse to re-run blindly.
        """

        operation = self.get(operation_id)
        now = self.clock.now()
        attempt_number = operation.attempt_count + 1
        attempt = AttemptRecord(
            attempt_id=new_id("att"),
            operation_id=operation_id,
            attempt_number=attempt_number,
            status=OperationStatus.IN_FLIGHT,
            started_at=now,
        )
        self.db.execute(
            """
            INSERT INTO operation_attempts (attempt_id, operation_id, attempt_number, status, started_at)
            VALUES (?,?,?,?,?)
            """,
            (
                attempt.attempt_id,
                operation_id,
                attempt_number,
                attempt.status.value,
                format_dt(now),
            ),
        )
        self.db.execute(
            """
            UPDATE operations
               SET status = ?, attempt_count = ?, updated_at = ?
             WHERE operation_id = ?
            """,
            (OperationStatus.IN_FLIGHT.value, attempt_number, format_dt(now), operation_id),
        )
        return attempt

    def set_attempt_event(self, attempt_id: str, sequence: int) -> None:
        self.db.execute(
            "UPDATE operation_attempts SET event_seq = ? WHERE attempt_id = ?",
            (sequence, attempt_id),
        )

    def finish_attempt_success(
        self, operation_id: str, attempt_id: str, result: dict | None
    ) -> None:
        now = self.clock.now()
        with self.db.transaction():
            self.db.execute(
                "UPDATE operation_attempts SET status = ?, finished_at = ? WHERE attempt_id = ?",
                (OperationStatus.SUCCEEDED.value, format_dt(now), attempt_id),
            )
            self.db.execute(
                """
                UPDATE operations
                   SET status = ?, result = ?, failure = NULL, recovery_state = ?, updated_at = ?
                 WHERE operation_id = ?
                """,
                (
                    OperationStatus.SUCCEEDED.value,
                    dump_json(result) if result is not None else None,
                    RecoveryState.NOT_REQUIRED.value,
                    format_dt(now),
                    operation_id,
                ),
            )

    def finish_attempt_failure(
        self,
        operation_id: str,
        attempt_id: str,
        failure: FailureInfo,
        *,
        status: OperationStatus | None = None,
    ) -> None:
        now = self.clock.now()
        resolved = status or (
            OperationStatus.FAILED_RETRYABLE
            if failure.retryable
            else OperationStatus.FAILED_PERMANENT
        )
        with self.db.transaction():
            self.db.execute(
                """
                UPDATE operation_attempts
                   SET status = ?, finished_at = ?, error_code = ?
                 WHERE attempt_id = ?
                """,
                (resolved.value, format_dt(now), failure.code, attempt_id),
            )
            self.db.execute(
                """
                UPDATE operations
                   SET status = ?, failure = ?, updated_at = ?
                 WHERE operation_id = ?
                """,
                (resolved.value, dump_json(failure.to_json_dict()), format_dt(now), operation_id),
            )

    def attempts(self, operation_id: str) -> tuple[AttemptRecord, ...]:
        rows = self.db.query_all(
            "SELECT * FROM operation_attempts WHERE operation_id = ? ORDER BY attempt_number ASC",
            (operation_id,),
        )
        return tuple(_row_to_attempt(row) for row in rows)

    # --- recovery ------------------------------------------------------------

    def set_recovery(
        self,
        operation_id: str,
        state: RecoveryState,
        reason: str,
        *,
        status: OperationStatus | None = None,
        result: dict | None = None,
    ) -> OperationRecord:
        now = self.clock.now()
        with self.db.transaction():
            if status is not None and result is not None:
                self.db.execute(
                    """
                    UPDATE operations
                       SET recovery_state = ?, recovery_reason = ?, status = ?, result = ?, updated_at = ?
                     WHERE operation_id = ?
                    """,
                    (
                        state.value,
                        reason,
                        status.value,
                        dump_json(result),
                        format_dt(now),
                        operation_id,
                    ),
                )
            elif status is not None:
                self.db.execute(
                    """
                    UPDATE operations
                       SET recovery_state = ?, recovery_reason = ?, status = ?, updated_at = ?
                     WHERE operation_id = ?
                    """,
                    (state.value, reason, status.value, format_dt(now), operation_id),
                )
            else:
                self.db.execute(
                    """
                    UPDATE operations
                       SET recovery_state = ?, recovery_reason = ?, updated_at = ?
                     WHERE operation_id = ?
                    """,
                    (state.value, reason, format_dt(now), operation_id),
                )
        return self.get(operation_id)

    def list_pending_reconciliation(self) -> tuple[OperationRecord, ...]:
        """Operations that were in flight and have not been reviewed yet."""

        rows = self.db.query_all(
            """
            SELECT * FROM operations
             WHERE status = ? AND recovery_state = ?
             ORDER BY created_at ASC
            """,
            (OperationStatus.IN_FLIGHT.value, RecoveryState.NOT_REQUIRED.value),
        )
        return tuple(_row_to_operation(row) for row in rows)

    def list_in_flight(self) -> tuple[OperationRecord, ...]:
        rows = self.db.query_all(
            "SELECT * FROM operations WHERE status = ? ORDER BY created_at ASC",
            (OperationStatus.IN_FLIGHT.value,),
        )
        return tuple(_row_to_operation(row) for row in rows)

    def list_requiring_review(self) -> tuple[OperationRecord, ...]:
        rows = self.db.query_all(
            "SELECT * FROM operations WHERE recovery_state = ? ORDER BY created_at ASC",
            (RecoveryState.REQUIRES_MANUAL_REVIEW.value,),
        )
        return tuple(_row_to_operation(row) for row in rows)

    def list_for_task(self, task_id: str) -> tuple[OperationRecord, ...]:
        rows = self.db.query_all(
            "SELECT * FROM operations WHERE task_id = ? ORDER BY created_at ASC", (task_id,)
        )
        return tuple(_row_to_operation(row) for row in rows)


def _row_to_operation(row) -> OperationRecord:
    return OperationRecord(
        operation_id=row["operation_id"],
        project_id=row["project_id"],
        task_id=row["task_id"],
        tool_name=row["tool_name"],
        idempotency_key=row["idempotency_key"],
        arguments_digest=row["arguments_digest"],
        arguments=load_json(row["arguments"]) or {},
        side_effect=SideEffectClass(row["side_effect"]),
        risk=RiskClass(row["risk"]),
        status=OperationStatus(row["status"]),
        recovery_state=RecoveryState(row["recovery_state"]),
        recovery_reason=row["recovery_reason"] or "",
        attempt_count=int(row["attempt_count"]),
        result=load_json(row["result"]),
        failure=FailureInfo.from_json_dict(load_json(row["failure"])) if row["failure"] else None,
        created_at=parse_dt(row["created_at"]),
        updated_at=parse_dt(row["updated_at"]),
    )


def _row_to_attempt(row) -> AttemptRecord:
    return AttemptRecord(
        attempt_id=row["attempt_id"],
        operation_id=row["operation_id"],
        attempt_number=int(row["attempt_number"]),
        status=OperationStatus(row["status"]),
        started_at=parse_dt(row["started_at"]),
        finished_at=parse_dt(row["finished_at"]) if row["finished_at"] else None,
        error_code=row["error_code"],
        event_seq=int(row["event_seq"]) if row["event_seq"] is not None else None,
    )
