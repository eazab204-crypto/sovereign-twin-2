"""The single execution path.

Every side effect in Sovereign Twin goes through `ToolExecutor.execute`. It
applies policy, binds an approval, writes the operation record, runs the
handler, records the result and, where the tool declares one, runs an
independent verification. Nothing else in the code base is allowed to call a
handler directly.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

from ..artifacts import ArtifactStore
from ..context import ExecutionContext
from ..errors import ApprovalRequired, OperationUncertain, PolicyDenied, SovereignError
from ..ledger import EventLedger
from ..policy.approvals import ApprovalService
from ..policy.engine import Decision, PolicyEngine
from ..policy.registry import ToolRegistry, ToolSpec
from ..tasks import Task, TaskService
from .operations import COMMITTED, UNCERTAIN, Operation, OperationService, default_key

UNTRUSTED_OUTPUT = "untrusted_output"


@dataclass
class ExecutionResult:
    operation: Operation
    result: dict
    decision: Decision
    cached: bool = False
    verification: dict | None = None
    duration_ms: float = 0.0
    approval_id: str | None = None

    def to_dict(self) -> dict:
        return {
            "operation_id": self.operation.operation_id,
            "tool": self.operation.tool_name,
            "state": self.operation.state,
            "result": self.result,
            "cached": self.cached,
            "verification": self.verification,
            "duration_ms": round(self.duration_ms, 1),
            "decision": self.decision.to_dict(),
            "approval_id": self.approval_id,
        }


class ToolExecutor:
    def __init__(
        self,
        *,
        registry: ToolRegistry,
        policy: PolicyEngine,
        operations: OperationService,
        approvals: ApprovalService,
        ledger: EventLedger,
        tasks: TaskService,
        artifacts: ArtifactStore,
    ):
        self.registry = registry
        self.policy = policy
        self.operations = operations
        self.approvals = approvals
        self.ledger = ledger
        self.tasks = tasks
        self.artifacts = artifacts
        #: Operations that can still be stopped, by operation id. A tool that
        #: knows how to stop reads the event from its context.
        self._active: dict[str, threading.Event] = {}

    def cancel(self, operation_id: str) -> bool:
        """Ask a running tool to stop. False when nothing with that id is running."""
        event = self._active.get(operation_id)
        if event is None:
            return False
        event.set()
        self.ledger.append("tool.cancelled", payload={"operation_id": operation_id})
        return True

    def execute(
        self,
        task: Task,
        tool_name: str,
        arguments: dict,
        *,
        idempotency_key: str | None = None,
        approval_id: str | None = None,
        step: int | None = None,
    ) -> ExecutionResult:
        spec: ToolSpec = self.registry.require(tool_name)
        decision = self.policy.evaluate(task=task, tool_name=tool_name, arguments=arguments)
        key = idempotency_key or default_key(task.task_id, tool_name, arguments, step)

        # A replay of an already committed operation needs no new approval: it
        # cannot produce a second side effect, and asking again would train the
        # owner to approve things that do not need approving.
        existing = self.operations.find(key)
        if existing is not None and existing.state == UNCERTAIN:
            raise OperationUncertain(
                f"operation {existing.operation_id} has an unknown outcome; reconcile it before retrying"
            )
        if existing is not None and existing.state == COMMITTED:
            self.ledger.append(
                "operation.replayed",
                task_id=task.task_id,
                payload={"operation_id": existing.operation_id, "tool": tool_name, "idempotency_key": key},
            )
            return ExecutionResult(operation=existing, result=existing.result or {}, decision=decision, cached=True)

        if decision.requires_approval:
            if approval_id is None:
                approval = self.approvals.request(
                    task_id=task.task_id,
                    tool_name=tool_name,
                    arguments=arguments,
                    spec=spec,
                    risk=decision.risk,
                    summary=f"{tool_name} ({decision.risk.value}) on task {task.task_id}",
                )
                if task.status == "queued":
                    task = self.tasks.transition(task.task_id, "running", "action needs an approval")
                if task.status == "running":
                    self.tasks.transition(task.task_id, "waiting_approval",
                                          f"approval {approval.approval_id} requested")
                raise ApprovalRequired(approval.approval_id, decision.digest, approval.summary)
            self.approvals.validate(approval_id, tool_name=tool_name, arguments=arguments, task_id=task.task_id)

        operation = self.operations.plan(
            task_id=task.task_id, tool_name=tool_name, arguments=arguments,
            action_digest=decision.digest, idempotency_key=key,
        )
        if operation.state == COMMITTED:
            self.ledger.append(
                "operation.replayed",
                task_id=task.task_id,
                payload={"operation_id": operation.operation_id, "tool": tool_name, "idempotency_key": key},
            )
            return ExecutionResult(operation=operation, result=operation.result or {}, decision=decision, cached=True)
        if operation.state == UNCERTAIN:
            raise OperationUncertain(
                f"operation {operation.operation_id} has an unknown outcome; reconcile it before retrying"
            )
        if operation.state == "failed" and operation.attempt_count >= 3:
            raise SovereignError(f"operation {operation.operation_id} failed {operation.attempt_count} times; not retrying")

        if spec.handler is None:
            raise SovereignError(f"tool {tool_name} has no handler; registration is incomplete")

        attempt_id = self.operations.begin_attempt(operation.operation_id)
        cancel_event = threading.Event()
        self._active[operation.operation_id] = cancel_event
        context = ExecutionContext(
            task=task, artifact_store=self.artifacts, approval_id=approval_id,
            operation_id=operation.operation_id, attempt_id=attempt_id,
            extras={"cancel_event": cancel_event},
        )
        self.ledger.append(
            "tool.called",
            task_id=task.task_id,
            payload={"tool": tool_name, "arguments": arguments, "operation_id": operation.operation_id,
                     "attempt_id": attempt_id, "risk": decision.risk.value, "digest": decision.digest,
                     "approval_id": approval_id},
        )

        started = time.monotonic()
        try:
            result = spec.handler(context, arguments) or {}
            if not isinstance(result, dict):
                raise SovereignError(f"tool {tool_name} returned {type(result).__name__}, expected dict")
        except BaseException as exc:  # noqa: BLE001 - recorded then re-raised
            self._active.pop(operation.operation_id, None)
            self.operations.fail(operation.operation_id, attempt_id=attempt_id,
                                 error=f"{type(exc).__name__}: {exc}")
            self.ledger.append(
                "tool.error",
                task_id=task.task_id,
                payload={"tool": tool_name, "operation_id": operation.operation_id,
                         "attempt_id": attempt_id, "error": f"{type(exc).__name__}: {exc}"},
            )
            raise
        duration_ms = (time.monotonic() - started) * 1000
        self._active.pop(operation.operation_id, None)

        operation = self.operations.commit(operation.operation_id, attempt_id=attempt_id, result=result)
        if approval_id:
            self.approvals.consume(approval_id)
        if UNTRUSTED_OUTPUT in spec.tags:
            self.tasks.taint(task.task_id, f"tool:{tool_name}",
                             note="output of this tool is untrusted input and cannot authorise further actions")

        verification: dict | None = None
        if spec.verifier is not None:
            try:
                verification = spec.verifier(context, arguments, result) or {}
            except Exception as exc:  # noqa: BLE001 - a failed verification is a result, not a crash
                verification = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            self.ledger.append(
                "tool.verified" if verification.get("ok") else "tool.verification_failed",
                task_id=task.task_id,
                payload={"tool": tool_name, "operation_id": operation.operation_id,
                         "verification": verification},
            )

        self.ledger.append(
            "tool.result",
            task_id=task.task_id,
            payload={"tool": tool_name, "operation_id": operation.operation_id,
                     "result_keys": sorted(result.keys()), "duration_ms": round(duration_ms, 1),
                     "verification_ok": None if verification is None else bool(verification.get("ok"))},
        )
        return ExecutionResult(
            operation=operation, result=result, decision=decision, verification=verification,
            duration_ms=duration_ms, approval_id=approval_id,
        )

    def dry_run(self, task: Task, tool_name: str, arguments: dict) -> dict:
        """Evaluate policy without executing. Used by the CLI and by tests."""
        decision = self.policy.evaluate(task=task, tool_name=tool_name, arguments=arguments)
        return decision.to_dict()
