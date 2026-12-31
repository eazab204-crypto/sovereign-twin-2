from __future__ import annotations

import pytest

from sovereign_twin.errors import SovereignError
from sovereign_twin.migrations import migrate, status
from sovereign_twin.store import Database


def test_task_lifecycle_and_illegal_transitions(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    runtime.tasks.transition(task.task_id, "running", "start")
    runtime.tasks.transition(task.task_id, "done", "finish")
    with pytest.raises(SovereignError):
        runtime.tasks.transition(task.task_id, "running", "restart")
    history = runtime.tasks.history(task.task_id)
    assert [h["to"] for h in history] == ["queued", "running", "done"]


def test_taint_is_sticky(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    runtime.tasks.taint(task.task_id, "tool:browser.extract")
    runtime.tasks.taint(task.task_id, "tool:browser.extract")
    reloaded = runtime.tasks.get(task.task_id)
    assert reloaded.tainted is True
    assert reloaded.taint_source == "tool:browser.extract"
    assert len([e for e in runtime.ledger.events(task_id=task.task_id) if e.type == "task.tainted"]) == 1


def test_unknown_project_is_refused(runtime):
    with pytest.raises(SovereignError):
        runtime.tasks.create(project_id="prj_missing", goal="g")


def test_migrations_apply_once_and_detect_edits(tmp_path):
    db = Database(tmp_path / "m.db")
    try:
        applied = migrate(db, now="2026-01-01T00:00:00.000000Z")
        assert applied == ["0001_initial", "0002_workspaces"]
        assert migrate(db, now="2026-01-01T00:00:00.000000Z") == []
        rows = status(db)
        assert rows[0]["applied"] is True
        db.execute("UPDATE schema_migrations SET checksum = 'tampered' WHERE version = '0001_initial'")
        with pytest.raises(RuntimeError):
            migrate(db, now="2026-01-01T00:00:00.000000Z")
    finally:
        db.close()


def test_database_backup_produces_a_readable_copy(runtime, project, tmp_path):
    runtime.tasks.create(project_id=project["project_id"], goal="g")
    target = runtime.db.backup_to(tmp_path / "backup.db")
    copy = Database(target)
    try:
        assert copy.scalar("SELECT COUNT(*) FROM tasks") == 1
        assert copy.integrity_check() == "ok"
    finally:
        copy.close()


def test_artifacts_are_content_addressed_and_verified(runtime):
    artifact = runtime.artifacts.write(name="note.txt", data=b"hello")
    assert artifact.sha256 == "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    assert runtime.artifacts.verify(artifact.artifact_id)["ok"] is True
    from pathlib import Path
    Path(artifact.path).write_bytes(b"tampered")
    assert runtime.artifacts.verify(artifact.artifact_id)["ok"] is False
