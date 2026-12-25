"""Integrity checkpoints.

A checkpoint pins the chain head at a point in time. On its own it proves
nothing against an attacker who can rewrite both the events and the checkpoints,
which is exactly why the row carries ``signature``, ``signer`` and
``external_ref``: the intended design is that a checkpoint is signed with a key
that is not in this database and its digest is written somewhere else. Phase 0
implements creation and verification and leaves signing unconfigured, and says
so in the documentation instead of implying the protection exists.
"""

from __future__ import annotations

from typing import Any

from ..clock import Clock, SystemClock
from ..contracts.base import ContractModel, UtcDatetime
from ..contracts.identity import ActorIdentity
from ..ids import new_id
from ._rows import format_dt, parse_dt
from .events import EventLedger
from .sqlite_db import Database

CHECKPOINT_ALGORITHM = "sha256-chain-head/v1"


class Checkpoint(ContractModel):
    checkpoint_id: str
    created_at: UtcDatetime
    upto_seq: int
    head_hash: str
    algorithm: str = CHECKPOINT_ALGORITHM
    signature: str | None = None
    signer: str | None = None
    external_ref: str | None = None

    @property
    def is_signed(self) -> bool:
        return bool(self.signature and self.signer)

    @property
    def is_anchored(self) -> bool:
        return bool(self.external_ref)


class CheckpointStore:
    def __init__(self, db: Database, ledger: EventLedger, *, clock: Clock | None = None) -> None:
        self.db = db
        self.ledger = ledger
        self.clock = clock or SystemClock()

    def create(
        self,
        *,
        actor: ActorIdentity,
        project_id: str,
        correlation_id: str,
        external_ref: str | None = None,
        signature: str | None = None,
        signer: str | None = None,
    ) -> Checkpoint:
        head_seq, head_hash = self.ledger.head()
        checkpoint = Checkpoint(
            checkpoint_id=new_id("ckp"),
            created_at=self.clock.now(),
            upto_seq=head_seq,
            head_hash=head_hash,
            signature=signature,
            signer=signer,
            external_ref=external_ref,
        )
        with self.db.transaction():
            self.db.execute(
                """
                INSERT INTO integrity_checkpoints (checkpoint_id, created_at, upto_seq, head_hash,
                                                   algorithm, signature, signer, external_ref)
                VALUES (?,?,?,?,?,?,?,?)
                """,
                (
                    checkpoint.checkpoint_id,
                    format_dt(checkpoint.created_at),
                    checkpoint.upto_seq,
                    checkpoint.head_hash,
                    checkpoint.algorithm,
                    checkpoint.signature,
                    checkpoint.signer,
                    checkpoint.external_ref,
                ),
            )
            self.ledger.append(
                event_type="integrity.checkpoint_created",
                actor=actor,
                project_id=project_id,
                correlation_id=correlation_id,
                payload={
                    "checkpoint_id": checkpoint.checkpoint_id,
                    "upto_seq": checkpoint.upto_seq,
                    "head_hash": checkpoint.head_hash,
                    "algorithm": checkpoint.algorithm,
                    "signed": checkpoint.is_signed,
                    "anchored": checkpoint.is_anchored,
                },
                occurred_at=checkpoint.created_at,
            )
        return checkpoint

    def list(self) -> tuple[Checkpoint, ...]:
        rows = self.db.query_all("SELECT * FROM integrity_checkpoints ORDER BY created_at ASC")
        return tuple(_row_to_checkpoint(row) for row in rows)

    def latest(self) -> Checkpoint | None:
        checkpoints = self.list()
        return checkpoints[-1] if checkpoints else None

    def verify(self, checkpoint: Checkpoint) -> dict[str, Any]:
        """Compare the pinned head with the chain as it stands now."""

        envelope = self.ledger.get(checkpoint.upto_seq)
        if envelope is None:
            return {
                "ok": False,
                "reason": "the event the checkpoint pins is missing",
                "upto_seq": checkpoint.upto_seq,
            }
        if envelope.hash != checkpoint.head_hash:
            return {
                "ok": False,
                "reason": "the chain head no longer matches the checkpoint",
                "upto_seq": checkpoint.upto_seq,
                "expected": checkpoint.head_hash,
                "actual": envelope.hash,
            }
        verification = self.ledger.verify_chain()
        return {
            "ok": verification.ok,
            "reason": "chain matches the checkpoint"
            if verification.ok
            else "chain fails verification",
            "upto_seq": checkpoint.upto_seq,
            "checked": verification.checked,
            "signed": checkpoint.is_signed,
            "anchored": checkpoint.is_anchored,
        }


def _row_to_checkpoint(row) -> Checkpoint:
    return Checkpoint(
        checkpoint_id=row["checkpoint_id"],
        created_at=parse_dt(row["created_at"]),
        upto_seq=int(row["upto_seq"]),
        head_hash=row["head_hash"],
        algorithm=row["algorithm"],
        signature=row["signature"],
        signer=row["signer"],
        external_ref=row["external_ref"],
    )
