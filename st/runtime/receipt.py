"""Execution receipts.

A receipt is the artifact a human reads. It is deliberately built from the
ledger and the operation rows rather than from anything the tool said, so a
receipt cannot claim more than the kernel recorded. It carries the chain head it
was built against, which makes it checkable later.
"""

from __future__ import annotations

from ..contracts.base import ContractModel, UtcDatetime
from ..contracts.canonical import hash_document
from ..contracts.task import Task
from ..ids import new_id
from ..store.events import ChainVerification
from ..store.operations import AttemptRecord, OperationRecord


class AttemptSummary(ContractModel):
    attempt_id: str
    attempt_number: int
    status: str
    started_at: UtcDatetime
    finished_at: UtcDatetime | None = None
    error_code: str | None = None


class OperationSummary(ContractModel):
    operation_id: str
    tool_name: str
    idempotency_key: str
    side_effect: str
    status: str
    recovery_state: str
    recovery_reason: str = ""
    attempt_count: int
    attempts: tuple[AttemptSummary, ...] = ()


class ReceiptIntegrity(ContractModel):
    chain_ok: bool
    checked: int
    head_seq: int
    head_hash: str
    first_divergence_seq: int | None = None
    failures: tuple[str, ...] = ()


class ExecutionReceipt(ContractModel):
    receipt_id: str
    project_id: str
    task_id: str
    task_goal: str
    task_status: str
    generated_at: UtcDatetime
    head_seq: int
    head_hash: str
    event_count: int
    operations: tuple[OperationSummary, ...]
    action_receipt_ids: tuple[str, ...] = ()
    integrity: ReceiptIntegrity
    digest: str

    def recompute_digest(self) -> str:
        body = self.model_dump(mode="json", exclude={"digest"})
        return hash_document(body)

    def verify(self) -> bool:
        return self.recompute_digest() == self.digest


def build_execution_receipt(
    *,
    task: Task,
    operations: tuple[OperationRecord, ...],
    attempts: dict[str, tuple[AttemptRecord, ...]],
    action_receipt_ids: tuple[str, ...],
    verification: ChainVerification,
    event_count: int,
    generated_at,
) -> ExecutionReceipt:
    summaries = tuple(
        OperationSummary(
            operation_id=operation.operation_id,
            tool_name=operation.tool_name,
            idempotency_key=operation.idempotency_key,
            side_effect=operation.side_effect.value,
            status=operation.status.value,
            recovery_state=operation.recovery_state.value,
            recovery_reason=operation.recovery_reason,
            attempt_count=operation.attempt_count,
            attempts=tuple(
                AttemptSummary(
                    attempt_id=attempt.attempt_id,
                    attempt_number=attempt.attempt_number,
                    status=attempt.status.value,
                    started_at=attempt.started_at,
                    finished_at=attempt.finished_at,
                    error_code=attempt.error_code,
                )
                for attempt in attempts.get(operation.operation_id, ())
            ),
        )
        for operation in operations
    )
    integrity = ReceiptIntegrity(
        chain_ok=verification.ok,
        checked=verification.checked,
        head_seq=verification.head_seq,
        head_hash=verification.head_hash,
        first_divergence_seq=verification.first_divergence_seq,
        failures=tuple(f"{failure.seq}:{failure.reason}" for failure in verification.failures),
    )
    draft = ExecutionReceipt(
        receipt_id=new_id("rcp"),
        project_id=task.project_id,
        task_id=task.task_id,
        task_goal=task.goal,
        task_status=task.status.value,
        generated_at=generated_at,
        head_seq=verification.head_seq,
        head_hash=verification.head_hash,
        event_count=event_count,
        operations=summaries,
        action_receipt_ids=action_receipt_ids,
        integrity=integrity,
        digest="sha256:" + "0" * 64,
    )
    return draft.model_copy(update={"digest": draft.recompute_digest()})
