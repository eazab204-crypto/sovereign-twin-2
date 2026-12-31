"""The CLI's engine command runs on the governed path, and only there.

`python -m sovereign_twin openhands-task` used to start an engine conversation
without a bridge. WP-11 refuses that, which is why the command has to build the
bridge itself: the runtime's executor, a task, a workspace bound to the scope and
the kernel registry. These tests pin the wiring and pin the refusal that stays.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from sovereign_twin.cli import cmd_openhands_task
from sovereign_twin.errors import AdapterUnavailable
from sovereign_twin.native_tools import ENGINE_TOOLS
from sovereign_twin.software.bridge import GovernedToolExecutor
from sovereign_twin.software.openhands_backend import OpenHandsBackend, ProbeResult


def _args(tmp_path: Path, *, instruction: str = "create NOTES.md") -> argparse.Namespace:
    scope = tmp_path / "scope"
    scope.mkdir(exist_ok=True)
    return argparse.Namespace(
        instruction=instruction,
        scope=str(scope),
        max_iterations=3,
        report_out=str(tmp_path / "openhands-report.json"),
        data_dir=str(tmp_path / "data"),
        db=None,
    )


def _fake_run(created: list[str]):
    """A stand-in for the engine that records what the CLI handed it."""
    captured: dict = {}

    def run(self, instruction, *, scope_dir=None, bridge=None, task=None, registry=None,
            allowed_tools=None):
        captured.update({"instruction": instruction, "scope_dir": scope_dir, "bridge": bridge,
                         "task": task, "registry": registry, "allowed_tools": allowed_tools})
        for name in created:
            (Path(scope_dir) / name).write_text("bounded task completed\n", encoding="utf-8")
        return {"mode": "local", "scope": str(scope_dir), "created_files": list(created),
                "events": 4, "duration_ms": 12.5, "kernel_calls": [], "governed": True}

    return run, captured


def test_the_cli_hands_the_engine_a_governed_bridge(tmp_path, monkeypatch):
    run, captured = _fake_run(["NOTES.md"])
    monkeypatch.setattr(OpenHandsBackend, "run_bounded_task", run)

    assert cmd_openhands_task(_args(tmp_path)) == 0

    assert isinstance(captured["bridge"], GovernedToolExecutor)
    assert captured["bridge"].allowed_tools == set(ENGINE_TOOLS)
    assert captured["task"] is not None and captured["task"].task_id
    assert captured["registry"] is not None
    assert Path(captured["scope_dir"]).resolve() == (tmp_path / "scope").resolve()


def test_the_cli_binds_the_task_to_the_scope_workspace(tmp_path, monkeypatch):
    run, captured = _fake_run(["NOTES.md"])
    monkeypatch.setattr(OpenHandsBackend, "run_bounded_task", run)

    assert cmd_openhands_task(_args(tmp_path)) == 0

    # The task the engine was given is the one the runtime created for this run,
    # bound to the workspace opened on the scope.
    from sovereign_twin.app import build_runtime
    from sovereign_twin.cli import _settings

    with build_runtime(_settings(_args(tmp_path)), start_mcp=False) as runtime:
        task = runtime.tasks.get(captured["task"].task_id)
        workspace_id = runtime.tasks.workspace_for_task(task.task_id)
        assert workspace_id is not None
        assert Path(runtime.workspaces.get(workspace_id).root).resolve() == (tmp_path / "scope").resolve()


def test_the_gate_report_says_pass_only_when_a_file_was_created(tmp_path, monkeypatch):
    run, _captured = _fake_run(["NOTES.md"])
    monkeypatch.setattr(OpenHandsBackend, "run_bounded_task", run)
    args = _args(tmp_path)
    assert cmd_openhands_task(args) == 0
    report = json.loads(Path(args.report_out).read_text(encoding="utf-8"))
    assert report["job"] == "openhands"
    assert report["capabilities"][0]["status"] == "PASS"


def test_nothing_created_is_a_failure_exit(tmp_path, monkeypatch):
    run, _captured = _fake_run([])
    monkeypatch.setattr(OpenHandsBackend, "run_bounded_task", run)
    args = _args(tmp_path)
    assert cmd_openhands_task(args) == 3
    report = json.loads(Path(args.report_out).read_text(encoding="utf-8"))
    assert report["capabilities"][0]["status"] == "FAIL"


def test_a_caller_without_a_bridge_is_still_refused(tmp_path, monkeypatch):
    """The refusal is the fix. It stays for every caller that does not pass one."""
    available = ProbeResult(available=True, python="3.12.10", python_ok=True,
                            sdk_version="1.73.1", modes=["local", "remote"],
                            detail="openhands-sdk 1.73.1 importable on Python 3.12.10")
    monkeypatch.setattr("sovereign_twin.software.openhands_backend.probe_environment",
                        lambda: available)
    backend = OpenHandsBackend(mode="local", workspace_dir=tmp_path, model="gemini/x",
                               api_key="key", max_iterations=2)
    with pytest.raises(AdapterUnavailable, match="governed bridge"):
        backend.run_bounded_task("create NOTES.md", scope_dir=tmp_path)
    with pytest.raises(AdapterUnavailable, match="governed bridge"):
        backend.run_bounded_task("create NOTES.md", scope_dir=tmp_path, bridge=None,
                                 task=object(), registry=object())


def test_the_cli_has_no_flag_that_turns_the_bridge_off():
    from sovereign_twin.cli import build_parser

    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["openhands-task", "--instruction", "x", "--no-bridge"])
