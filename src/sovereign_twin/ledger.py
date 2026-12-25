"""Append-only, hash-chained audit ledger.

Design decisions that are deliberately ours, because no upstream provides them
as a drop-in for this shape of evidence:

* The chain covers `seq`, the event identity, its causation link and the exact
  payload bytes. Editing a payload, deleting an event or reordering two events
  all break the chain at the first divergence.
* `seq` is contiguous. A missing sequence number is itself evidence.
* Writing an event and the state change it describes happen in one transaction,
  so the ledger cannot claim something the database did not do.
* A receipt binds a range of events to the chain head at the time it was made.

LangGraph's checkpoints are not this. A checkpoint is engine state that is
supposed to be rewritten; the ledger is evidence that must not be.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Iterator

from .clock import iso
from .ids import canonical_json, new_id, sha256_text
from .store import Database

GENESIS = "0" * 64


@dataclass(frozen=True)
class Event:
    seq: int
    event_id: str
    ts: str
    task_id: str | None
    type: str
    actor: str
    causation_id: str | None
    payload: dict
    prev_hash: str
    hash: str

    def to_dict(self) -> dict:
        return {
            "seq": self.seq,
            "event_id": self.event_id,
            "ts": self.ts,
            "task_id": self.task_id,
            "type": self.type,
            "actor": self.actor,
            "causation_id": self.causation_id,
            "payload": self.payload,
            "prev_hash": self.prev_hash,
            "hash": self.hash,
        }


def _hash(prev_hash: str, seq: int, event_id: str, ts: str, task_id: str | None,
          type_: str, actor: str, causation_id: str | None, payload: dict) -> str:
    material = canonical_json({
        "seq": seq,
        "event_id": event_id,
        "ts": ts,
        "task_id": task_id,
        "type": type_,
        "actor": actor,
        "causation_id": causation_id,
        "payload": payload,
        "prev_hash": prev_hash,
    })
    return sha256_text(material)


class EventLedger:
    def __init__(self, db: Database):
        self.db = db

    def append(
        self,
        type: str,
        *,
        task_id: str | None = None,
        actor: str = "kernel",
        payload: dict | None = None,
        causation_id: str | None = None,
        event_id: str | None = None,
        ts: str | None = None,
    ) -> Event:
        payload = payload or {}
        event_id = event_id or new_id("evt")
        ts = ts or iso()
        with self.db.transaction():
            last = self.db.query_one("SELECT seq, hash FROM events ORDER BY seq DESC LIMIT 1")
            prev_hash = last["hash"] if last else GENESIS
            seq = (last["seq"] if last else 0) + 1
            digest = _hash(prev_hash, seq, event_id, ts, task_id, type, actor, causation_id, payload)
            self.db.execute(
                "INSERT INTO events (seq, event_id, ts, task_id, type, actor, causation_id, payload, prev_hash, hash)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (seq, event_id, ts, task_id, type, actor, causation_id, canonical_json(payload), prev_hash, digest),
            )
        return Event(seq, event_id, ts, task_id, type, actor, causation_id, payload, prev_hash, digest)

    # -- reading -----------------------------------------------------------
    def _row_to_event(self, row) -> Event:
        return Event(
            seq=row["seq"],
            event_id=row["event_id"],
            ts=row["ts"],
            task_id=row["task_id"],
            type=row["type"],
            actor=row["actor"],
            causation_id=row["causation_id"],
            payload=json.loads(row["payload"]),
            prev_hash=row["prev_hash"],
            hash=row["hash"],
        )

    def events(self, *, task_id: str | None = None, limit: int | None = None,
               since_seq: int = 0, types: list[str] | None = None) -> list[Event]:
        sql = "SELECT * FROM events WHERE seq > ?"
        params: list[Any] = [since_seq]
        if task_id:
            sql += " AND task_id = ?"
            params.append(task_id)
        if types:
            sql += " AND type IN (%s)" % ",".join("?" for _ in types)
            params.extend(types)
        sql += " ORDER BY seq"
        if limit:
            sql += " LIMIT ?"
            params.append(limit)
        return [self._row_to_event(r) for r in self.db.query(sql, params)]

    def iter_events(self, batch: int = 500) -> Iterator[Event]:
        seq = 0
        while True:
            rows = self.events(since_seq=seq, limit=batch)
            if not rows:
                return
            for event in rows:
                yield event
            seq = rows[-1].seq

    def count(self) -> int:
        return int(self.db.scalar("SELECT COUNT(*) FROM events") or 0)

    def head(self) -> tuple[int, str]:
        row = self.db.query_one("SELECT seq, hash FROM events ORDER BY seq DESC LIMIT 1")
        return (row["seq"], row["hash"]) if row else (0, GENESIS)

    # -- verification ------------------------------------------------------
    def verify(self) -> dict:
        """Recompute the chain. Returns a report, never raises for a bad chain."""
        expected_seq = 1
        prev = GENESIS
        count = 0
        for event in self.iter_events():
            count += 1
            if event.seq != expected_seq:
                return {"ok": False, "checked": count, "reason": "sequence gap",
                        "seq": event.seq, "expected_seq": expected_seq, "head": self.head()[1]}
            if event.prev_hash != prev:
                return {"ok": False, "checked": count, "reason": "prev_hash mismatch", "seq": event.seq}
            recomputed = _hash(prev, event.seq, event.event_id, event.ts, event.task_id,
                               event.type, event.actor, event.causation_id, event.payload)
            if recomputed != event.hash:
                return {"ok": False, "checked": count, "reason": "payload or metadata modified", "seq": event.seq}
            prev = event.hash
            expected_seq += 1
        return {"ok": True, "checked": count, "head": prev, "events": count}
