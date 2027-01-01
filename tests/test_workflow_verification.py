"""Verification of a workflow run, and the receipt a run leaves behind.

Two defects are pinned here:

* a task bound to a workspace was verified with the software-change verifier and
  no diff and no test verdict, so `diff_digest` and `tests_pass_on_rerun` were
  false for every run and every run was recorded as failed - including a task
  that only read a file;
* a workflow run issued no receipt at all, because receipts were only produced by
  the separate acceptance scenario.

The rule these tests hold to: a task is verified against what it actually did. A
task that changed files is verified against the diff those changes produced; a
task that changed nothing is verified as a read-only task; and a task that
changed something it never claimed fails either way.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from sovereign_twin.ids import sha256_text
from sovereign_twin.software.verify import (manifest_diff_text, manifest_difference,
                                            scan_workspace, verify_task)


#: The interpreter name the command allowlist knows on this platform.
PYTHON = "python3" if os.name == "posix" else "python"


def _bind(runtime, tmp_path: Path, task):
    root = tmp_path / f"ws-{task.task_id}"
    root.mkdir(parents=True, exist_ok=True)
    workspace = runtime.workspaces.open(f"ws-{task.task_id}", root, trust="trusted")
    runtime.tasks.bind_workspace(task.task_id, workspace.workspace_id)
    return root


def _start(runtime, project, tmp_path, plan, *, goal="smoke", before=None):
    task = runtime.tasks.create(project_id=project["project_id"], goal=goal)
    root = _bind(runtime, tmp_path, task)
    if before is not None:
        before(root)
    runtime.nodes.gateway = None
    result = runtime.workflow.start(task.task_id, plan_hint=plan)
    return task, root, result


def _independent(report: dict) -> dict:
    checks = report["results"][-1]["verified"]["checks"]
    found = [c for c in checks if c["check"] == "independent_verification"]
    assert found, f"no independent verification in {checks}"
    return found[0]


# ---------------------------------------------------------------------------
# the manifest the verification is built on
# ---------------------------------------------------------------------------

def test_scan_workspace_sees_files_and_ignores_build_state(tmp_path):
    (tmp_path / "a.txt").write_text("one", encoding="utf-8")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "a.cpython-312.pyc").write_bytes(b"x")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref", encoding="utf-8")

    manifest = scan_workspace(tmp_path)

    assert set(manifest["files"]) == {"a.txt"}
    assert manifest["truncated"] is False


def test_manifest_difference_names_added_modified_and_deleted(tmp_path):
    (tmp_path / "keep.txt").write_text("same", encoding="utf-8")
    (tmp_path / "gone.txt").write_text("bye", encoding="utf-8")
    before = scan_workspace(tmp_path)

    (tmp_path / "keep.txt").write_text("different", encoding="utf-8")
    (tmp_path / "gone.txt").unlink()
    (tmp_path / "new.txt").write_text("hi", encoding="utf-8")
    after = scan_workspace(tmp_path)

    changes = manifest_difference(before, after)
    statuses = {c["path"]: c["status"] for c in changes}

    assert statuses == {"keep.txt": "modified", "gone.txt": "deleted", "new.txt": "added"}
    assert manifest_diff_text(changes).count("\n") == 3


# ---------------------------------------------------------------------------
# verify_task keeps its old rule unless the caller says otherwise
# ---------------------------------------------------------------------------

def test_verify_task_still_requires_a_test_verdict_by_default(tmp_path):
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    diff = manifest_diff_text([{"path": "a.txt", "status": "modified", "before": [1, 1],
                                "after": [2, 2]}])

    result = verify_task(root=tmp_path, claimed=["a.txt"], staged=[], artifacts=[],
                         artifact_store=None, diff_text=diff, diff_digest=sha256_text(diff),
                         receipt_ok=True)

    checks = {c["check"]: c for c in result["checks"]}
    assert checks["tests_pass_on_rerun"]["ok"] is False
    assert result["ok"] is False


def test_verify_task_records_that_a_test_check_did_not_apply(tmp_path):
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    diff = manifest_diff_text([{"path": "a.txt", "status": "modified", "before": [1, 1],
                                "after": [2, 2]}])

    result = verify_task(root=tmp_path, claimed=["a.txt"], staged=[], artifacts=[],
                         artifact_store=None, diff_text=diff, diff_digest=sha256_text(diff),
                         receipt_ok=True, require_tests=False)

    checks = {c["check"]: c for c in result["checks"]}
    assert checks["tests_pass_on_rerun"]["ok"] is True
    assert checks["tests_pass_on_rerun"]["detail"]["applicable"] is False
    assert checks["diff_digest"]["ok"] is True


# ---------------------------------------------------------------------------
# a run, through the workflow
# ---------------------------------------------------------------------------

def test_read_only_task_is_verified_and_issues_a_receipt(runtime, project, tmp_path):
    task, root, result = _start(
        runtime, project, tmp_path,
        [{"tool": "software.file_read", "arguments": {"path": "seed.txt"}, "why": "read it"}],
        before=lambda r: (r / "seed.txt").write_text("seed\n", encoding="utf-8"),
    )

    report = result.values["report"]
    assert result.status == "done", report
    assert report["verified"] is True
    independent = _independent(report)
    assert independent["ok"] is True, independent
    assert {c["check"]: c["ok"] for c in independent["detail"]}["no_unclaimed_changes"] is True

    assert report["receipt_id"]
    assert runtime.receipts.verify(report["receipt_id"])["ok"] is True


def test_a_task_that_writes_a_file_is_verified_against_its_diff(runtime, project, tmp_path):
    task, root, result = _start(
        runtime, project, tmp_path,
        [{"tool": "software.file_write", "arguments": {"path": "note.txt", "text": "hello\n"},
          "why": "write it"}],
    )

    report = result.values["report"]
    assert result.status == "done", report
    assert report["verified"] is True
    independent = _independent(report)
    checks = {c["check"]: c for c in independent["detail"]}
    assert checks["diff_digest"]["ok"] is True
    assert checks["no_unclaimed_changes"]["ok"] is True
    assert (root / "note.txt").read_text(encoding="utf-8") == "hello\n"


def test_a_change_nobody_claimed_fails_the_verification(runtime, project, tmp_path):
    script = "from pathlib import Path\nPath('sneaky.txt').write_text('side effect', encoding='utf-8')\n"

    def seed(root: Path) -> None:
        (root / "make_change.py").write_text(script, encoding="utf-8")

    task, root, result = _start(
        runtime, project, tmp_path,
        [{"tool": "software.command_run",
          "arguments": {"argv": [PYTHON, "make_change.py"], "timeout_s": 60},
          "why": "run a program that writes a file nobody claimed"}],
        before=seed,
    )
    if result.interrupted:
        result = runtime.workflow.resume(task.task_id,
                                         {"approved": True, "decided_by": "test", "note": "smoke"})

    report = result.values["report"]
    command = [r for r in report["results"] if r["tool"] == "software.command_run"][-1]
    assert command["status"] == "executed", command
    independent = _independent(report)
    checks = {c["check"]: c for c in independent["detail"]}
    assert checks["no_unclaimed_changes"]["ok"] is False
    assert "sneaky.txt" in str(checks["no_unclaimed_changes"]["detail"])
    assert independent["ok"] is False
    assert report["verified"] is False
    assert result.status == "failed"


def test_each_run_issues_its_own_receipt(runtime, project, tmp_path):
    first_task, _, first = _start(
        runtime, project, tmp_path,
        [{"tool": "artifact.write_text", "arguments": {"name": "a.txt", "text": "one"},
          "why": "artifact"}],
    )
    second_task, _, second = _start(
        runtime, project, tmp_path,
        [{"tool": "artifact.write_text", "arguments": {"name": "b.txt", "text": "two"},
          "why": "artifact"}],
    )

    first_receipt = first.values["report"]["receipt_id"]
    second_receipt = second.values["report"]["receipt_id"]
    assert first_receipt and second_receipt
    assert first_receipt != second_receipt
    assert runtime.receipts.verify(first_receipt)["ok"] is True
    assert runtime.receipts.verify(second_receipt)["ok"] is True
    assert [r["receipt_id"] for r in runtime.receipts.for_task(first_task.task_id)] == [first_receipt]
