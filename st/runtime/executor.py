"""The execution protocol.

The order of writes is the whole point:

1. look up the operation by idempotency key;
2. if it already succeeded, return the recorded result and do not call the tool;
3. if an attempt is still in flight, do not call the tool either;
4. otherwise commit the operation row *and* the attempt row, **then** call the
   tool;
5. record the result, the receipt and the ledger event.

Step 4 is a single transaction on purpose. If the operation row and the attempt
row were written separately, a second caller could see a fresh operation with no
attempt and start a duplicate. A crash between 4 and 5 leaves an ``in_flight``
attempt, which is exactly the ambiguity :mod:`st.runtime.recovery` resolves
without guessing.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from pydantic import Field

from ..clock import Clock, SystemClock
from ..contracts.action import ActionReceipt, ActionRequest
from ..contracts.approval import ApprovalRequest
from ..contracts.base import ContractModel
from ..contracts.enums import ActionStatus, OperationStatus, RecoveryState, SideEffectClass
from ..contracts.failure import FailureInfo
from ..contracts.identity import ActorIdentity
from ..errors import StError
from ..ids import new_id
from ..security.redaction import redact
from ..security.registry import ToolSpec
from ..store.events import EventLedger
from ..store.operations import AttemptRecord, OperationRecord, OperationStore
from ..store.receipts import ReceiptStore
from ..store.sqlite_db import Database


class ToolFailure(StError):
    """A tool reported a failure it can describe."""

    code = "st.tool.failure"

    def __init__(
        self,
        message: str,
        *,
        failure_code: str = "tool.failed",
        retryable: bool = False,
        **detail: Any,
    ) -> None:
        super().__init__(message, **detail)
        self.failure_code = failure_code
        self.retryable = retryable

    def to_failure_info(self) -> FailureInfo:
        return FailureInfo(
            code=self.failure_code,
            message=self.message,
            failure_class="transient" if self.retryable else "permanent",
            retryable=self.retryable,
            detail={k: str(v) for k, v in self.detail.items()},
        )


class ToolTimeout(ToolFailure):
    code = "st.tool.timeout"

    def __init__(self, message: str = "tool timed out", **detail: Any) -> None:
        super().__init__(message, failure_code="tool.timeout", retryable=True, **detail)

    def to_failure_info(self) -> FailureInfo:
        return super().to_failure_info().model_copy(update={"failure_class": "timeout"})


class ToolHandler(Protocol):
    def __call__(self, arguments: dict[str, Any]) -> dict[str, Any]:  # pragma: no cover
        ...


SideEffectVerifier = Callable[[dict[str, Any]], bool | None]


@dataclass
class RegisteredTool:
    """A tool the kernel may run: its contract, its code and its verifier."""

    spec: ToolSpec
    handler: ToolHandler
    verifier: SideEffectVerifier | None = None


class ExecutionOutcome(ContractModel):
    status: ActionStatus
    operation_id: str
    attempt_id: str | None = None
    receipt: ActionReceipt | None = None
    result: dict | None = None
    failure: FailureInfo | None = None
    deduplicated: bool = False
    reconciliation_required: bool = False
    approval_request: ApprovalRequest | None = None
    message: str = Field(default="", max_length=2000)


class OperationExecutor:
    def __init__(
        self,
        *,
        db: Database,
        ledger: EventLedger,
        operations: OperationStore,
        receipts: ReceiptStore,
        actor: ActorIdentity,
        clock: Clock | None = None,
    ) -> None:
        self.db = db
        self.ledger = ledger
        self.operations = operations
        self.receipts = receipts
        self.actor = actor
        self.clock = clock or SystemClock()

    # --- main path -----------------------------------------------------------

    def execute(self, request: ActionRequest, tool: RegisteredTool) -> ExecutionOutcome:
        operation = self.operations.find_by_key(request.idempotency_key)

        if operation is None:
            return self._begin_new(request, tool)

        if operation.status is OperationStatus.SUCCEEDED:
            self.ledger.append(
                event_type="action.deduplicated",
                actor=self.actor,
                project_id=request.project_id,
                task_id=request.task_id,
                correlation_id=request.correlation_id,
                logical_operation_id=operation.operation_id,
                payload={
                    "action_id": request.action_id,
                    "operation_id": operation.operation_id,
                    "idempotency_key": request.idempotency_key,
                },
            )
            stored = self.receipts.find_by_key(request.idempotency_key)
            return ExecutionOutcome(
                status=ActionStatus.SKIPPED_DUPLICATE,
                operation_id=operation.operation_id,
                receipt=stored[-1] if stored else None,
                result=operation.result,
                deduplicated=True,
                message="this logical operation already succeeded; the tool was not called again",
            )

        if operation.status is OperationStatus.IN_FLIGHT:
            # An attempt is already running, in this process or another one. Only
            # the startup recovery scan may reinterpret that state; a second
            # caller must not quietly declare it a crash.
            return self._blocked(
                operation,
                "an attempt for this operation is already in flight; refusing to run it twice",
            )

        if operation.recovery_state in {
            RecoveryState.NEEDS_RECONCILIATION,
            RecoveryState.REQUIRES_MANUAL_REVIEW,
        }:
            return self._blocked(
                operation, f"operation is in recovery state {operation.recovery_state.value}"
            )

        if operation.status is OperationStatus.FAILED_PERMANENT:
            return ExecutionOutcome(
                status=ActionStatus.ERROR,
                operation_id=operation.operation_id,
                failure=operation.failure
                or FailureInfo.permanent(
                    "operation.failed_permanent", "operation failed permanently"
                ),
                message="operation failed permanently; it will not be retried",
            )

        return self._attempt(operation.operation_id, request, tool)

    # --- attempt bookkeeping -------------------------------------------------

    def _begin_new(self, request: ActionRequest, tool: RegisteredTool) -> ExecutionOutcome:
        """Create the operation and its first attempt atomically, then run it."""

        started = self.clock.now()
        try:
            with self.db.transaction():
                self.operations.create(
                    operation_id=request.logical_operation_id,
                    project_id=request.project_id,
                    task_id=request.task_id,
                    tool_name=request.tool.name,
                    idempotency_key=request.idempotency_key,
                    arguments=request.arguments,
                    arguments_digest=request.action_digest(),
                    side_effect=request.side_effect,
                    risk=request.risk,
                )
                attempt = self._start_attempt(request)
        except sqlite3.IntegrityError:
            # Another writer created this logical operation first. Re-read and
            # take the duplicate path rather than failing the call.
            return self.execute(request, tool)
        return self._run(attempt, request, tool, started)

    def _attempt(
        self, operation_id: str, request: ActionRequest, tool: RegisteredTool
    ) -> ExecutionOutcome:
        started = self.clock.now()
        with self.db.transaction():
            attempt = self._start_attempt(request, operation_id=operation_id)
        return self._run(attempt, request, tool, started)

    def _start_attempt(
        self, request: ActionRequest, *, operation_id: str | None = None
    ) -> AttemptRecord:
        target = operation_id or request.logical_operation_id
        attempt = self.operations.start_attempt(target)
        event = self.ledger.append(
            event_type="action.attempt_started",
            actor=self.actor,
            project_id=request.project_id,
            task_id=request.task_id,
            correlation_id=request.correlation_id,
            logical_operation_id=target,
            attempt_id=attempt.attempt_id,
            payload={
                "action_id": request.action_id,
                "operation_id": target,
                "tool": request.tool.name,
                "attempt_number": attempt.attempt_number,
                "idempotency_key": request.idempotency_key,
                "side_effect": request.side_effect.value,
            },
        )
        self.operations.set_attempt_event(attempt.attempt_id, event.sequence)
        return attempt

    # --- the side effect -----------------------------------------------------

    def _run(
        self,
        attempt: AttemptRecord,
        request: ActionRequest,
        tool: RegisteredTool,
        started,
    ) -> ExecutionOutcome:
        try:
            output = tool.handler(dict(request.arguments))
        except ToolTimeout as exc:
            return self._record_failure(attempt, request, exc.to_failure_info())
        except ToolFailure as exc:
            return self._record_failure(attempt, request, exc.to_failure_info())
        except StError as exc:
            return self._record_failure(
                attempt, request, FailureInfo.permanent(exc.code, exc.message)
            )
        except Exception as exc:  # noqa: BLE001 - recorded, never swallowed
            return self._record_failure(
                attempt,
                request,
                FailureInfo.permanent("tool.unhandled_exception", f"{type(exc).__name__}: {exc}"),
            )

        finished = self.clock.now()
        duration_ms = max(0, int((finished - started).total_seconds() * 1000))
        receipt_id = new_id("rcp")
        committed = request.side_effect is not SideEffectClass.NONE

        with self.db.transaction():
            event = self.ledger.append(
                event_type="action.completed",
                actor=self.actor,
                project_id=request.project_id,
                task_id=request.task_id,
                correlation_id=request.correlation_id,
                logical_operation_id=attempt.operation_id,
                attempt_id=attempt.attempt_id,
                payload={
                    "action_id": request.action_id,
                    "operation_id": attempt.operation_id,
                    "receipt_id": receipt_id,
                    "tool": request.tool.name,
                    "status": ActionStatus.OK.value,
                    "duration_ms": duration_ms,
                    "side_effect": request.side_effect.value,
                    "side_effect_committed": committed,
                    "output_keys": sorted(output) if isinstance(output, dict) else [],
                },
                occurred_at=finished,
            )
            self.operations.finish_attempt_success(attempt.operation_id, attempt.attempt_id, output)
            receipt = ActionReceipt(
                receipt_id=receipt_id,
                action_id=request.action_id,
                project_id=request.project_id,
                task_id=request.task_id,
                attempt_id=attempt.attempt_id,
                status=ActionStatus.OK,
                # The audit record carries a redacted copy: a tool that returns a
                # credential must not leave it in a receipt. The caller still gets
                # the live value in ``outcome.result``.
                output=redact(output if isinstance(output, dict) else {"value": output}),
                started_at=started,
                finished_at=finished,
                duration_ms=duration_ms,
                idempotency_key=request.idempotency_key,
                side_effect_committed=committed,
                event_hash=event.hash,
            )
            self.receipts.save(receipt)

        return ExecutionOutcome(
            status=ActionStatus.OK,
            operation_id=attempt.operation_id,
            attempt_id=attempt.attempt_id,
            receipt=receipt,
            result=output,
            message="operation completed",
        )

    def _record_failure(
        self, attempt: AttemptRecord, request: ActionRequest, failure: FailureInfo
    ) -> ExecutionOutcome:
        finished = self.clock.now()
        with self.db.transaction():
            self.ledger.append(
                event_type="action.failed",
                actor=self.actor,
                project_id=request.project_id,
                task_id=request.task_id,
                correlation_id=request.correlation_id,
                logical_operation_id=attempt.operation_id,
                attempt_id=attempt.attempt_id,
                payload={
                    "action_id": request.action_id,
                    "operation_id": attempt.operation_id,
                    "tool": request.tool.name,
                    "error_code": failure.code,
                    "failure_class": failure.failure_class.value,
                    "retryable": failure.retryable,
                },
                occurred_at=finished,
            )
            self.operations.finish_attempt_failure(
                attempt.operation_id, attempt.attempt_id, failure
            )
        return ExecutionOutcome(
            status=ActionStatus.ERROR,
            operation_id=attempt.operation_id,
            attempt_id=attempt.attempt_id,
            failure=failure,
            message=f"operation failed: {failure.code}",
        )

    # --- retry used by recovery ---------------------------------------------

    def retry(
        self, operation: OperationRecord, tool: RegisteredTool, request: ActionRequest
    ) -> ExecutionOutcome:
        if not operation.may_retry:
            return self._blocked(
                operation, f"operation is not retryable in state {operation.status.value}"
            )
        return self._attempt(operation.operation_id, request, tool)

    @staticmethod
    def _blocked(operation: OperationRecord, message: str) -> ExecutionOutcome:
        return ExecutionOutcome(
            status=ActionStatus.ERROR,
            operation_id=operation.operation_id,
            failure=FailureInfo.permanent("operation.blocked", message),
            reconciliation_required=True,
            message=message,
        )
