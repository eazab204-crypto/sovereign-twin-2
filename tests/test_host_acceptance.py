"""T10: the host capability refuses a run where the native tests did not run.

The Phase 0 gate cannot learn a new capability name without an edit A17 forbids,
so the host produces its own gate-shaped report. These tests pin the one rule
that matters: skipped is not passed.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sovereign_twin.host import acceptance


def write_report(tmp_path: Path, *, tests: int, failures: int = 0, errors: int = 0,
                 skipped: int = 0) -> Path:
    path = tmp_path / "native.xml"
    path.write_text(
        f'<?xml version="1.0"?><testsuites><testsuite name="native" tests="{tests}" '
        f'failures="{failures}" errors="{errors}" skipped="{skipped}">'
        + "".join(f'<testcase name="test_{index}"/>' for index in range(tests))
        + "</testsuite></testsuites>",
        encoding="utf-8",
    )
    return path


def test_a_green_native_run_passes(tmp_path, capsys):
    report = write_report(tmp_path, tests=18, skipped=2)
    code = acceptance.main(["--junit", str(report)])
    payload = json.loads(capsys.readouterr().out)
    capability = payload["capabilities"][0]
    assert code == 0
    assert capability["status"] == "PASS"
    assert capability["counts"]["executed"] == 16


def test_a_run_where_everything_was_skipped_fails(tmp_path, capsys):
    report = write_report(tmp_path, tests=18, skipped=18)
    code = acceptance.main(["--junit", str(report)])
    payload = json.loads(capsys.readouterr().out)
    assert code == 3
    assert payload["capabilities"][0]["status"] == "FAIL"
    assert "skipped" in payload["capabilities"][0]["detail"]


def test_a_run_with_no_tests_fails(tmp_path, capsys):
    report = write_report(tmp_path, tests=0)
    code = acceptance.main(["--junit", str(report)])
    payload = json.loads(capsys.readouterr().out)
    assert code == 3
    assert "nothing was proven" in payload["capabilities"][0]["detail"]


def test_a_failure_fails_the_capability(tmp_path, capsys):
    report = write_report(tmp_path, tests=5, failures=1)
    code = acceptance.main(["--junit", str(report)])
    payload = json.loads(capsys.readouterr().out)
    assert code == 3
    assert payload["capabilities"][0]["status"] == "FAIL"


def test_the_report_can_be_written_to_a_file(tmp_path, capsys):
    report = write_report(tmp_path, tests=3)
    out = tmp_path / "host.json"
    assert acceptance.main(["--junit", str(report), "--out", str(out), "--commit", "abc123"]) == 0
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["commit"] == "abc123"
    assert written["capabilities"][0]["name"] == acceptance.CAPABILITY


# -- posture: the integrity level a run was collected from

def test_a_medium_host_can_establish_the_integrity_boundary(tmp_path):
    report = write_report(tmp_path, tests=4)
    payload = acceptance.capability(acceptance.summarise_junit(report),
                                    host_integrity="medium")
    posture = payload["capabilities"][0]["posture"]
    assert posture["host_integrity"] == "medium"
    assert posture["establishes_integrity_boundary"] is True


def test_an_elevated_host_is_recorded_and_cannot_establish_the_boundary(tmp_path):
    report = write_report(tmp_path, tests=4)
    payload = acceptance.capability(acceptance.summarise_junit(report),
                                    host_integrity="high")
    capability = payload["capabilities"][0]
    # The tests did pass, and the report says so. The boundary is a separate claim.
    assert capability["status"] == "PASS"
    assert capability["posture"]["establishes_integrity_boundary"] is False
    assert "high" in capability["posture"]["detail"]
    assert "design forbids" in capability["posture"]["detail"]


def test_an_owner_machine_claim_is_refused_from_an_elevated_host(tmp_path):
    report = write_report(tmp_path, tests=29, skipped=4)
    payload = acceptance.capability(acceptance.summarise_junit(report),
                                    host_integrity="high", claim="owner_machine")
    capability = payload["capabilities"][0]
    assert capability["status"] == "FAIL"
    assert "owner-machine" in capability["detail"]
    assert "refused" in capability["detail"]


def test_an_owner_machine_claim_passes_from_a_medium_host(tmp_path):
    report = write_report(tmp_path, tests=29, skipped=4)
    payload = acceptance.capability(acceptance.summarise_junit(report),
                                    host_integrity="medium", claim="owner_machine")
    capability = payload["capabilities"][0]
    assert capability["status"] == "PASS"
    assert capability["posture"]["establishes_integrity_boundary"] is True


def test_an_unreadable_integrity_level_cannot_establish_the_boundary(tmp_path):
    report = write_report(tmp_path, tests=4)
    payload = acceptance.capability(acceptance.summarise_junit(report),
                                    host_integrity="unknown")
    posture = payload["capabilities"][0]["posture"]
    assert posture["establishes_integrity_boundary"] is False
    assert "could not be read" in posture["detail"]


def test_the_cli_reads_the_hosts_own_integrity_and_refuses_the_claim(tmp_path, capsys,
                                                                    monkeypatch):
    from sovereign_twin.host import integrity

    monkeypatch.setattr(integrity, "own_level", lambda: "high")
    report = write_report(tmp_path, tests=29, skipped=4)
    code = acceptance.main(["--junit", str(report), "--claim-owner-machine"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 3
    assert payload["capabilities"][0]["posture"]["host_integrity"] == "high"
    assert payload["capabilities"][0]["status"] == "FAIL"


def test_the_capability_is_marked_required(tmp_path, capsys):
    report = write_report(tmp_path, tests=2)
    acceptance.main(["--junit", str(report)])
    payload = json.loads(capsys.readouterr().out)
    assert payload["capabilities"][0]["required"] is True


# -- the gate can resolve the host capability (owner-authorized A17 exception)

def test_the_gate_knows_the_host_capability():
    from sovereign_twin.acceptance.gate import SPECS

    spec = SPECS["windows_host_agent"]
    assert spec.group == "platform"
    # Optional until the native suite is stable, as the Phase 1 plan requires.
    assert spec.required is False
    assert "windows_host_agent" not in __import__(
        "sovereign_twin.acceptance.gate", fromlist=["REQUIRED"]).REQUIRED


def test_a_host_report_is_resolved_by_the_gate(tmp_path, capsys):
    from sovereign_twin.acceptance.gate import aggregate

    report = write_report(tmp_path, tests=4)
    payload = acceptance.capability(acceptance.summarise_junit(report))
    result = aggregate({"host": payload})
    capability = result["capabilities"]["windows_host_agent"]
    assert capability["status"] == "PASS"
    assert capability["job"] == "host"


def test_a_run_without_the_host_report_reports_it_incomplete(tmp_path, capsys):
    from sovereign_twin.acceptance.gate import aggregate

    report = write_report(tmp_path, tests=4)
    payload = acceptance.capability(acceptance.summarise_junit(report))
    result = aggregate({"phase0": {"job": "phase0", "capabilities": []}})
    capability = result["capabilities"]["windows_host_agent"]
    assert capability["status"] == "INCOMPLETE"
    assert capability["detail"] == "no job reported this capability"
