"""Crash recovery and reconciliation.

The situation this exists for: a tool performed a side effect, the process died
before the result was recorded, and the kernel restarts. It cannot know whether
the effect landed. Three outcomes are possible and all three are explicit:

* the tool is safe to repeat (``NONE`` or ``IDEMPOTENT``) - retry, same key;
* the tool can be asked (``supports_side_effect_verification``) - ask, and act
  on the answer;
* neither - stop and require a human. This is the only branch that never
  resolves on its own, and that is deliberate.
"""

from __future__ import annotations

from typing import Any, Mapping

from pydantic import Field

from ..clock import Clock, SystemClock
from ..contracts.action import ActionRequest
from ..contracts.base import ContractModel
from ..contracts.enums import OperationStatus, RecoveryState, SideEffectClass
from ..contracts.identity import ActorIdentity
from ..errors import StError
from ..ids import new_id
from ..store.events import EventLedger
from ..store.operations import OperationRecord, OperationStore
from ..store.sqlite_db import Database
from .executor import ExecutionOutcome, OperationExecutor, RegisteredTool


class RecoveryReport(ContractModel):
    scanned: int = 0
    marked_for_reconciliation: tuple[str, ...] = ()
    retried: tuple[str, ...] = ()
    reconciled_succeeded: tuple[str, ...] = ()
    reconciled_not_executed: tuple[str, ...] = ()
    manual_review: tuple[str, ...] = ()
    unchanged: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def needs_human(self) -> tuple[str, ...]:
        return self.manual_review


class RecoveryService:
    def __init__(
        self,
        *,
        db: Database,
        ledger: EventLedger,
        operations: OperationStore,
        executor: OperationExecutor,
        actor: ActorIdentity,
        clock: Clock | None = None,
    ) -> None:
        self.db = db
        self.ledger = ledger
        self.operations = operations
        self.executor = executor
        self.actor = actor
        self.clock = clock or SystemClock()

    # --- scan ----------------------------------------------------------------

    def scan(self) -> tuple[OperationRecord, ...]:
        """Mark every still-``in_flight`` operation as needing reconciliation."""

        marked: list[OperationRecord] = []
        for operation in self.operations.list_pending_reconciliation():
            updated = self.operations.set_recovery(
                operation.operation_id,
                RecoveryState.NEEDS_RECONCILIATION,
                "the process stopped while this attempt was in flight",
            )
            self.ledger.append(
                event_type="recovery.reconciliation_required",
                actor=self.actor,
                project_id=operation.project_id,
                task_id=operation.task_id,
                correlation_id=self._correlation_for(operation),
                logical_operation_id=operation.operation_id,
                payload={
                    "operation_id": operation.operation_id,
                    "tool": operation.tool_name,
                    "attempt_count": operation.attempt_count,
                    "side_effect": operation.side_effect.value,
                },
            )
            marked.append(updated)
        return tuple(marked)

    # --- reconcile -----------------------------------------------------------

    def reconcile(
        self, operation: OperationRecord, *, tools: Mapping[str, RegisteredTool]
    ) -> tuple[OperationRecord, str]:
        """Resolve one interrupted operation. Returns ``(record, outcome_label)``."""

        tool = tools.get(operation.tool_name)
        if tool is None:
            updated = self.operations.set_recovery(
                operation.operation_id,
                RecoveryState.REQUIRES_MANUAL_REVIEW,
                f"tool {operation.tool_name!r} is no longer registered; cannot verify the side effect",
            )
            self._manual_review_event(updated, "tool_not_registered")
            return updated, "manual_review"

        repeatable = tool.spec.side_effect in {SideEffectClass.NONE, SideEffectClass.IDEMPOTENT}
        verifier = tool.verifier if tool.spec.supports_side_effect_verification else None

        if repeatable:
            return self._retry(operation, tool, reason="tool declares a repeatable side effect")

        if verifier is not None:
            try:
                evidence = verifier(dict(operation.arguments))
            except StError as exc:
                updated = self.operations.set_recovery(
                    operation.operation_id,
                    RecoveryState.REQUIRES_MANUAL_REVIEW,
                    f"side-effect verifier failed: {exc.message}",
                )
                self._manual_review_event(updated, "verifier_failed")
                return updated, "manual_review"

            if evidence is True:
                updated = self.operations.set_recovery(
                    operation.operation_id,
                    RecoveryState.RECONCILED_SUCCEEDED,
                    "external verification confirms the side effect happened",
                    status=OperationStatus.SUCCEEDED,
                    result={"reconciled": True, "evidence": "tool_verifier"},
                )
                self.ledger.append(
                    event_type="recovery.reconciled",
                    actor=self.actor,
                    project_id=operation.project_id,
                    task_id=operation.task_id,
                    correlation_id=self._correlation_for(operation),
                    logical_operation_id=operation.operation_id,
                    payload={
                        "operation_id": operation.operation_id,
                        "outcome": "confirmed_executed",
                        "evidence": "tool_verifier",
                    },
                )
                return updated, "reconciled_succeeded"

            if evidence is False:
                return self._retry(
                    operation, tool, reason="external verification confirms the effect did not happen"
                )

            updated = self.operations.set_recovery(
                operation.operation_id,
                RecoveryState.REQUIRES_MANUAL_REVIEW,
                "external verification could not determine whether the side effect happened",
            )
            self._manual_review_event(updated, "verification_inconclusive")
            return updated, "manual_review"

        updated = self.operations.set_recovery(
            operation.operation_id,
            RecoveryState.REQUIRES_MANUAL_REVIEW,
            "irreversible side effect with no way to verify it; refusing to repeat it automatically",
        )
        self._manual_review_event(updated, "irreversible_without_verification")
        return updated, "manual_review"

    # --- whole-run recovery --------------------------------------------------

    def recover(self, *, tools: Mapping[str, RegisteredTool]) -> RecoveryReport:
        marked = self.scan()
        retried: list[str] = []
        succeeded: list[str] = []
        not_executed: list[str] = []
        manual: list[str] = []
        unchanged: list[str] = []
        notes: list[str] = []

        for operation in marked:
            updated, label = self.reconcile(operation, tools=tools)
            if label == "retried":
                retried.append(updated.operation_id)
            elif label == "reconciled_succeeded":
                succeeded.append(updated.operation_id)
            elif label == "reconciled_not_executed":
                not_executed.append(updated.operation_id)
            elif label == "manual_review":
                manual.append(updated.operation_id)
            else:
                unchanged.append(updated.operation_id)

        outstanding = [
            operation.operation_id
            for operation in self.operations.list_requiring_review()
            if operation.operation_id not in manual
        ]
        manual.extend(outstanding)

        self.ledger.append(
            event_type="recovery.scan_completed",
            actor=self.actor,
            project_id=marked[0].project_id if marked else self._fallback_project(),
            task_id=None,
            correlation_id=new_id("cor"),
            payload={
                "scanned": len(marked),
                "retried": len(retried),
                "reconciled_succeeded": len(succeeded),
                "manual_review": len(manual),
            },
        )
        if manual:
            notes.append(
                f"{len(manual)} operation(s) need a human decision; nothing was repeated automatically"
            )
        return RecoveryReport(
            scanned=len(marked),
            marked_for_reconciliation=tuple(op.operation_id for op in marked),
            retried=tuple(retried),
            reconciled_succeeded=tuple(succeeded),
            reconciled_not_executed=tuple(not_executed),
            manual_review=tuple(manual),
            unchanged=tuple(unchanged),
            notes=tuple(notes),
        )

    # --- internals -----------------------------------------------------------

    def _retry(self, operation: OperationRecord, tool: RegisteredTool, *, reason: str) -> tuple[OperationRecord, str]:
        retryable = self.operations.set_recovery(
            operation.operation_id,
            RecoveryState.RECONCILED_NOT_EXECUTED,
            reason,
            status=OperationStatus.FAILED_RETRYABLE,
        )
        self.ledger.append(
            event_type="recovery.retry_scheduled",
            actor=self.actor,
            project_id=operation.project_id,
            task_id=operation.task_id,
            correlation_id=self._correlation_for(operation),
            logical_operation_id=operation.operation_id,
            payload={
                "operation_id": operation.operation_id,
                "reason": reason,
                "idempotency_key": operation.idempotency_key,
            },
        )
        request = build_request_from_operation(
            retryable, tool, correlation_id=self._correlation_for(operation), clock=self.clock
        )
        outcome: ExecutionOutcome = self.executor.retry(retryable, tool, request)
        if outcome.status.value == "ok":
            final = self.operations.set_recovery(
                retryable.operation_id,
                RecoveryState.RECONCILED_SUCCEEDED,
                f"retried after reconciliation: {reason}",
            )
            return final, "retried"
        return self.operations.get(retryable.operation_id), "retried_failed"

    def _manual_review_event(self, operation: OperationRecord, reason_code: str) -> None:
        self.ledger.append(
            event_type="recovery.manual_review_required",
            actor=self.actor,
            project_id=operation.project_id,
            task_id=operation.task_id,
            correlation_id=self._correlation_for(operation),
            logical_operation_id=operation.operation_id,
            payload={
                "operation_id": operation.operation_id,
                "tool": operation.tool_name,
                "reason_code": reason_code,
                "reason": operation.recovery_reason,
            },
        )

    def _correlation_for(self, operation: OperationRecord) -> str:
        row = self.db.query_one(
            "SELECT correlation_id FROM events WHERE logical_operation_id = ? ORDER BY seq ASC LIMIT 1",
            (operation.operation_id,),
        )
        if row is not None:
            return str(row["correlation_id"])
        row = self.db.query_one(
            "SELECT correlation_id FROM events WHERE task_id = ? ORDER BY seq ASC LIMIT 1",
            (operation.task_id,),
        )
        return str(row["correlation_id"]) if row is not None else new_id("cor")

    def _fallback_project(self) -> str:
        row = self.db.query_one("SELECT project_id FROM projects ORDER BY created_at ASC LIMIT 1")
        if row is None:
            raise StError("no project exists to attach the recovery event to")
        return str(row["project_id"])


def build_request_from_operation(
    operation: OperationRecord,
    tool: RegisteredTool,
    *,
    correlation_id: str,
    clock: Clock,
) -> ActionRequest:
    """Reconstruct the action a recorded operation was trying to perform."""

    from .idempotency import derive_idempotency_key

    key = derive_idempotency_key(
        project_id=operation.project_id,
        logical_operation_id=operation.operation_id,
        tool_name=operation.tool_name,
        arguments=operation.arguments,
    )
    if key != operation.idempotency_key:  # pragma: no cover - would mean a corrupted row
        raise StError(
            "stored idempotency key does not match the recorded arguments",
            operation_id=operation.operation_id,
        )
    return ActionRequest(
        action_id=new_id("act"),
        project_id=operation.project_id,
        task_id=operation.task_id,
        tool=tool.spec.identity(),
        arguments=operation.arguments,
        risk=operation.risk,
        side_effect=operation.side_effect,
        logical_operation_id=operation.operation_id,
        idempotency_key=key,
        correlation_id=correlation_id,
        requested_at=clock.now(),
        requested_by=ActorIdentity.kernel("recovery"),
    )
