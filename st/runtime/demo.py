"""The Phase 0 acceptance scenario, runnable end to end.

``python -m st.runtime.demo --db <path>`` runs the scenario from the brief and
prints the evidence as JSON. The end-to-end test asserts against the same
function, so the demo cannot drift away from the tests.

It really kills a child process in the middle of an irreversible operation: the
child writes its side effect, then calls ``os._exit``. Two variants are run, one
where the tool can be asked afterwards whether the effect landed and one where
it cannot, so both recovery branches appear in the evidence.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from ..contracts.approval import ApprovalRequest
from ..contracts.enums import (
    ApprovalStatus,
    Permission,
    PermissionMode,
    ProvenanceKind,
    RiskClass,
    SideEffectClass,
    TaskStatus,
)
from ..security.registry import ToolSpec
from .executor import RegisteredTool
from .kernel import Kernel

TRANSFER_SCHEMA = {
    "type": "object",
    "properties": {"amount": {"type": "integer", "minimum": 1}},
    "required": ["amount"],
    "additionalProperties": False,
}
ECHO_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string", "minLength": 1}},
    "required": ["text"],
    "additionalProperties": False,
}
FETCH_SCHEMA = {
    "type": "object",
    "properties": {"url": {"type": "string", "minLength": 1}},
    "required": ["url"],
    "additionalProperties": False,
}

CHILD_SOURCE = r'''
import os, sys
sys.path.insert(0, sys.argv[1])
from st.contracts.enums import Permission, PermissionMode, RiskClass, SideEffectClass
from st.runtime.executor import RegisteredTool
from st.runtime.kernel import Kernel
from st.security.registry import ToolSpec

package_root, db_path, marker, task_id, tool_name, verifiable = sys.argv[1:7]
verifiable = verifiable == "yes"

def handler(arguments):
    with open(marker, "a", encoding="utf-8") as handle:
        handle.write("side-effect\n")
        handle.flush()
        os.fsync(handle.fileno())
    os._exit(9)

spec = ToolSpec(
    name=tool_name,
    description="simulated transfer",
    input_schema={
        "type": "object",
        "properties": {"amount": {"type": "integer", "minimum": 1}},
        "required": ["amount"],
        "additionalProperties": False,
    },
    risk=RiskClass.HIGH,
    side_effect=SideEffectClass.IRREVERSIBLE,
    permissions=frozenset({Permission.SPEND}),
    supports_side_effect_verification=verifiable,
)
kernel = Kernel.open(db_path, mode=PermissionMode.FULL)
kernel.register_tool(RegisteredTool(spec=spec, handler=handler))
kernel.execute(task_id, tool_name, {"amount": 25})
sys.exit(1)
'''


def _spend_tool(
    name: str,
    marker: Path,
    *,
    risk: RiskClass,
    verifiable: bool,
    permissions: frozenset[Permission] = frozenset({Permission.SPEND}),
) -> RegisteredTool:
    def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        with marker.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(arguments, sort_keys=True) + "\n")
        return {"transferred": arguments["amount"]}

    def verifier(arguments: dict[str, Any]) -> bool:
        return marker.exists() and marker.read_text(encoding="utf-8").strip() != ""

    spec = ToolSpec(
        name=name,
        description="simulated irreversible transfer",
        input_schema=TRANSFER_SCHEMA,
        risk=risk,
        side_effect=SideEffectClass.IRREVERSIBLE,
        permissions=permissions,
        supports_side_effect_verification=verifiable,
    )
    return RegisteredTool(spec=spec, handler=handler, verifier=verifier if verifiable else None)


def _echo_tool() -> RegisteredTool:
    spec = ToolSpec(
        name="demo.echo",
        description="echo the supplied text",
        input_schema=ECHO_SCHEMA,
        risk=RiskClass.LOW,
        side_effect=SideEffectClass.NONE,
        permissions=frozenset({Permission.FS_READ}),
    )
    return RegisteredTool(spec=spec, handler=lambda arguments: {"echoed": arguments["text"]})


def _fetch_tool() -> RegisteredTool:
    spec = ToolSpec(
        name="demo.fetch",
        description="fetch a page (simulated)",
        input_schema=FETCH_SCHEMA,
        risk=RiskClass.LOW,
        side_effect=SideEffectClass.NONE,
        permissions=frozenset({Permission.NETWORK}),
        egress=True,
    )
    return RegisteredTool(spec=spec, handler=lambda arguments: {"bytes": len(arguments["url"])})


def _register_all(kernel: Kernel, marker: Path, crash_verified: Path, crash_blind: Path) -> None:
    kernel.register_tool(_echo_tool())
    kernel.register_tool(_fetch_tool())
    kernel.register_tool(_spend_tool("demo.transfer", marker, risk=RiskClass.CRITICAL, verifiable=True))
    kernel.register_tool(
        _spend_tool("demo.transfer_verified", crash_verified, risk=RiskClass.HIGH, verifiable=True)
    )
    kernel.register_tool(
        _spend_tool("demo.transfer_blind", crash_blind, risk=RiskClass.HIGH, verifiable=False)
    )


def _count_lines(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(1 for _ in path.open("r", encoding="utf-8"))


def _spawn_crash(
    workdir: Path, db_path: Path, marker: Path, task_id: str, tool_name: str, verifiable: bool
) -> int:
    child = workdir / "crash_child.py"
    child.write_text(CHILD_SOURCE, encoding="utf-8")
    package_root = str(Path(__file__).resolve().parents[2])
    env = {**os.environ, "PYTHONPATH": package_root}
    result = subprocess.run(
        [
            sys.executable,
            str(child),
            package_root,
            str(db_path),
            str(marker),
            task_id,
            tool_name,
            "yes" if verifiable else "no",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=180,
    )
    return result.returncode


def run_scenario(db_path: str | Path, *, spawn_crash: bool = True) -> dict[str, Any]:
    """Run the acceptance scenario and return the evidence."""

    db_path = Path(db_path)
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()
    workdir = Path(tempfile.mkdtemp(prefix="st-demo-"))
    marker = workdir / "side-effects.txt"
    crash_verified_marker = workdir / "crash-verified.txt"
    crash_blind_marker = workdir / "crash-blind.txt"
    evidence: dict[str, Any] = {"db_path": str(db_path), "steps": []}

    kernel = Kernel.open(db_path, local_tz="Africa/Cairo", mode=PermissionMode.FULL)
    try:
        _register_all(kernel, marker, crash_verified_marker, crash_blind_marker)

        project = kernel.create_project("phase-0-acceptance")
        task = kernel.create_task(
            project_id=project.project_id, goal="prove the foundation end to end"
        )
        evidence["project_id"] = project.project_id
        evidence["task_id"] = task.task_id
        evidence["steps"].append({"step": "project and task created", "status": task.status.value})

        kernel.transition_task(task.task_id, TaskStatus.RUNNING, reason="scenario start")

        echo = kernel.execute(task.task_id, "demo.echo", {"text": "hello"})
        evidence["operation"] = {
            "operation_id": echo.operation_id,
            "status": echo.status.value,
            "idempotency_key": echo.receipt.idempotency_key,
            "receipt_id": echo.receipt.receipt_id,
        }
        evidence["steps"].append({"step": "logical operation executed", "status": echo.status.value})

        replay = kernel.execute(
            task.task_id, "demo.echo", {"text": "hello"}, logical_operation_id=echo.operation_id
        )
        evidence["steps"].append(
            {
                "step": "same operation retried",
                "status": replay.status.value,
                "deduplicated": replay.deduplicated,
                "key_stable": replay.receipt.idempotency_key == echo.receipt.idempotency_key,
            }
        )

        kernel.taint_task(task.task_id, ProvenanceKind.BROWSER_CONTENT, source_ref="demo")
        blocked = kernel.execute(task.task_id, "demo.transfer", {"amount": 25})
        approval: ApprovalRequest | None = blocked.approval_request
        evidence["steps"].append(
            {
                "step": "spend tool attempted with untrusted input",
                "status": blocked.status.value,
                "approval_required": approval is not None,
                "approval_id": approval.approval_id if approval else None,
            }
        )

        if approval is not None:
            kernel.decide_approval(approval.approval_id, ApprovalStatus.APPROVED, note="demo")
            approved = kernel.execute(
                task.task_id, "demo.transfer", {"amount": 25}, approval_id=approval.approval_id
            )
            evidence["steps"].append(
                {"step": "spend tool after approval", "status": approved.status.value}
            )

        crash_tasks = []
        for goal in (
            "survive an interrupted, verifiable transfer",
            "survive an interrupted, unverifiable transfer",
        ):
            crash_task = kernel.create_task(project_id=project.project_id, goal=goal)
            kernel.transition_task(crash_task.task_id, TaskStatus.RUNNING, reason="scenario start")
            crash_tasks.append(crash_task.task_id)
        evidence["crash_task_ids"] = crash_tasks
    finally:
        kernel.close()

    if spawn_crash:
        for label, tool_name, crash_marker, verifiable, task_id in (
            ("verified", "demo.transfer_verified", crash_verified_marker, True, crash_tasks[0]),
            ("blind", "demo.transfer_blind", crash_blind_marker, False, crash_tasks[1]),
        ):
            exit_code = _spawn_crash(workdir, db_path, crash_marker, task_id, tool_name, verifiable)
            evidence["steps"].append(
                {
                    "step": f"child process killed mid-operation ({label})",
                    "exit_code": exit_code,
                    "side_effects_on_disk": _count_lines(crash_marker),
                }
            )

    kernel = Kernel.open(db_path, local_tz="Africa/Cairo", mode=PermissionMode.FULL)
    try:
        _register_all(kernel, marker, crash_verified_marker, crash_blind_marker)
        report = kernel.start()
        evidence["steps"].append(
            {
                "step": "restart and reconcile",
                "scanned": report.scanned,
                "reconciled_succeeded": list(report.reconciled_succeeded),
                "manual_review": list(report.manual_review),
                "retried": list(report.retried),
                "side_effects_verifiable_tool": _count_lines(crash_verified_marker),
                "side_effects_blind_tool": _count_lines(crash_blind_marker),
            }
        )

        verification = kernel.verify_integrity()
        evidence["integrity"] = {
            "ok": verification.ok,
            "checked": verification.checked,
            "head_seq": verification.head_seq,
            "head_hash": verification.head_hash,
        }

        receipt = kernel.build_receipt(evidence["task_id"])
        evidence["receipt"] = {
            "receipt_id": receipt.receipt_id,
            "digest": receipt.digest,
            "digest_verifies": receipt.verify(),
            "operations": len(receipt.operations),
            "chain_ok": receipt.integrity.chain_ok,
            "event_count": receipt.event_count,
        }

        checkpoint = kernel.create_checkpoint()
        evidence["checkpoint"] = {
            "checkpoint_id": checkpoint.checkpoint_id,
            "upto_seq": checkpoint.upto_seq,
            "signed": checkpoint.is_signed,
            "anchored": checkpoint.is_anchored,
        }

        tamper_seq = 3
        kernel.db.execute("DROP TRIGGER events_no_update")
        kernel.db.execute(
            "UPDATE events SET payload = ? WHERE seq = ?", ('{"tampered":true}', tamper_seq)
        )
        after = kernel.ledger.verify_chain()
        evidence["tampering"] = {
            "tampered_seq": tamper_seq,
            "detected": not after.ok,
            "first_divergence_seq": after.first_divergence_seq,
            "reasons": sorted({failure.reason for failure in after.failures}),
            "checkpoint_still_matches": kernel.checkpoints.verify(checkpoint)["ok"],
        }
        kernel.db.execute(
            "CREATE TRIGGER events_no_update BEFORE UPDATE ON events BEGIN "
            "SELECT RAISE(ABORT, 'the event ledger is append-only: UPDATE is refused'); END"
        )

        kernel.transition_task(evidence["task_id"], TaskStatus.DONE, reason="scenario complete")
        evidence["final_task_status"] = kernel.tasks.get(evidence["task_id"]).status.value
        evidence["replay_matches_projection"] = kernel.tasks.assert_replay_matches(
            evidence["task_id"]
        )
        evidence["events"] = kernel.ledger.count()
        evidence["operations"] = [
            {"tool": op.tool_name, "status": op.status.value, "attempts": op.attempt_count}
            for op in kernel.operations.list_for_task(evidence["task_id"])
        ]
        evidence["review_queue"] = [op.tool_name for op in kernel.review_queue()]
    finally:
        kernel.close()

    return evidence


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Phase 0 acceptance scenario")
    parser.add_argument("--db", default=str(Path(tempfile.gettempdir()) / "st-phase0-demo.db"))
    parser.add_argument("--no-crash", action="store_true", help="skip the child-process crash")
    args = parser.parse_args(argv)
    evidence = run_scenario(args.db, spawn_crash=not args.no_crash)
    print(json.dumps(evidence, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
