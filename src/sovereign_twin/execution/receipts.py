"""Execution receipts.

A receipt is a signed-by-construction statement of what happened: which events
describe an operation, and the ledger head at the moment the receipt was made.
Verification re-reads the chain, so a receipt is evidence only while the chain
behind it still checks out.
"""

from __future__ import annotations

import json

from ..clock import iso
from ..ids import new_id, sha256_text
from ..ledger import EventLedger
from ..store import Database


class ReceiptService:
    def __init__(self, db: Database, ledger: EventLedger):
        self.db = db
        self.ledger = ledger

    def issue(self, *, task_id: str | None, operation_id: str | None = None) -> dict:
        events = self.ledger.events(task_id=task_id) if task_id else []
        first = events[0].seq if events else 0
        last = events[-1].seq if events else 0
        head_seq, head = self.ledger.head()
        payload = {
            "task_id": task_id,
            "operation_id": operation_id,
            "event_count": len(events),
            "event_ids": [e.event_id for e in events],
            "first_seq": first,
            "last_seq": last,
            "chain_head": head,
            "chain_length": head_seq,
            "event_types": sorted({e.type for e in events}),
        }
        receipt_id = new_id("rcp")
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO receipts (receipt_id, task_id, operation_id, first_seq, last_seq, chain_head, payload,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (receipt_id, task_id, operation_id, first, last, head,
                 json.dumps(payload, sort_keys=True), iso()),
            )
            self.ledger.append(
                "receipt.issued",
                task_id=task_id,
                payload={"receipt_id": receipt_id, "operation_id": operation_id,
                         "chain_head": head, "event_count": len(events)},
            )
        return {"receipt_id": receipt_id, **payload}

    def verify(self, receipt_id: str) -> dict:
        row = self.db.query_one("SELECT * FROM receipts WHERE receipt_id = ?", (receipt_id,))
        if row is None:
            return {"ok": False, "reason": "unknown receipt"}
        payload = json.loads(row["payload"])
        chain = self.ledger.verify()
        head_seq, head = self.ledger.head()
        current = head_seq >= payload["chain_length"] and head == payload["chain_head"]
        if payload["chain_length"] < head_seq:
            # Later events exist: the recorded head must still be present in the
            # chain at its recorded position.
            at_position = self.ledger.events(limit=1, since_seq=payload["chain_length"] - 1)
            current = bool(at_position) and at_position[0].hash == payload["chain_head"]
        return {
            "ok": bool(chain["ok"] and current),
            "receipt_id": receipt_id,
            "chain_ok": chain["ok"],
            "head_unchanged": current,
            "recorded_head": payload["chain_head"],
            "current_head": head,
            "event_count": payload["event_count"],
        }

    def for_task(self, task_id: str) -> list[dict]:
        return [
            {"receipt_id": r["receipt_id"], "first_seq": r["first_seq"], "last_seq": r["last_seq"],
             "chain_head": r["chain_head"], "created_at": r["created_at"]}
            for r in self.db.query("SELECT * FROM receipts WHERE task_id = ? ORDER BY created_at", (task_id,))
        ]
