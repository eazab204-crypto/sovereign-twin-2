"""Tampering detection, and the honest limit of a hash chain.

The last test in this file is the important one: a hash chain cannot stop an
attacker who owns the database from recomputing every hash. It is included so
that the limitation is measured rather than assumed, and so the checkpoint
mechanism has something to prove itself against.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from st.contracts.canonical import canonical_json, hash_document
from st.contracts.event import GENESIS_HASH
from st.contracts.identity import ActorIdentity
from st.ids import new_id

ACTOR = ActorIdentity.kernel("tests")


def seed(ledger, project_id, count: int = 6) -> str:
    for index in range(count):
        ledger.append(
            event_type="task.transitioned",
            actor=ACTOR,
            project_id=project_id,
            correlation_id=new_id("cor"),
            payload={"index": index},
        )
    return project_id


def drop_append_only_triggers(db) -> None:
    db.execute("DROP TRIGGER events_no_update")
    db.execute("DROP TRIGGER events_no_delete")


def test_update_is_refused_by_the_database(bare_ledger, bare_db, bare_project_id) -> None:
    seed(bare_ledger, bare_project_id)
    with pytest.raises(sqlite3.IntegrityError):
        bare_db.execute("UPDATE events SET payload = '{}' WHERE seq = 2")


def test_delete_is_refused_by_the_database(bare_ledger, bare_db, bare_project_id) -> None:
    seed(bare_ledger, bare_project_id)
    with pytest.raises(sqlite3.IntegrityError):
        bare_db.execute("DELETE FROM events WHERE seq = 2")


def test_modified_payload_is_detected_at_the_right_event(bare_ledger, bare_db, bare_project_id) -> None:
    seed(bare_ledger, bare_project_id)
    drop_append_only_triggers(bare_db)
    bare_db.execute(
        "UPDATE events SET payload = ? WHERE seq = 4", (canonical_json({"index": 999}),)
    )
    verification = bare_ledger.verify_chain()
    assert not verification.ok
    assert verification.first_divergence_seq == 4
    assert any(
        failure.reason == "modified" and failure.seq == 4 for failure in verification.failures
    )


def test_deleted_event_is_detected(bare_ledger, bare_db, bare_project_id) -> None:
    seed(bare_ledger, bare_project_id)
    drop_append_only_triggers(bare_db)
    bare_db.execute("DELETE FROM events WHERE seq = 3")
    verification = bare_ledger.verify_chain()
    assert not verification.ok
    assert any(failure.reason == "missing" for failure in verification.failures)


def test_reordered_events_are_detected(bare_ledger, bare_db, bare_project_id) -> None:
    seed(bare_ledger, bare_project_id)
    drop_append_only_triggers(bare_db)
    bare_db.execute("UPDATE events SET seq = -1 WHERE seq = 3")
    bare_db.execute("UPDATE events SET seq = 3 WHERE seq = 4")
    bare_db.execute("UPDATE events SET seq = 4 WHERE seq = -1")
    verification = bare_ledger.verify_chain()
    assert not verification.ok
    reasons = {failure.reason for failure in verification.failures}
    assert reasons & {"reordered", "broken_link"}


def test_rewritten_chain_passes_hash_verification(kernel) -> None:
    """A documented limitation, measured rather than assumed."""

    project_id = kernel.system_project.project_id
    for index in range(6):
        kernel.ledger.append(
            event_type="task.transitioned",
            actor=ACTOR,
            project_id=project_id,
            correlation_id=new_id("cor"),
            payload={"index": index},
        )
    checkpoint = kernel.create_checkpoint()
    drop_append_only_triggers(kernel.db)

    for row in kernel.db.query_all("SELECT seq FROM events ORDER BY seq ASC"):
        envelope = kernel.ledger.get(int(row["seq"]))
        body = envelope.model_dump(mode="json", exclude={"hash"})
        body["payload"] = {"index": "rewritten"}
        new_hash = hash_document(body)
        kernel.db.execute(
            "UPDATE events SET payload = ?, prev_hash = ?, hash = ? WHERE seq = ?",
            (
                canonical_json(body["payload"]),
                body["prev_hash"],
                new_hash,
                envelope.sequence,
            ),
        )
        # re-link the following event the way an attacker with the database would
        next_row = kernel.db.query_one(
            "SELECT seq FROM events WHERE seq > ? ORDER BY seq ASC LIMIT 1",
            (envelope.sequence,),
        )
        if next_row is not None:
            kernel.db.execute(
                "UPDATE events SET prev_hash = ? WHERE seq = ?", (new_hash, next_row["seq"])
            )

    verification = kernel.ledger.verify_chain()
    assert verification.ok, "a consistent rewrite is invisible to the chain alone"
    assert kernel.checkpoints.verify(checkpoint)["ok"] is False, (
        "the checkpoint is what catches a full rewrite"
    )
