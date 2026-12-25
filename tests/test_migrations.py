"""Schema migrations: forward, backward on a copy, and version bookkeeping."""

from __future__ import annotations

import sqlite3

import pytest

from st.errors import MigrationError
from st.store.events import EventLedger
from st.store.migrations import MIGRATIONS, checksum
from st.store.sqlite_db import Database
from st.contracts.identity import ActorIdentity
from st.ids import new_id

ACTOR = ActorIdentity.kernel("tests")


def test_fresh_database_migrates_to_the_latest_version(bare_db) -> None:
    assert bare_db.current_version() == MIGRATIONS[-1].version
    tables = {
        row["name"]
        for row in bare_db.query_all("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert {"projects", "tasks", "events", "operations", "operation_attempts", "receipts",
            "approvals", "integrity_checkpoints", "schema_migrations"} <= tables


def test_migrate_is_idempotent(bare_db) -> None:
    report = bare_db.migrate()
    assert report.applied == ()
    assert report.current_version == MIGRATIONS[-1].version


def test_checksums_are_recorded(bare_db) -> None:
    rows = bare_db.query_all("SELECT version, name, checksum FROM schema_migrations ORDER BY version")
    assert rows
    assert rows[0]["checksum"] == checksum(MIGRATIONS[0])
    assert rows[0]["checksum"].startswith("sha256:")


def test_rollback_drops_the_schema(bare_db) -> None:
    report = bare_db.rollback_to(0)
    assert report.reverted == (1,)
    assert bare_db.current_version() == 0
    with pytest.raises(sqlite3.OperationalError):
        bare_db.query_one("SELECT COUNT(*) FROM events")


def test_rollback_then_forward_again_works(bare_db) -> None:
    bare_db.rollback_to(0)
    report = bare_db.migrate()
    assert report.applied == (1,)
    ledger = EventLedger(bare_db)
    event = ledger.append(
        event_type="task.created",
        actor=ACTOR,
        project_id=new_id("prj"),
        correlation_id=new_id("cor"),
        payload={"note": "after re-migrating"},
    )
    assert event.sequence == 1


def test_migration_runs_backward_on_a_copy_only(kernel, tmp_path) -> None:
    project_id = kernel.system_project.project_id
    for index in range(3):
        kernel.ledger.append(
            event_type="task.created",
            actor=ACTOR,
            project_id=project_id,
            correlation_id=new_id("cor"),
            payload={"index": index},
        )
    original_count = kernel.ledger.count()

    copy_path = kernel.db.backup_to(tmp_path / "copy.db")
    copy = Database(copy_path)
    try:
        copy.rollback_to(0)
        assert copy.current_version() == 0
        copy.migrate()
        assert copy.current_version() == MIGRATIONS[-1].version
    finally:
        copy.close()

    # The original is untouched by what happened to the copy.
    assert kernel.ledger.count() == original_count
    assert kernel.db.current_version() == MIGRATIONS[-1].version
    assert kernel.ledger.verify_chain().ok


def test_a_newer_database_is_refused(bare_db) -> None:
    bare_db.execute(
        "INSERT INTO schema_migrations (version, name, checksum, applied_at) VALUES (?,?,?,?)",
        (99, "from-the-future", "sha256:" + "0" * 64, "2026-01-01T00:00:00+00:00"),
    )
    with pytest.raises(MigrationError):
        bare_db.migrate()
