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


# -- the host capability is required when a release targets it, and only then

def _host_report(status: str, *, executed: int, failures: int = 0, errors: int = 0,
                 skipped: int = 0) -> dict:
    return {"capabilities": [{
        "name": "windows_host_agent",
        "status": status,
        "detail": f"{executed} native tests executed and passed, {skipped} skipped",
        "job": "host",
        "required": True,
        "group": "platform",
        "counts": {"tests": executed + skipped, "executed": executed, "failures": failures,
                   "errors": errors, "skipped": skipped},
    }]}


def _core_reports() -> dict:
    """A release whose Phase 0 capabilities all pass, and no host evidence at all."""
    jobs = {
        "unified": evaluate_observations(_obs(job="unified")),
        "windows": evaluate_observations(_obs(job="windows", platform="Windows-2022Server")),
        "openhands": evaluate_observations(_obs(
            job="openhands", openhands={"skipped": False, "executed": True,
                                        "created_files": ["NOTES.md"]})),
        "ollama": evaluate_observations(_obs(
            job="ollama", ollama={"reachable": True, "model_present": True, "inference_ok": True})),
    }
    return {job: {"capabilities": [c.to_dict() for c in caps]} for job, caps in jobs.items()}


def test_a_release_that_does_not_target_the_host_is_not_blocked_by_its_absence():
    result = aggregate(_core_reports())
    assert result["accepted"] is True, result["missing"]
    assert "windows_host_agent" not in result["required"]
    assert result["capabilities"]["windows_host_agent"]["status"] == Status.INCOMPLETE.value


def test_a_windows_release_that_enables_the_host_requires_host_evidence():
    result = aggregate(_core_reports(), targeted=("windows_host_agent",))
    assert result["accepted"] is False
    assert result["missing"] == ["windows_host_agent"]
    assert result["targeted"] == ["windows_host_agent"]
    assert exit_code(result) == 3


def test_a_host_failure_blocks_a_release_that_enables_the_host():
    reports = {**_core_reports(),
               "host": _host_report("FAIL", executed=25, failures=4, skipped=4)}
    result = aggregate(reports, targeted=("windows_host_agent",))
    assert result["accepted"] is False
    assert result["missing"] == ["windows_host_agent"]


def test_a_host_pass_with_nothing_executed_is_not_evidence():
    reports = {**_core_reports(), "host": _host_report("PASS", executed=0, skipped=33)}
    result = aggregate(reports, targeted=("windows_host_agent",))
    assert result["accepted"] is False, "a PASS with no executed test was accepted"
    assert result["missing"] == ["windows_host_agent"]


def test_a_host_pass_with_failures_in_its_counts_is_not_evidence():
    reports = {**_core_reports(),
               "host": _host_report("PASS", executed=29, failures=1, skipped=4)}
    result = aggregate(reports, targeted=("windows_host_agent",))
    assert result["accepted"] is False
    assert result["missing"] == ["windows_host_agent"]


def test_a_real_host_pass_satisfies_a_release_that_enables_the_host():
    reports = {**_core_reports(), "host": _host_report("PASS", executed=29, skipped=4)}
    result = aggregate(reports, targeted=("windows_host_agent",))
    assert result["accepted"] is True, result["missing"]
    assert result["capabilities"]["windows_host_agent"]["status"] == Status.PASS.value


def test_targeting_an_unknown_capability_is_ignored_rather_than_invented():
    result = aggregate(_core_reports(), targeted=("no_such_capability",))
    assert result["accepted"] is True, result["missing"]
    assert "no_such_capability" not in result["required"]


def test_targeted_capabilities_follows_whether_the_host_is_enabled():
    from sovereign_twin.acceptance.gate import targeted_capabilities

    assert targeted_capabilities(host_agent_enabled=True) == ("windows_host_agent",)
    assert targeted_capabilities() == ()


def test_the_cli_can_target_the_host_and_then_refuses_a_release_without_it(tmp_path, capsys):
    from sovereign_twin.cli import main

    path = tmp_path / "unified.json"
    path.write_text(json.dumps(_core_reports()["unified"]), encoding="utf-8")
    code = main(["gate", "--report", f"unified={path}",
                 "--require", "single_runtime", "--target", "windows_host_agent"])
    assert code == 3
    assert "windows_host_agent" in capsys.readouterr().out


def test_the_cli_without_the_target_does_not_block_on_the_host(tmp_path):
    from sovereign_twin.cli import main

    path = tmp_path / "unified.json"
    path.write_text(json.dumps(_core_reports()["unified"]), encoding="utf-8")
    assert main(["gate", "--report", f"unified={path}", "--require", "single_runtime"]) == 0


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
