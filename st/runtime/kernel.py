"""The kernel: composition root and the only authority on execution.

Nothing runs unless the kernel resolves the tool in its registry, validates the
arguments against the tool's schema, evaluates policy against the task's actual
context, and then hands the call to the executor. There is no second path.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from ..clock import Clock, SystemClock
from ..contracts.action import ActionRequest
from ..contracts.approval import ApprovalDecision, ApprovalRequest
from ..contracts.context import CorrelationIds, ExecutionContext
from ..contracts.enums import (
    ActionStatus,
    ActorKind,
    ApprovalStatus,
    PermissionMode,
    ProvenanceKind,
    RecoveryState,
    TaskStatus,
)
from ..contracts.failure import FailureInfo
from ..contracts.identity import ActorIdentity, AgentIdentity
from ..contracts.provenance import Provenance
from ..contracts.task import Project, Task, TaskConstraints
from ..errors import ContractViolation, StError, ToolNotRegistered
from ..ids import new_id
from ..security.permissions import PolicyEngine, PolicyVerdict
from ..security.registry import ToolRegistry, ToolSpec
from ..store.approvals import ApprovalStore
from ..store.checkpoints import Checkpoint, CheckpointStore
from ..store.events import ChainVerification, EventLedger
from ..store.operations import OperationStore
from ..store.receipts import ReceiptStore
from ..store.sqlite_db import Database
from ..store.tasks import ProjectRepository, TaskRepository
from .executor import ExecutionOutcome, OperationExecutor, RegisteredTool
from .idempotency import derive_idempotency_key
from .receipt import ExecutionReceipt, build_execution_receipt
from .recovery import RecoveryReport, RecoveryService


class Kernel:
    """One process, one database, one authority."""

    def __init__(
        self,
        *,
        db: Database,
        ledger: EventLedger,
        projects: ProjectRepository,
        tasks: TaskRepository,
        operations: OperationStore,
        receipts: ReceiptStore,
        approvals: ApprovalStore,
        checkpoints: CheckpointStore,
        registry: ToolRegistry,
        executor: OperationExecutor,
        recovery: RecoveryService,
        clock: Clock,
        owner: ActorIdentity,
        mode: PermissionMode,
        system_project: Project,
    ) -> None:
        self.db = db
        self.ledger = ledger
        self.projects = projects
        self.tasks = tasks
        self.operations = operations
        self.receipts = receipts
        self.approvals = approvals
        self.checkpoints = checkpoints
        self.registry = registry
        self.executor = executor
        self.recovery = recovery
        self.clock = clock
        self.owner = owner
        self.mode = mode
        self.system_project = system_project
        self._tools: dict[str, RegisteredTool] = {}
        self._agents: dict[str, AgentIdentity] = {}

    # --- construction --------------------------------------------------------

    @classmethod
    def open(
        cls,
        db_path: str | Path,
        *,
        owner_name: str = "owner",
        local_tz: str = "UTC",
        mode: PermissionMode = PermissionMode.GUARDED,
        clock: Clock | None = None,
    ) -> "Kernel":
        clock = clock or SystemClock()
        db = Database(db_path, clock=clock)
        db.migrate()
        ledger = EventLedger(db, clock=clock, default_tz=local_tz)
        projects = ProjectRepository(db, ledger, clock=clock)
        tasks = TaskRepository(db, ledger, clock=clock)
        operations = OperationStore(db, clock=clock)
        receipts = ReceiptStore(db, clock=clock)
        approvals = ApprovalStore(db, clock=clock)
        checkpoints = CheckpointStore(db, ledger, clock=clock)
        owner = ActorIdentity.owner(owner_name)
        kernel_actor = ActorIdentity.kernel("kernel")
        system_project = projects.find_by_name("kernel")
        if system_project is None:
            system_project = projects.create(
                "kernel", actor=kernel_actor, correlation_id=new_id("cor")
            )
        registry = ToolRegistry()
        executor = OperationExecutor(
            db=db,
            ledger=ledger,
            operations=operations,
            receipts=receipts,
            actor=kernel_actor,
            clock=clock,
        )
        recovery = RecoveryService(
            db=db,
            ledger=ledger,
            operations=operations,
            executor=executor,
            actor=kernel_actor,
            clock=clock,
        )
        return cls(
            db=db,
            ledger=ledger,
            projects=projects,
            tasks=tasks,
            operations=operations,
            receipts=receipts,
            approvals=approvals,
            checkpoints=checkpoints,
            registry=registry,
            executor=executor,
            recovery=recovery,
            clock=clock,
            owner=owner,
            mode=mode,
            system_project=system_project,
        )

    def close(self) -> None:
        self.db.close()

    # --- tools ---------------------------------------------------------------

    def register_tool(self, tool: RegisteredTool) -> ToolSpec:
        spec = self.registry.register(tool.spec)
        self._tools[spec.name] = tool
        self.ledger.append(
            event_type="tool.registered",
            actor=ActorIdentity.kernel("registry"),
            project_id=self.system_project.project_id,
            correlation_id=new_id("cor"),
            payload={
                "tool": spec.name,
                "server_id": spec.server_id,
                "version": spec.version,
                "schema_digest": spec.schema_digest(),
                "risk": spec.risk.value,
                "side_effect": spec.side_effect.value,
                "permissions": sorted(p.value for p in spec.permissions),
                "egress": spec.egress,
                "verifiable": spec.supports_side_effect_verification,
            },
        )
        return spec

    @property
    def tools(self) -> Mapping[str, RegisteredTool]:
        return dict(self._tools)

    # --- lifecycle -----------------------------------------------------------

    def start(self) -> RecoveryReport:
        """Mark the kernel started, then resolve anything a previous run left open."""

        self.ledger.append(
            event_type="kernel.started",
            actor=ActorIdentity.kernel("kernel"),
            project_id=self.system_project.project_id,
            correlation_id=new_id("cor"),
            payload={"mode": self.mode.value, "tools": sorted(self._tools)},
        )
        return self.recovery.recover(tools=self._tools)

    def recover(self) -> RecoveryReport:
        return self.recovery.recover(tools=self._tools)

    # --- projects and tasks --------------------------------------------------

    def create_project(self, name: str) -> Project:
        return self.projects.create(
            name, actor=self.owner, correlation_id=new_id("cor")
        )

    def create_task(
        self,
        *,
        project_id: str,
        goal: str,
        agent_role: str = "worker",
        correlation_id: str | None = None,
        inputs: dict | None = None,
        constraints: TaskConstraints | None = None,
        parent_task_id: str | None = None,
    ) -> Task:
        return self.tasks.create(
            project_id=project_id,
            goal=goal,
            actor=self.owner,
            correlation_id=correlation_id or new_id("cor"),
            agent_role=agent_role,
            inputs=inputs,
            constraints=constraints,
            parent_task_id=parent_task_id,
        )

    def transition_task(self, task_id: str, status: TaskStatus, *, reason: str = "") -> Task:
        return self.tasks.transition(task_id, status, actor=self.owner, reason=reason)

    def taint_task(self, task_id: str, kind: ProvenanceKind, *, source_ref: str | None = None) -> Task:
        return self.tasks.mark_tainted(task_id, [kind], actor=self.owner, source_ref=source_ref)

    # --- execution -----------------------------------------------------------

    def agent_for(self, role: str) -> AgentIdentity:
        if role not in self._agents:
            self._agents[role] = AgentIdentity(agent_id=new_id("agt"), role=role)
        return self._agents[role]

    def context_for(self, task: Task, correlation: CorrelationIds) -> ExecutionContext:
        return ExecutionContext(
            project_id=task.project_id,
            task_id=task.task_id,
            agent=self.agent_for(task.agent_role),
            owner=self.owner,
            permission_mode=self.mode,
            correlation=correlation,
            deadline=task.constraints.deadline,
            sandboxed=True,
            taint=tuple(Provenance(kind=kind) for kind in task.taint_sources),
            tool_allowlist=task.constraints.allowed_tools,
        )

    def execute(
        self,
        task_id: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        approval_id: str | None = None,
        logical_operation_id: str | None = None,
        correlation_id: str | None = None,
    ) -> ExecutionOutcome:
        task = self.tasks.get(task_id)
        if task.status in {TaskStatus.DONE, TaskStatus.FAILED, TaskStatus.CANCELLED}:
            raise ContractViolation(
                "cannot execute work for a terminal task", task_id=task_id, status=task.status.value
            )
        spec = self.registry.get(tool_name)  # raises ToolNotRegistered
        tool = self._tools[tool_name]
        body = arguments or {}
        spec.validate_arguments(body)

        operation_id = logical_operation_id or new_id("op")
        key = derive_idempotency_key(
            project_id=task.project_id,
            logical_operation_id=operation_id,
            tool_name=tool_name,
            arguments=body,
        )
        correlation = CorrelationIds(
            correlation_id=correlation_id or task.correlation_id,
            logical_operation_id=operation_id,
            idempotency_key=key,
        )
        request = ActionRequest(
            action_id=new_id("act"),
            project_id=task.project_id,
            task_id=task.task_id,
            tool=spec.identity(),
            arguments=body,
            risk=spec.risk,
            side_effect=spec.side_effect,
            logical_operation_id=operation_id,
            idempotency_key=key,
            correlation_id=correlation.correlation_id,
            requested_at=self.clock.now(),
            requested_by=self.agent_for(task.agent_role).as_actor(),
            taint=tuple(Provenance(kind=kind) for kind in task.taint_sources),
            approval_id=approval_id,
        )

        context = self.context_for(task, correlation)
        approval_request = None
        approval_decision = None
        if approval_id is not None:
            approval_request = self.approvals.get(approval_id)
            approval_decision = self.approvals.decision_for(approval_id)

        decision = PolicyEngine(self.mode).evaluate(
            spec=spec,
            context=context,
            approval_request=approval_request,
            approval_decision=approval_decision,
            now=self.clock.now(),
        )

        if decision.verdict is PolicyVerdict.DENY:
            self.ledger.append(
                event_type="action.denied",
                actor=ActorIdentity.kernel("policy"),
                project_id=task.project_id,
                task_id=task.task_id,
                correlation_id=correlation.correlation_id,
                logical_operation_id=operation_id,
                payload={
                    "action_id": request.action_id,
                    "tool": tool_name,
                    "rule": decision.rule,
                    "reasons": list(decision.reasons),
                },
            )
            return ExecutionOutcome(
                status=ActionStatus.DENIED,
                operation_id=operation_id,
                failure=FailureInfo(
                    code="policy.denied",
                    message="; ".join(decision.reasons) or "denied by policy",
                    failure_class="denied",
                    retryable=False,
                    detail={"rule": decision.rule},
                ),
                message="denied by policy",
            )

        if decision.verdict is PolicyVerdict.REQUIRE_APPROVAL:
            pending = ApprovalRequest(
                approval_id=new_id("apr"),
                project_id=task.project_id,
                task_id=task.task_id,
                action_id=request.action_id,
                action_digest=request.action_digest(),
                risk=spec.risk,
                reason="; ".join(decision.reasons) or "owner approval required",
                requested_at=self.clock.now(),
            )
            self.approvals.request(pending)
            self.ledger.append(
                event_type="action.approval_required",
                actor=ActorIdentity.kernel("policy"),
                project_id=task.project_id,
                task_id=task.task_id,
                correlation_id=correlation.correlation_id,
                logical_operation_id=operation_id,
                payload={
                    "action_id": request.action_id,
                    "approval_id": pending.approval_id,
                    "tool": tool_name,
                    "risk": spec.risk.value,
                    "rule": decision.rule,
                    "reasons": list(decision.reasons),
                    "action_digest": pending.action_digest,
                },
            )
            if task.status is TaskStatus.QUEUED:
                task = self.tasks.transition(
                    task.task_id,
                    TaskStatus.RUNNING,
                    actor=self.owner,
                    reason="execution requested",
                )
            if task.status is TaskStatus.RUNNING and task.can_transition_to(
                TaskStatus.WAITING_APPROVAL
            ):
                self.tasks.transition(
                    task.task_id,
                    TaskStatus.WAITING_APPROVAL,
                    actor=self.owner,
                    reason="waiting for owner approval",
                )
            return ExecutionOutcome(
                status=ActionStatus.DENIED,
                operation_id=operation_id,
                failure=FailureInfo(
                    code="approval.required",
                    message="this action needs owner approval before it can run",
                    failure_class="denied",
                    retryable=False,
                    detail={"approval_id": pending.approval_id},
                ),
                approval_request=pending,
                message="approval required",
            )

        if task.status is TaskStatus.QUEUED:
            task = self.tasks.transition(
                task.task_id, TaskStatus.RUNNING, actor=self.owner, reason="execution started"
            )

        return self.executor.execute(request, tool)

    def decide_approval(
        self,
        approval_id: str,
        decision: ApprovalStatus,
        *,
        note: str | None = None,
        decided_by: ActorIdentity | None = None,
    ) -> ApprovalDecision:
        request = self.approvals.get(approval_id)
        record = ApprovalDecision(
            approval_id=approval_id,
            decision=decision,
            action_digest=request.action_digest,
            decided_by=decided_by or self.owner,
            decided_at=self.clock.now(),
            note=note,
        )
        self.approvals.decide(record)
        self.ledger.append(
            event_type="action.approval_decided",
            actor=record.decided_by,
            project_id=request.project_id,
            task_id=request.task_id,
            correlation_id=new_id("cor"),
            payload={
                "approval_id": approval_id,
                "action_id": request.action_id,
                "decision": decision.value,
                "note": note,
            },
        )
        if decision is ApprovalStatus.APPROVED:
            task = self.tasks.get(request.task_id)
            if task.status is TaskStatus.WAITING_APPROVAL and task.can_transition_to(
                TaskStatus.RUNNING
            ):
                self.tasks.transition(
                    request.task_id,
                    TaskStatus.RUNNING,
                    actor=record.decided_by,
                    reason="approval granted",
                )
        return record

    # --- integrity -----------------------------------------------------------

    def verify_integrity(self) -> ChainVerification:
        verification = self.ledger.verify_chain()
        self.ledger.append(
            event_type="ledger.verified",
            actor=ActorIdentity.kernel("integrity"),
            project_id=self.system_project.project_id,
            correlation_id=new_id("cor"),
            payload={
                "ok": verification.ok,
                "checked": verification.checked,
                "first_divergence_seq": verification.first_divergence_seq,
            },
        )
        return verification

    def create_checkpoint(self, *, external_ref: str | None = None) -> Checkpoint:
        return self.checkpoints.create(
            actor=ActorIdentity.kernel("integrity"),
            project_id=self.system_project.project_id,
            correlation_id=new_id("cor"),
            external_ref=external_ref,
        )

    def build_receipt(self, task_id: str) -> ExecutionReceipt:
        task = self.tasks.get(task_id)
        operations = self.operations.list_for_task(task_id)
        attempts = {op.operation_id: self.operations.attempts(op.operation_id) for op in operations}
        action_receipt_ids = tuple(
            receipt.receipt_id for receipt in self.receipts.for_task(task_id)
        )
        verification = self.ledger.verify_chain()
        return build_execution_receipt(
            task=task,
            operations=operations,
            attempts=attempts,
            action_receipt_ids=action_receipt_ids,
            verification=verification,
            event_count=self.ledger.count(),
            generated_at=self.clock.now(),
        )

    def pending_approvals(self) -> tuple[ApprovalRequest, ...]:
        return self.approvals.pending()

    def review_queue(self):
        return self.operations.list_requiring_review()
