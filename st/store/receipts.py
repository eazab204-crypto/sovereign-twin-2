"""Stored action receipts."""

from __future__ import annotations

from ..clock import Clock, SystemClock
from ..contracts.action import ActionReceipt
from ._rows import format_dt, load_json
from .sqlite_db import Database


class ReceiptStore:
    def __init__(self, db: Database, *, clock: Clock | None = None) -> None:
        self.db = db
        self.clock = clock or SystemClock()

    def save(self, receipt: ActionReceipt) -> ActionReceipt:
        self.db.execute(
            """
            INSERT INTO receipts (receipt_id, action_id, project_id, task_id, attempt_id,
                                  status, idempotency_key, body, created_at)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                receipt.receipt_id,
                receipt.action_id,
                receipt.project_id,
                receipt.task_id,
                receipt.attempt_id,
                receipt.status.value,
                receipt.idempotency_key,
                receipt.to_canonical_json(),
                format_dt(self.clock.now()),
            ),
        )
        return receipt

    def get(self, receipt_id: str) -> ActionReceipt:
        row = self.db.query_one("SELECT body FROM receipts WHERE receipt_id = ?", (receipt_id,))
        if row is None:
            raise KeyError(receipt_id)
        return ActionReceipt.model_validate(load_json(row["body"]))

    def for_task(self, task_id: str) -> tuple[ActionReceipt, ...]:
        rows = self.db.query_all(
            "SELECT body FROM receipts WHERE task_id = ? ORDER BY created_at ASC", (task_id,)
        )
        return tuple(ActionReceipt.model_validate(load_json(row["body"])) for row in rows)

    def find_by_key(self, idempotency_key: str) -> tuple[ActionReceipt, ...]:
        rows = self.db.query_all(
            "SELECT body FROM receipts WHERE idempotency_key = ? ORDER BY created_at ASC",
            (idempotency_key,),
        )
        return tuple(ActionReceipt.model_validate(load_json(row["body"])) for row in rows)
