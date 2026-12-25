"""Replay: the event log must reconstruct the task exactly."""

from __future__ import annotations

import pytest

from st.contracts.enums import TaskStatus
from st.errors import ContractViolation, StoreError


def build_history(kernel, project) -> str:
    task = kernel.create_task(project_id=project.project_id, goal="replay me")
    kernel.transition_task(task.task_id, TaskStatus.RUNNING, reason="start")
    kernel.tasks.mark_tainted(task.task_id, ["browser_content"], actor=kernel.owner)
    kernel.tasks.record_artifact(task.task_id, "artifacts/report.md", actor=kernel.owner)
    kernel.transition_task(task.task_id, TaskStatus.DONE, reason="finished")
    return task.task_id


def test_replay_reconstructs_the_task_exactly(kernel, project) -> None:
    task_id = build_history(kernel, project)
    assert kernel.tasks.assert_replay_matches(task_id)
    replayed = kernel.tasks.replay(task_id)
    assert replayed.status is TaskStatus.DONE
    assert replayed.tainted
    assert replayed.artifacts == ("artifacts/report.md",)


def test_a_drifted_projection_is_detected(kernel, project) -> None:
    task_id = build_history(kernel, project)
    state = kernel.db.query_one("SELECT state FROM tasks WHERE task_id = ?", (task_id,))["state"]
    kernel.db.execute(
        "UPDATE tasks SET state = ? WHERE task_id = ?",
        (state.replace('"status":"done"', '"status":"failed"'), task_id),
    )
    assert not kernel.tasks.assert_replay_matches(task_id)


def test_replay_uses_the_events_not_the_row(kernel, project) -> None:
    task_id = build_history(kernel, project)
    kernel.db.execute(
        "UPDATE tasks SET state = ? WHERE task_id = ?",
        ('{"task_id": "broken"}', task_id),
    )
    replayed = kernel.tasks.replay(task_id)
    assert replayed.status is TaskStatus.DONE
    assert replayed.task_id == task_id


def test_inconsistent_transition_history_is_refused(kernel, project) -> None:
    task_id = build_history(kernel, project)
    kernel.db.execute("DROP TRIGGER events_no_update")
    row = kernel.db.query_one(
        "SELECT seq, payload FROM events WHERE task_id = ? AND event_type = 'task.transitioned' "
        "ORDER BY seq ASC LIMIT 1",
        (task_id,),
    )
    payload = row["payload"].replace('"from":"queued"', '"from":"done"')
    kernel.db.execute("UPDATE events SET payload = ? WHERE seq = ?", (payload, row["seq"]))
    with pytest.raises((ContractViolation, ValueError)):
        kernel.tasks.replay(task_id)


def test_replay_of_an_unknown_task_fails_loudly(kernel) -> None:
    with pytest.raises(StoreError):
        kernel.tasks.replay("tsk_" + "0" * 26)
