"""Node implementations.

Each node does one thing and returns a partial state update. Nodes never touch
the filesystem, a browser or a shell directly: they ask the executor, which
means the same policy, approval and ledger path applies to a workflow step as to
a CLI call.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

from langgraph.types import interrupt

from ..errors import ApprovalInvalid, ApprovalRequired, ProviderUnavailable, SovereignError
from ..ids import sha256_text
from ..ledger import EventLedger
from ..policy.approvals import ApprovalService
from ..policy.engine import PolicyEngine
from ..policy.registry import ToolRegistry
from ..providers.base import ChatRequest, Message
from ..providers.gateway import ModelGateway
from ..tasks import TaskService
from ..execution.executor import ToolExecutor
from ..execution.operations import COMMITTED, OperationService
from .state import PlanStep, WorkflowState

PLAN_SYSTEM = """You are the planning component of a task runtime.
You are given a goal and a catalogue of registered tools.
Return ONLY a JSON object of the form:
{"steps": [{"tool": "<tool name>", "arguments": {...}, "why": "<one short sentence>"}]}
Rules:
- Use only tools from the catalogue. Never invent a tool name.
- 1 to 4 steps. The smallest plan that accomplishes the goal wins.
- Every argument must satisfy that tool's input schema.
- Do not add commentary outside the JSON object."""


def _extract_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.S)
        if match:
            return json.loads(match.group(0))
        raise


class WorkflowNodes:
    def __init__(
        self,
        *,
        tasks: TaskService,
        registry: ToolRegistry,
        policy: PolicyEngine,
        executor: ToolExecutor,
        operations: OperationService,
        approvals: ApprovalService,
        ledger: EventLedger,
        gateway: ModelGateway | None,
        receipts: Any | None = None,
    ):
        self.tasks = tasks
        self.registry = registry
        self.policy = policy
        self.executor = executor
        self.operations = operations
        self.approvals = approvals
        self.ledger = ledger
        self.gateway = gateway
        #: The receipt service, when the composition root supplies one. A
        #: workflow run that issues no receipt leaves the owner with operations
        #: and a ledger but nothing that binds them together.
        self.receipts = receipts

    # -- planning ----------------------------------------------------------
    def catalogue(self) -> list[dict]:
        return [
            {"tool": spec.name, "description": spec.description,
             "side_effect": spec.side_effect.value, "risk": spec.risk.value,
             "input_schema": spec.input_schema}
            for spec in self.registry.all()
            if spec.handler is not None
        ]

    def plan(self, state: WorkflowState) -> dict:
        task = self.tasks.get(state["task_id"])
        if task.status == "queued":
            task = self.tasks.transition(task.task_id, "running", "workflow started")
        catalogue = self.catalogue()
        baseline = self._workspace_baseline(task.task_id)

        hint = state.get("plan_hint") or []
        if hint:
            names = {entry["tool"] for entry in catalogue}
            steps = [dict(step) for step in hint if step.get("tool") in names]
            if len(steps) != len(hint):
                missing = [step.get("tool") for step in hint if step.get("tool") not in names]
                raise SovereignError(f"plan hint references unregistered tools: {missing}")
            self.ledger.append("workflow.planned", task_id=task.task_id,
                               payload={"source": "provided", "steps": steps})
            return {"plan": steps, "plan_source": "provided", "step": 0, "results": [],
                    "status": "planned", "workspace_snapshot": baseline}

        source = "model"
        error: str | None = None
        steps: list[PlanStep] = []

        if self.gateway is not None:
            request = ChatRequest(
                messages=[
                    Message("system", PLAN_SYSTEM),
                    Message("user", json.dumps({"goal": state["goal"], "tools": catalogue}, indent=None)),
                ],
                json_mode=True,
                temperature=0.0,
                max_output_tokens=800,
            )
            try:
                response = self.gateway.complete(request)
                parsed = _extract_json(response.text)
                raw_steps = parsed.get("steps") or []
                for raw in raw_steps[:4]:
                    name = str(raw.get("tool", "")).strip()
                    if self.registry.get(name) is None:
                        raise SovereignError(f"model planned an unregistered tool: {name}")
                    steps.append({"tool": name, "arguments": raw.get("arguments") or {},
                                  "why": str(raw.get("why", ""))[:200]})
                if not steps:
                    raise SovereignError("model returned an empty plan")
                self.ledger.append("workflow.planned", task_id=task.task_id, payload={
                    "source": "model", "provider": response.provider, "model": response.model,
                    "fallback_used": response.fallback_used, "steps": steps,
                })
            except (ProviderUnavailable, SovereignError, json.JSONDecodeError, ValueError) as exc:
                error = f"{type(exc).__name__}: {exc}"
                steps = []
                source = "unavailable"

        if not steps:
            steps = self._fallback_plan(state["goal"], catalogue, state.get("plan_hint"))
            source = "builtin_fallback" if steps else "none"
            self.ledger.append("workflow.planned", task_id=task.task_id, payload={
                "source": source, "model_error": error, "steps": steps,
            })

        return {"plan": steps, "plan_source": source, "step": 0, "results": [],
                "status": "planned", "error": error if source != "model" else None,
                "workspace_snapshot": baseline}

    def _workspace_baseline(self, task_id: str) -> dict | None:
        """The workspace as it was before the task ran, or None.

        Taken once, at planning time, so a later verification can tell what the
        task changed from what was already there. A task with no workspace has
        no baseline, and needs none.
        """
        workspace_id = self.tasks.workspace_for_task(task_id)
        workspaces = getattr(self, "workspaces", None)
        if workspace_id is None or workspaces is None:
            return None
        from ..software.verify import scan_workspace

        return scan_workspace(Path(workspaces.get(workspace_id).root))

    def _fallback_plan(self, goal: str, catalogue: list[dict], hint: list[dict] | None = None) -> list[PlanStep]:
        """A deterministic plan used only when no model is reachable.

        It is recorded as `builtin_fallback` in the ledger so a reader can never
        mistake it for model output.
        """
        names = {entry["tool"] for entry in catalogue}
        if hint:
            steps = [s for s in hint if s.get("tool") in names]
            if steps:
                return steps
        if "artifact.write_text" in names:
            return [{"tool": "artifact.write_text",
                     "arguments": {"name": "goal.txt", "text": goal},
                     "why": "record the goal as an artifact (no model available)"}]
        return []

    # -- authorization -----------------------------------------------------
    def authorize(self, state: WorkflowState) -> dict:
        task = self.tasks.get(state["task_id"])
        index = state.get("step", 0)
        plan = state.get("plan") or []
        if index >= len(plan):
            return {"pending": None}
        step = plan[index]
        decision = self.policy.evaluate(task=task, tool_name=step["tool"], arguments=step.get("arguments") or {})
        self.ledger.append("workflow.authorized", task_id=task.task_id, payload={
            "step": index, "tool": step["tool"], "decision": decision.to_dict(),
        })
        return {
            "pending": {
                "step": index, "tool": step["tool"], "arguments": step.get("arguments") or {},
                "why": step.get("why", ""), "decision": decision.to_dict(),
                "requires_approval": decision.requires_approval,
            },
            "status": "authorized",
        }

    # -- approval interrupt ------------------------------------------------
    def approval_gate(self, state: WorkflowState) -> dict:
        task = self.tasks.get(state["task_id"])
        pending = state.get("pending") or {}
        step = state["plan"][pending["step"]]
        approval = self.approvals.request(
            task_id=task.task_id,
            tool_name=step["tool"],
            arguments=step.get("arguments") or {},
            spec=self.registry.require(step["tool"]),
            risk=pending["decision"]["risk"],
            summary=f"{step['tool']} ({pending['decision']['risk']}) for: {task.goal[:120]}",
        )
        if task.status == "running":
            self.tasks.transition(task.task_id, "waiting_approval", f"approval {approval.approval_id}")
        payload = {
            "approval_id": approval.approval_id,
            "tool": step["tool"],
            "arguments": step.get("arguments") or {},
            "risk": pending["decision"]["risk"],
            "summary": approval.summary,
            "digest": approval.action_digest,
            "question": "Approve this action?",
        }
        decision = interrupt(payload)
        approved = bool(decision.get("approved"))
        decided_by = str(decision.get("decided_by") or "owner")
        note = decision.get("note")
        try:
            self.approvals.decide(approval.approval_id, approved=approved, decided_by=decided_by, note=note)
        except ApprovalInvalid:
            current = self.approvals.get(approval.approval_id)
            approved = current.status == "approved"
        if approved:
            self.tasks.transition(task.task_id, "running", f"approval {approval.approval_id} granted")
        return {
            "approval": {"approval_id": approval.approval_id, "approved": approved, "decided_by": decided_by},
            "approval_id": approval.approval_id if approved else None,
            "approved": approved,
            "status": "approved" if approved else "denied",
        }

    # -- execution ---------------------------------------------------------
    def execute(self, state: WorkflowState) -> dict:
        task = self.tasks.get(state["task_id"])
        pending = state.get("pending") or {}
        step = state["plan"][pending["step"]]
        if state.get("approved") is False:
            return {"status": "denied", "results": (state.get("results") or []) + [{
                "step": pending["step"], "tool": step["tool"], "status": "denied_by_owner",
            }]}
        if task.status == "waiting_approval":
            task = self.tasks.transition(task.task_id, "running", "approval resolved")
        elif task.status == "queued":
            task = self.tasks.transition(task.task_id, "running", "workflow started")
        try:
            result = self.executor.execute(
                task, step["tool"], step.get("arguments") or {},
                approval_id=state.get("approval_id"), step=pending["step"],
            )
        except ApprovalRequired as exc:
            # Should not happen: the gate precedes execution. If it does, stop
            # rather than execute without the approval it asked for.
            return {"status": "approval_required", "error": str(exc)}
        except SovereignError as exc:
            # A failing tool fails the step and the task. It does not take the
            # process down, because the run still owes the owner a record of
            # what happened and what did not.
            self.ledger.append("workflow.step_failed", task_id=task.task_id,
                               payload={"step": pending["step"], "tool": step["tool"],
                                        "error": f"{type(exc).__name__}: {exc}"})
            return {
                "results": (state.get("results") or []) + [{
                    "step": pending["step"], "tool": step["tool"], "status": "failed",
                    "error": f"{type(exc).__name__}: {exc}",
                }],
                "step": pending["step"] + 1,
                "status": "step_failed",
            }
        return {
            "results": (state.get("results") or []) + [{
                "step": pending["step"], "tool": step["tool"], "status": "executed",
                **result.to_dict(),
            }],
            "step": pending["step"] + 1,
            "status": "executed",
            "approval_id": None,
            "approved": None,
            "tainted": self.tasks.get(task.task_id).tainted,
        }

    # -- independent verification ------------------------------------------
    def verify(self, state: WorkflowState) -> dict:
        """Check the last step against the ledger, not against the executor."""
        task = self.tasks.get(state["task_id"])
        results = list(state.get("results") or [])
        if not results:
            return {"status": "verified"}
        last = results[-1]
        checks: list[dict] = []
        operation_id = last.get("operation_id")
        if operation_id:
            operation = self.operations.get(operation_id)
            checks.append({"check": "operation_committed", "ok": operation.state == COMMITTED,
                           "detail": operation.state})
            committed = self.ledger.events(task_id=task.task_id, types=["operation.committed"])
            recorded = [e for e in committed if e.payload.get("operation_id") == operation_id]
            if recorded and operation.result is not None:
                digest = sha256_text(json.dumps(operation.result, sort_keys=True, default=str))
                checks.append({"check": "result_matches_ledger",
                               "ok": recorded[-1].payload.get("result_digest") == digest,
                               "detail": "result digest compared with the recorded event"})
            else:
                checks.append({"check": "result_matches_ledger", "ok": False, "detail": "no committed event found"})
        for artifact in last.get("result", {}).get("artifacts", []) if isinstance(last.get("result"), dict) else []:
            verified = self.executor.artifacts.verify(artifact["artifact_id"])
            checks.append({"check": "artifact_hash", "ok": bool(verified.get("ok")), "detail": verified})
        if last.get("verification") is not None:
            checks.append({"check": "tool_verifier", "ok": bool(last["verification"].get("ok")),
                           "detail": last["verification"]})
        workspace_id = self.tasks.workspace_for_task(task.task_id)
        if workspace_id is not None:
            # Independent verification: it reads the ledger, the workspace and
            # the artifact store rather than the agent's claim, and it checks
            # what the task actually did rather than what it might have done.
            from ..software import changes as change_set
            from ..software.verify import (manifest_diff_text, manifest_difference,
                                           scan_workspace, verify_read_only, verify_task)

            workspaces = getattr(self, "workspaces", None)
            root = Path(workspaces.get(workspace_id).root) if workspaces is not None else None
            if root is not None:
                claimed = change_set.for_task(self.ledger, task.task_id)
                baseline = state.get("workspace_snapshot")
                current = scan_workspace(root)
                changed = manifest_difference((baseline or {}).get("files", {}), current["files"])
                unclaimed = [c for c in changed if c["path"] not in set(claimed)]
                artifacts = [a for r in results
                             for a in (r.get("result") or {}).get("artifacts", [])]
                test_verdict = next((r.get("result", {}).get("verdict") for r in reversed(results)
                                     if isinstance(r.get("result"), dict)
                                     and r["result"].get("verdict")), None)
                if claimed or changed:
                    # The task claims changes, or the workspace changed under it.
                    # Either way there is a diff to record, and a change nobody
                    # claimed fails the verification.
                    diff_text = manifest_diff_text(changed)
                    independent = verify_task(
                        root=root, claimed=claimed, staged=[], artifacts=artifacts,
                        artifact_store=self.executor.artifacts, test_verdict=test_verdict,
                        containment=[c for r in results
                                     for c in [(r.get("result") or {}).get("containment")] if c],
                        receipt_ok=True,
                        diff_text=diff_text, diff_digest=sha256_text(diff_text),
                        require_tests=test_verdict is not None,
                    )
                    independent["checks"].append(
                        {"check": "no_unclaimed_changes", "ok": not unclaimed, "detail": unclaimed})
                    independent["ok"] = all(c["ok"] for c in independent["checks"])
                    independent["outcome"] = "PASS" if independent["ok"] else "FAIL"
                else:
                    # A read-only task is verified as one: nothing changed that
                    # it did not say, and its artifacts still verify.
                    independent = verify_read_only(changed=unclaimed, artifacts=artifacts,
                                                   artifact_store=self.executor.artifacts)
                checks.append({"check": "independent_verification", "ok": independent["ok"],
                               "detail": independent["checks"]})
        last["verified"] = {"ok": all(c["ok"] for c in checks) and bool(checks), "checks": checks}
        results[-1] = last
        self.ledger.append("workflow.step_verified", task_id=task.task_id,
                           payload={"step": last.get("step"), "tool": last.get("tool"),
                                    "ok": last["verified"]["ok"], "checks": checks})
        return {"results": results, "status": "verified" if last["verified"]["ok"] else "verification_failed"}

    # -- finalize ----------------------------------------------------------
    def finalize(self, state: WorkflowState) -> dict:
        task = self.tasks.get(state["task_id"])
        results = state.get("results") or []
        executed = [r for r in results if r.get("status") == "executed"]
        failed = [r for r in results if r.get("status") not in {"executed"}]
        ok = bool(executed) and not failed and all(r.get("verified", {}).get("ok") for r in executed)
        report = {
            "task_id": task.task_id,
            "goal": task.goal,
            "plan_source": state.get("plan_source"),
            "steps_planned": len(state.get("plan") or []),
            "steps_executed": len(executed),
            "steps_not_executed": len(failed),
            "verified": ok,
            "tainted": self.tasks.get(task.task_id).tainted,
            "results": [
                {"step": r.get("step"), "tool": r.get("tool"), "status": r.get("status"),
                 "operation_id": r.get("operation_id"), "verified": r.get("verified"),
                 "cached": r.get("cached"), "result": r.get("result"),
                 "verification": r.get("verification"), "error": r.get("error")}
                for r in results
            ],
        }
        if task.status not in {"done", "failed", "cancelled"}:
            self.tasks.transition(task.task_id, "done" if ok else "failed",
                                  "workflow finished" if ok else "workflow finished without a verified result")
        if self.receipts is not None:
            # One receipt per run, bound the same way the acceptance scenario
            # binds it: it names the events of this task and the chain head at
            # the moment it was issued.
            issued = self.receipts.issue(task_id=task.task_id)
            report["receipt_id"] = issued["receipt_id"]
        self.ledger.append("workflow.finished", task_id=task.task_id, payload=report)
        return {"report": report, "status": "done" if ok else "failed"}

    # -- routing helpers ---------------------------------------------------
    def route_after_authorize(self, state: WorkflowState) -> str:
        pending = state.get("pending")
        if not pending:
            return "finalize"
        return "approval_gate" if pending.get("requires_approval") else "execute"

    def route_after_approval(self, state: WorkflowState) -> str:
        return "execute" if state.get("approved") else "finalize"

    def route_after_execute(self, state: WorkflowState) -> str:
        if state.get("status") in {"denied", "approval_required", "step_failed"}:
            return "finalize"
        return "verify"

    def route_after_verify(self, state: WorkflowState) -> str:
        if state.get("step", 0) >= len(state.get("plan") or []):
            return "finalize"
        return "authorize"
