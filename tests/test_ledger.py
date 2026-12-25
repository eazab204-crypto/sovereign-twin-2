from __future__ import annotations

import pytest

from sovereign_twin.errors import IntegrityError_
from sovereign_twin.execution.receipts import ReceiptService
from sovereign_twin.ledger import GENESIS, EventLedger


def test_append_chains_events(runtime):
    first = runtime.ledger.append("test.one", payload={"a": 1})
    second = runtime.ledger.append("test.two", payload={"b": 2})
    assert first.seq == 1
    assert second.prev_hash == first.hash
    assert runtime.ledger.verify()["ok"] is True


def test_payload_tampering_is_detected(runtime):
    runtime.ledger.append("test.one", payload={"amount": 10})
    runtime.ledger.append("test.two", payload={"amount": 20})
    runtime.db.execute("UPDATE events SET payload = ? WHERE seq = 1", ('{"amount": 999}',))
    report = runtime.ledger.verify()
    assert report["ok"] is False
    assert report["reason"] == "payload or metadata modified"
    assert report["seq"] == 1


def test_deleting_an_event_breaks_the_sequence(runtime):
    for index in range(3):
        runtime.ledger.append("test.event", payload={"i": index})
    runtime.db.execute("DELETE FROM events WHERE seq = 2")
    report = runtime.ledger.verify()
    assert report["ok"] is False
    assert report["reason"] == "sequence gap"


def test_receipt_binds_the_chain_head(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="receipt test")
    runtime.ledger.append("test.one", task_id=task.task_id, payload={})
    receipt = runtime.receipts.issue(task_id=task.task_id)
    assert runtime.receipts.verify(receipt["receipt_id"])["ok"] is True
    runtime.ledger.append("test.two", task_id=task.task_id, payload={})
    # Later events do not invalidate an earlier receipt.
    assert runtime.receipts.verify(receipt["receipt_id"])["ok"] is True
    # Editing history does.
    runtime.db.execute("UPDATE events SET payload = '{\"x\":1}' WHERE seq = 1")
    assert runtime.receipts.verify(receipt["receipt_id"])["ok"] is False


def test_genesis_head_on_empty_ledger(runtime):
    assert runtime.ledger.head() == (0, GENESIS)
    assert runtime.ledger.verify() == {"ok": True, "checked": 0, "head": GENESIS, "events": 0}
