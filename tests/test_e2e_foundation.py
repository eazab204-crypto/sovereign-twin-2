"""End-to-end: the acceptance scenario from the brief, in one test.

The scenario is implemented once, in :mod:`st.runtime.demo`, so that the report,
the demo command and this test all describe the same run.
"""

from __future__ import annotations

import pytest

from st.runtime.demo import run_scenario


@pytest.fixture(scope="module")
def evidence(tmp_path_factory):
    db_path = tmp_path_factory.mktemp("e2e") / "state" / "st.db"
    return run_scenario(db_path)


def test_scenario_initialises_a_project_and_task(evidence) -> None:
    assert evidence["project_id"].startswith("prj_")
    assert evidence["task_id"].startswith("tsk_")


def test_lifecycle_events_are_recorded(evidence) -> None:
    steps = {step["step"]: step for step in evidence["steps"]}
    assert steps["project and task created"]["status"] == "queued"
    assert evidence["final_task_status"] == "done"
    assert evidence["replay_matches_projection"] is True


def test_operation_runs_and_a_retry_is_deduplicated(evidence) -> None:
    steps = {step["step"]: step for step in evidence["steps"]}
    assert steps["logical operation executed"]["status"] == "ok"
    retry = steps["same operation retried"]
    assert retry["deduplicated"] is True
    assert retry["key_stable"] is True


def test_untrusted_input_blocks_a_spend_until_the_owner_approves(evidence) -> None:
    steps = {step["step"]: step for step in evidence["steps"]}
    assert steps["spend tool attempted with untrusted input"]["approval_required"] is True
    assert steps["spend tool after approval"]["status"] == "ok"


def test_an_interrupted_operation_is_reconciled_without_double_execution(evidence) -> None:
    steps = {step["step"]: step for step in evidence["steps"]}
    verified = steps["child process killed mid-operation (verified)"]
    blind = steps["child process killed mid-operation (blind)"]
    assert verified["exit_code"] == 9
    assert blind["exit_code"] == 9
    assert verified["side_effects_on_disk"] == 1
    assert blind["side_effects_on_disk"] == 1

    restart = steps["restart and reconcile"]
    assert restart["scanned"] == 2
    assert len(restart["reconciled_succeeded"]) == 1
    assert len(restart["manual_review"]) == 1
    assert restart["side_effects_verifiable_tool"] == 1
    assert restart["side_effects_blind_tool"] == 1, "the unverifiable transfer was never repeated"


def test_the_chain_verifies_before_tampering(evidence) -> None:
    assert evidence["integrity"]["ok"] is True
    assert evidence["integrity"]["checked"] == evidence["integrity"]["head_seq"]


def test_a_receipt_is_produced_and_verifies(evidence) -> None:
    receipt = evidence["receipt"]
    assert receipt["digest_verifies"] is True
    assert receipt["chain_ok"] is True
    assert receipt["operations"] >= 2


def test_tampering_is_detected_at_the_first_divergence(evidence) -> None:
    tampering = evidence["tampering"]
    assert tampering["detected"] is True
    assert tampering["first_divergence_seq"] == tampering["tampered_seq"]
    assert "modified" in tampering["reasons"]
    assert tampering["checkpoint_still_matches"] is False


def test_the_manual_review_queue_is_visible(evidence) -> None:
    assert evidence["review_queue"] == ["demo.transfer_blind"]
