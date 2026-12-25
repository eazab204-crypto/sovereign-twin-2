"""The LangGraph wiring.

Graph shape:

    START -> plan -> authorize -> [approval_gate] -> execute -> verify -> ...
                        ^                                               |
                        +-----------------------------------------------+
                                                                        v
                                                                    finalize -> END

`plan` and `authorize` are separate because planning is a suggestion and
authorization is a decision. `approval_gate` is the only place `interrupt()` is
called, so a pause for the owner is a property of the graph, not a convention.

Checkpointing uses LangGraph's `SqliteSaver`, which is what makes a workflow
survive a process restart: the next process opens the same thread id and
continues from the last completed node.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from ..errors import SovereignError
from ..tasks import TaskService
from .nodes import WorkflowNodes
from .state import WorkflowState


@dataclass
class WorkflowResult:
    task_id: str
    status: str
    interrupted: bool
    interrupt_payload: dict | None
    values: dict[str, Any]
    next_nodes: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "status": self.status,
            "interrupted": self.interrupted,
            "interrupt": self.interrupt_payload,
            "next": list(self.next_nodes),
            "report": self.values.get("report"),
            "plan_source": self.values.get("plan_source"),
        }


class SovereignWorkflow:
    def __init__(self, *, nodes: WorkflowNodes, tasks: TaskService, checkpoint_path: str | Path):
        self.nodes = nodes
        self.tasks = tasks
        self.checkpoint_path = Path(checkpoint_path)
        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.checkpoint_path), check_same_thread=False, isolation_level=None)
        self._saver = SqliteSaver(self._conn)
        self.graph = self._build()

    def _build(self):
        graph = StateGraph(WorkflowState)
        graph.add_node("plan", self.nodes.plan)
        graph.add_node("authorize", self.nodes.authorize)
        graph.add_node("approval_gate", self.nodes.approval_gate)
        graph.add_node("execute", self.nodes.execute)
        graph.add_node("verify", self.nodes.verify)
        graph.add_node("finalize", self.nodes.finalize)

        graph.add_edge(START, "plan")
        graph.add_edge("plan", "authorize")
        graph.add_conditional_edges("authorize", self.nodes.route_after_authorize,
                                    {"approval_gate": "approval_gate", "execute": "execute", "finalize": "finalize"})
        graph.add_conditional_edges("approval_gate", self.nodes.route_after_approval,
                                    {"execute": "execute", "finalize": "finalize"})
        graph.add_conditional_edges("execute", self.nodes.route_after_execute,
                                    {"verify": "verify", "finalize": "finalize"})
        graph.add_conditional_edges("verify", self.nodes.route_after_verify,
                                    {"authorize": "authorize", "finalize": "finalize"})
        graph.add_edge("finalize", END)
        return graph.compile(checkpointer=self._saver)

    # -- driving -----------------------------------------------------------
    def _config(self, task_id: str) -> dict:
        return {"configurable": {"thread_id": task_id}, "recursion_limit": 60}

    @staticmethod
    def _interrupt_of(result: dict) -> dict | None:
        interrupts = result.get("__interrupt__") or ()
        if not interrupts:
            return None
        first = interrupts[0]
        return getattr(first, "value", first)

    def start(self, task_id: str, *, plan_hint: list[dict] | None = None) -> WorkflowResult:
        task = self.tasks.get(task_id)
        initial: WorkflowState = {
            "task_id": task.task_id,
            "project_id": task.project_id,
            "goal": task.goal,
            "step": 0,
            "results": [],
            "status": "started",
            "plan_hint": plan_hint or [],
        }
        result = self.graph.invoke(initial, self._config(task_id))
        return self._wrap(task_id, result)

    def resume(self, task_id: str, decision: dict) -> WorkflowResult:
        if not isinstance(decision, dict) or "approved" not in decision:
            raise SovereignError("a resume decision must be a dict with an 'approved' key")
        result = self.graph.invoke(Command(resume=decision), self._config(task_id))
        return self._wrap(task_id, result)

    def _wrap(self, task_id: str, result: dict) -> WorkflowResult:
        snapshot = self.graph.get_state(self._config(task_id))
        return WorkflowResult(
            task_id=task_id,
            status=str(result.get("status") or snapshot.values.get("status") or "unknown"),
            interrupted=bool(self._interrupt_of(result)),
            interrupt_payload=self._interrupt_of(result),
            values={k: v for k, v in snapshot.values.items()},
            next_nodes=tuple(snapshot.next or ()),
        )

    def snapshot(self, task_id: str) -> dict:
        snapshot = self.graph.get_state(self._config(task_id))
        return {
            "task_id": task_id,
            "next": list(snapshot.next or ()),
            "values": {k: v for k, v in snapshot.values.items()},
            "checkpoint_id": (snapshot.config.get("configurable", {}) or {}).get("checkpoint_id"),
        }

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:  # noqa: BLE001 - closing twice is fine
            pass
