"""The release gate's host integration: is this artifact evidence for this commit?

The gate decides whether a capability passed. These tests are about the step before
that: an artifact downloaded from a workflow run is only evidence if it belongs to
the commit being released. Everything here runs the real collector and the real
gate against real files; the workflow file itself is only checked statically, and
the tests that do that say so.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sovereign_twin.acceptance import evidence
from sovereign_twin.acceptance.gate import Status, aggregate, evaluate_observations

SHA = "1dbd440524c177a9472fcdd1d791a08289736fdc"
OTHER = "9750bb1b76985a73b5af331fd829676e2af02e07"


def _host_report(*, commit: str = SHA, status: str = "PASS", executed: int = 29,
                 skipped: int = 4, failures: int = 0) -> dict:
    return {
        "job": "host",
        "commit": commit,
        "capabilities": [{
            "name": "windows_host_agent",
            "status": status,
            "detail": f"{executed} native tests executed and passed, {skipped} skipped",
            "job": "host",
            "required": True,
            "group": "platform",
            "counts": {"tests": executed + skipped, "executed": executed,
                       "failures": failures, "errors": 0, "skipped": skipped},
        }],
    }


def _artifact(tmp_path: Path, report: dict | str) -> Path:
    directory = tmp_path / "host"
    directory.mkdir(exist_ok=True)
    text = report if isinstance(report, str) else json.dumps(report)
    (directory / evidence.REPORT_NAME).write_text(text, encoding="utf-8")
    return directory


def _core_reports() -> dict:
    """A release whose Phase 0 capabilities all pass, with no host evidence."""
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
        "ledger_ok": True,
        "receipts_ok": True,
        "task_status": "done",
        "recovery": {"resolutions": [{"recovery_id": "rec_1"}], "duplicate": False},
        "ollama": {},
        "openhands": {"skipped": True, "reason": "not installed"},
    }
    jobs = {
        "unified": evaluate_observations(dict(base)),
        "windows": evaluate_observations({**base, "job": "windows", "platform": "Windows-2022Server"}),
        "openhands": evaluate_observations({**base, "job": "openhands",
                                            "openhands": {"skipped": False, "executed": True,
                                                          "created_files": ["NOTES.md"]}}),
        "ollama": evaluate_observations({**base, "job": "ollama",
                                         "ollama": {"reachable": True, "model_present": True,
                                                    "inference_ok": True}}),
    }
    return {job: {"capabilities": [c.to_dict() for c in caps]} for job, caps in jobs.items()}


# -- the artifact must belong to the commit ---------------------------------

def test_a_matching_artifact_is_accepted(tmp_path):
    directory = _artifact(tmp_path, _host_report())
    report = evidence.validate_host_evidence(sha=SHA, artifact_dir=directory,
                                             run_sha=SHA, run_id="123")
    assert report["capabilities"][0]["name"] == "windows_host_agent"
    assert report["evidence"]["workflow_run_id"] == "123"


def test_a_missing_artifact_directory_is_refused(tmp_path):
    with pytest.raises(evidence.EvidenceError, match="no artifact directory"):
        evidence.validate_host_evidence(sha=SHA, artifact_dir=tmp_path / "absent")


def test_a_missing_report_file_is_refused(tmp_path):
    empty = tmp_path / "host"
    empty.mkdir()
    with pytest.raises(evidence.EvidenceError, match="no host-acceptance.json"):
        evidence.validate_host_evidence(sha=SHA, artifact_dir=empty)


def test_a_malformed_report_is_refused(tmp_path):
    directory = _artifact(tmp_path, "{not json")
    with pytest.raises(evidence.EvidenceError, match="not valid JSON"):
        evidence.validate_host_evidence(sha=SHA, artifact_dir=directory)


def test_a_report_for_another_commit_is_refused_and_says_both_shas(tmp_path):
    directory = _artifact(tmp_path, _host_report(commit=OTHER))
    with pytest.raises(evidence.EvidenceError) as excinfo:
        evidence.validate_host_evidence(sha=SHA, artifact_dir=directory)
    assert OTHER in str(excinfo.value) and SHA in str(excinfo.value)


def test_a_report_without_a_commit_is_refused(tmp_path):
    report = _host_report()
    del report["commit"]
    directory = _artifact(tmp_path, report)
    with pytest.raises(evidence.EvidenceError, match="does not say which commit"):
        evidence.validate_host_evidence(sha=SHA, artifact_dir=directory)


def test_a_run_on_another_commit_is_refused(tmp_path):
    directory = _artifact(tmp_path, _host_report())
    with pytest.raises(evidence.EvidenceError, match="the workflow run ran on"):
        evidence.validate_host_evidence(sha=SHA, artifact_dir=directory, run_sha=OTHER)


def test_a_report_without_the_host_capability_is_refused(tmp_path):
    report = {"commit": SHA, "capabilities": [{"name": "windows_compatibility", "status": "PASS"}]}
    directory = _artifact(tmp_path, report)
    with pytest.raises(evidence.EvidenceError, match="has no 'windows_host_agent'"):
        evidence.validate_host_evidence(sha=SHA, artifact_dir=directory)


def test_a_candidate_sha_that_is_not_a_commit_id_is_refused(tmp_path):
    directory = _artifact(tmp_path, _host_report())
    with pytest.raises(evidence.EvidenceError, match="not a full 40-character"):
        evidence.validate_host_evidence(sha="1dbd440", artifact_dir=directory)


def test_the_cli_writes_the_report_and_exits_zero(tmp_path, capsys):
    directory = _artifact(tmp_path, _host_report())
    out = tmp_path / "validated.json"
    code = evidence.main(["--sha", SHA, "--run-sha", SHA, "--run-id", "9",
                          "--artifact-dir", str(directory), "--out", str(out)])
    assert code == 0
    assert json.loads(out.read_text(encoding="utf-8"))["commit"] == SHA


def test_the_cli_exits_three_and_writes_nothing_on_a_stale_artifact(tmp_path, capsys):
    directory = _artifact(tmp_path, _host_report(commit=OTHER))
    out = tmp_path / "validated.json"
    code = evidence.main(["--sha", SHA, "--artifact-dir", str(directory), "--out", str(out)])
    assert code == 3
    assert not out.exists()
    assert "evidence rejected" in capsys.readouterr().err


# -- the collector and the gate together ------------------------------------

def _accepted(tmp_path, report: dict | None, *, targeted: bool) -> dict:
    reports = _core_reports()
    if report is not None:
        directory = _artifact(tmp_path, report)
        validated = evidence.validate_host_evidence(sha=SHA, artifact_dir=directory)
        reports["host"] = validated
    return aggregate(reports, targeted=("windows_host_agent",) if targeted else ())


def test_a_targeted_release_with_matching_evidence_is_accepted(tmp_path):
    result = _accepted(tmp_path, _host_report(), targeted=True)
    assert result["accepted"] is True, result["missing"]


def test_a_targeted_release_with_no_host_evidence_is_refused(tmp_path):
    result = _accepted(tmp_path, None, targeted=True)
    assert result["accepted"] is False
    assert result["missing"] == ["windows_host_agent"]


def test_a_targeted_release_whose_host_report_failed_is_refused(tmp_path):
    result = _accepted(tmp_path, _host_report(status="FAIL", failures=4), targeted=True)
    assert result["accepted"] is False
    assert result["missing"] == ["windows_host_agent"]


def test_a_targeted_release_whose_native_tests_never_ran_is_refused(tmp_path):
    result = _accepted(tmp_path, _host_report(executed=0, skipped=33), targeted=True)
    assert result["accepted"] is False, "a PASS with nothing executed was accepted"
    assert result["capabilities"]["windows_host_agent"]["status"] == Status.PASS.value


def test_a_release_that_does_not_target_the_host_is_accepted_without_it(tmp_path):
    result = _accepted(tmp_path, None, targeted=False)
    assert result["accepted"] is True, result["missing"]
    assert "windows_host_agent" not in result["required"]


def test_a_windows_release_without_the_host_target_is_accepted_without_it(tmp_path):
    reports = _core_reports()
    result = aggregate(reports, targeted=())
    assert result["accepted"] is True
    assert result["capabilities"]["windows_host_agent"]["status"] == Status.INCOMPLETE.value


# -- the workflow file, checked statically (not an end-to-end run) -----------

def _release_gate_workflow() -> dict:
    yaml = pytest.importorskip("yaml")
    path = Path(__file__).resolve().parents[1] / ".github/workflows/release-gate.yml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_statically_the_gate_targets_the_host_only_when_the_release_does():
    workflow = _release_gate_workflow()
    aggregate_job = workflow["jobs"]["aggregate"]
    assert "TARGET_HOST_AGENT" in aggregate_job["env"]
    steps = {step.get("name", ""): step for step in aggregate_job["steps"]}
    host_step = steps["Wait for the host job of this commit, and validate its evidence"]
    assert host_step["if"] == "env.TARGET_HOST_AGENT == 'true'"
    aggregate_step = steps["Aggregate release decision"]
    script = aggregate_step["run"]
    assert "--target windows_host_agent" in script
    assert 'if [ "${TARGET_HOST_AGENT}" = "true" ]' in script
    assert "phase1-windows-host" in host_step["run"]
    assert "sovereign_twin.acceptance.evidence" in host_step["run"]


def test_statically_the_gate_job_cannot_write_to_the_repository():
    workflow = _release_gate_workflow()
    permissions = workflow["jobs"]["aggregate"]["permissions"]
    assert permissions == {"actions": "read", "contents": "read"}
    assert "pull_request_target" not in json.dumps(workflow)
