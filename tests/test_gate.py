"""The release gate: statuses, requirements and aggregation.

These tests are the regression proof that a failing mandatory capability can
never produce an accepted decision, which is what a green badge without them
would hide.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sovereign_twin.acceptance.gate import (
    REQUIRED,
    SPECS,
    Status,
    aggregate,
    evaluate_observations,
    exit_code,
)


def _obs(**overrides) -> dict:
    base = {
        "job": "unified",
        "platform": "Linux-7.0",
        "runtime_built": True,
        "executed": [
            {"tool": "model.complete", "status": "executed", "verified": True},
            {"tool": "mcp.workspace.write_note", "status": "executed", "verified": True},
            {"tool": "browser.extract", "status": "executed", "verified": True},
        ],
        "interrupted": True,
        "approval_id": "apr_1",
        "resumed_status": "done",
        "mcp_ready": True,
        "provider_answered": {"provider": "localtest", "model": "localtest-1"},
        "cloud_answered": None,
        "ollama": {},
        "openhands": {"skipped": True, "reason": "not installed"},
        "ledger_ok": True,
        "receipts_ok": True,
        "task_status": "done",
        "recovery": {"resolutions": [{"recovery_id": "rec_1"}], "duplicate": False},
    }
    base.update(overrides)
    return base


def _statuses(caps) -> dict:
    return {c.name: c.status for c in caps}


def test_a_clean_unified_run_passes_every_core_capability():
    caps = _statuses(evaluate_observations(_obs()))
    for name in ("single_runtime", "langgraph_orchestration", "mcp_gateway", "model_gateway",
                 "playwright", "persistence_recovery", "approval_and_default_deny",
                 "audit_and_receipts", "end_to_end"):
        assert caps[name] is Status.PASS, name


def test_platform_and_other_job_capabilities_are_skipped_not_passed():
    caps = _statuses(evaluate_observations(_obs()))
    assert caps["windows_compatibility"] is Status.SKIPPED
    assert caps["openhands"] is Status.SKIPPED
    assert caps["ollama_inference"] is Status.SKIPPED
    assert caps["cloud_provider"] is Status.SKIPPED


def test_a_failed_model_step_fails_the_gate():
    caps = _statuses(evaluate_observations(_obs(provider_answered=None)))
    assert caps["model_gateway"] is Status.FAIL
    result = aggregate({"unified": {"capabilities": [
        c.to_dict() for c in evaluate_observations(_obs(provider_answered=None))
    ]}})
    assert result["accepted"] is False
    assert "model_gateway" in result["missing"]
    assert exit_code(result) == 3


def test_a_skipped_required_capability_blocks_acceptance():
    caps = evaluate_observations(_obs(openhands={"skipped": True, "reason": "not installed"}))
    result = aggregate({"unified": {"capabilities": [c.to_dict() for c in caps]}})
    assert result["accepted"] is False
    assert set(result["missing"]) == {"windows_compatibility", "openhands", "ollama_inference"}


def test_other_jobs_can_supply_the_missing_capabilities():
    unified = evaluate_observations(_obs())
    windows = evaluate_observations(_obs(job="windows", platform="Windows-2022Server"))
    openhands = evaluate_observations(_obs(
        job="openhands",
        openhands={"skipped": False, "executed": True, "created_files": ["NOTES.md"], "mode": "local"},
    ))
    ollama = evaluate_observations(_obs(
        job="ollama",
        ollama={"reachable": True, "model_present": True, "inference_ok": True, "text": "ready"},
    ))
    result = aggregate({
        "unified": {"capabilities": [c.to_dict() for c in unified]},
        "windows": {"capabilities": [c.to_dict() for c in windows]},
        "openhands": {"capabilities": [c.to_dict() for c in openhands]},
        "ollama": {"capabilities": [c.to_dict() for c in ollama]},
    })
    assert result["accepted"] is True, result["missing"]
    assert exit_code(result) == 0


def test_a_real_failure_in_one_job_is_not_overridden_by_another_jobs_pass():
    failing = evaluate_observations(_obs(job="windows", platform="Windows-2022Server",
                                         provider_answered=None))
    passing = evaluate_observations(_obs(job="unified"))
    result = aggregate({
        "windows": {"capabilities": [c.to_dict() for c in failing]},
        "unified": {"capabilities": [c.to_dict() for c in passing]},
    })
    assert result["accepted"] is False
    assert result["capabilities"]["model_gateway"]["status"] == Status.FAIL.value
    assert result["capabilities"]["model_gateway"]["job"] == "windows"


def test_ollama_requires_inference_not_just_a_health_check():
    health_only = evaluate_observations(_obs(
        job="ollama", ollama={"reachable": True, "model_present": True, "inference_ok": False,
                              "detail": "model present but no answer"}))
    assert _statuses(health_only)["ollama_inference"] is Status.FAIL
    inferred = evaluate_observations(_obs(
        job="ollama", ollama={"reachable": True, "model_present": True, "inference_ok": True}))
    assert _statuses(inferred)["ollama_inference"] is Status.PASS


def test_openhands_requires_a_created_artifact_not_just_an_installed_package():
    installed_only = evaluate_observations(_obs(
        job="openhands", openhands={"skipped": False, "executed": True, "created_files": []}))
    assert _statuses(installed_only)["openhands"] is Status.FAIL
    ran = evaluate_observations(_obs(
        job="openhands", openhands={"skipped": False, "executed": True, "created_files": ["NOTES.md"]}))
    assert _statuses(ran)["openhands"] is Status.PASS


def test_every_required_capability_has_a_spec():
    for name in REQUIRED:
        assert name in SPECS
        assert SPECS[name].required is True
    assert SPECS["cloud_provider"].required is False


def test_cli_gate_exits_non_zero_on_a_doctored_report(tmp_path, capsys):
    from sovereign_twin.cli import main

    report = {"capabilities": [
        {"name": "model_gateway", "status": "FAIL", "detail": "provider unavailable", "job": "unified"},
        {"name": "single_runtime", "status": "PASS", "detail": "ok", "job": "unified"},
    ]}
    path = tmp_path / "acceptance.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    code = main(["gate", "--report", f"unified={path}", "--require", "model_gateway,single_runtime"])
    assert code == 3
    captured = capsys.readouterr().out
    assert '"accepted": false' in captured.replace("False", "false").lower()


def test_cli_gate_exits_zero_when_every_required_capability_passes(tmp_path):
    from sovereign_twin.cli import main

    report = {"capabilities": [
        {"name": "model_gateway", "status": "PASS", "detail": "ok", "job": "unified"},
        {"name": "single_runtime", "status": "PASS", "detail": "ok", "job": "unified"},
    ]}
    path = tmp_path / "acceptance.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    assert main(["gate", "--report", f"unified={path}", "--require", "model_gateway,single_runtime"]) == 0
