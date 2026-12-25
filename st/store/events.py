"""The immutable event ledger.

Append-only, hash-chained, gap-free. Two things are enforced at the database
level rather than by convention: the sequence number is the primary key (so a
gap or a duplicate is impossible to write quietly) and triggers refuse UPDATE
and DELETE on the events table.

What a hash chain does and does not do is stated plainly in
``docs/event-ledger.md``. It detects modification, reordering and deletion of
individual events. It does not stop an attacker who owns the database from
recomputing every hash; that is what the external checkpoint mechanism is for,
and Phase 0 implements the checkpoint rows and their verification but leaves
signing and off-box anchoring as documented future work.
"""

from __future__ import annotations

from typing import Any, Iterator

from pydantic import Field

from ..clock import Clock, SystemClock, offset_minutes
from ..contracts.base import ContractModel, UtcDatetime
from ..contracts.enums import ActorKind
from ..contracts.event import GENESIS_HASH, EventEnvelope
from ..contracts.identity import ActorIdentity
from ..contracts.versioning import EVENT_SCHEMA_VERSION, migrate_event_payload
from ..errors import LedgerIntegrityError, SecretInPayload
from ..ids import new_id
from ..security.redaction import find_secret_paths
from ._rows import format_dt, load_json, parse_dt
from .sqlite_db import Database


class ChainFailure(ContractModel):
    seq: int
    reason: str = Field(pattern=r"^(missing|modified|reordered|broken_link|duplicate|unknown_schema)$")
    detail: str = Field(max_length=1000)
    event_id: str | None = None


class ChainVerification(ContractModel):
    ok: bool
    checked: int
    head_seq: int
    head_hash: str
    first_divergence_seq: int | None = None
    failures: tuple[ChainFailure, ...] = ()
    verified_at: UtcDatetime

    def require_ok(self) -> "ChainVerification":
        if not self.ok:
            first = self.failures[0] if self.failures else None
            raise LedgerIntegrityError(
                "event chain failed verification",
                first_divergence_seq=self.first_divergence_seq,
                reason=first.reason if first else "unknown",
                checked=self.checked,
            )
        return self


class EventLedger:
    def __init__(
        self,
        db: Database,
        *,
        clock: Clock | None = None,
        default_tz: str = "UTC",
    ) -> None:
        self.db = db
        self.clock = clock or SystemClock()
        self.default_tz = default_tz

    # --- append --------------------------------------------------------------

    def append(
        self,
        *,
        event_type: str,
        actor: ActorIdentity,
        project_id: str,
        correlation_id: str,
        payload: dict[str, Any] | None = None,
        task_id: str | None = None,
        logical_operation_id: str | None = None,
        attempt_id: str | None = None,
        occurred_at=None,
        local_tz: str | None = None,
        schema_version: int = EVENT_SCHEMA_VERSION,
    ) -> EventEnvelope:
        body = payload or {}

        secret_paths = find_secret_paths(body)
        if secret_paths:
            raise SecretInPayload(
                "refusing to write a credential into the event ledger",
                paths=secret_paths[:10],
                event_type=event_type,
            )

        when = occurred_at or self.clock.now()
        tz = local_tz or self.default_tz
        envelope_kwargs = dict(
            event_id=new_id("evt"),
            event_type=event_type,
            schema_version=schema_version,
            occurred_at=when,
            local_tz=tz,
            local_utc_offset_minutes=offset_minutes(tz, when),
            actor=actor,
            project_id=project_id,
            task_id=task_id,
            correlation_id=correlation_id,
            logical_operation_id=logical_operation_id,
            attempt_id=attempt_id,
            payload=body,
        )

        with self.db.transaction():
            row = self.db.query_one("SELECT seq, hash FROM events ORDER BY seq DESC LIMIT 1")
            if row is None:
                sequence = 1
                prev_hash = GENESIS_HASH
            else:
                sequence = int(row["seq"]) + 1
                prev_hash = str(row["hash"])
            envelope = EventEnvelope.seal(sequence=sequence, prev_hash=prev_hash, **envelope_kwargs)
            self.db.execute(
                """
                INSERT INTO events (
                    seq, event_id, event_type, schema_version, occurred_at, local_tz,
                    local_utc_offset_minutes, actor, project_id, task_id, correlation_id,
                    logical_operation_id, attempt_id, payload, prev_hash, hash, recorded_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    envelope.sequence,
                    envelope.event_id,
                    envelope.event_type,
                    envelope.schema_version,
                    format_dt(envelope.occurred_at),
                    envelope.local_tz,
                    envelope.local_utc_offset_minutes,
                    envelope.actor.to_canonical_json(),
                    envelope.project_id,
                    envelope.task_id,
                    envelope.correlation_id,
                    envelope.logical_operation_id,
                    envelope.attempt_id,
                    _payload_json(envelope),
                    envelope.prev_hash,
                    envelope.hash,
                    format_dt(self.clock.now()),
                ),
            )
        return envelope

    # --- read ----------------------------------------------------------------

    def head(self) -> tuple[int, str]:
        row = self.db.query_one("SELECT seq, hash FROM events ORDER BY seq DESC LIMIT 1")
        if row is None:
            return 0, GENESIS_HASH
        return int(row["seq"]), str(row["hash"])

    def count(self) -> int:
        row = self.db.query_one("SELECT COUNT(*) AS c FROM events")
        return int(row["c"]) if row else 0

    def get(self, sequence: int) -> EventEnvelope | None:
        row = self.db.query_one("SELECT * FROM events WHERE seq = ?", (sequence,))
        return _row_to_envelope(row) if row else None

    def iter_events(
        self,
        *,
        project_id: str | None = None,
        task_id: str | None = None,
        correlation_id: str | None = None,
        event_type: str | None = None,
        from_seq: int = 1,
        to_seq: int | None = None,
    ) -> Iterator[EventEnvelope]:
        clauses = ["seq >= ?"]
        params: list[Any] = [from_seq]
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        if task_id:
            clauses.append("task_id = ?")
            params.append(task_id)
        if correlation_id:
            clauses.append("correlation_id = ?")
            params.append(correlation_id)
        if event_type:
            clauses.append("event_type = ?")
            params.append(event_type)
        if to_seq is not None:
            clauses.append("seq <= ?")
            params.append(to_seq)
        sql = "SELECT * FROM events WHERE " + " AND ".join(clauses) + " ORDER BY seq ASC"
        for row in self.db.query_all(sql, tuple(params)):
            yield _row_to_envelope(row)

    def migrated_payload(self, envelope: EventEnvelope) -> dict[str, Any]:
        """Payload walked forward to the current schema version."""

        return migrate_event_payload(
            envelope.event_type,
            envelope.payload,
            envelope.schema_version,
            EVENT_SCHEMA_VERSION,
        )

    # --- verification --------------------------------------------------------

    def verify_chain(self, *, project_id: str | None = None) -> ChainVerification:
        """Recompute every hash and check the links between events."""

        rows = self.db.query_all("SELECT * FROM events ORDER BY seq ASC")
        failures: list[ChainFailure] = []
        seen_hashes: dict[str, int] = {}
        previous: EventEnvelope | None = None
        before_previous: EventEnvelope | None = None
        expected_seq = 1
        checked = 0

        for row in rows:
            envelope = _row_to_envelope(row)
            checked += 1

            if project_id is not None and envelope.project_id != project_id:
                continue

            if project_id is None and envelope.sequence != expected_seq:
                failures.append(
                    ChainFailure(
                        seq=envelope.sequence,
                        reason="missing" if envelope.sequence > expected_seq else "duplicate",
                        detail=f"expected sequence {expected_seq}, found {envelope.sequence}",
                        event_id=envelope.event_id,
                    )
                )
            expected_seq = envelope.sequence + 1

            if envelope.hash in seen_hashes:
                failures.append(
                    ChainFailure(
                        seq=envelope.sequence,
                        reason="duplicate",
                        detail=f"hash already seen at sequence {seen_hashes[envelope.hash]}",
                        event_id=envelope.event_id,
                    )
                )
            seen_hashes[envelope.hash] = envelope.sequence

            if not envelope.verify_hash():
                failures.append(
                    ChainFailure(
                        seq=envelope.sequence,
                        reason="modified",
                        detail="recomputed hash does not match the stored hash",
                        event_id=envelope.event_id,
                    )
                )

            if project_id is None and previous is not None and envelope.prev_hash != previous.hash:
                reason = "broken_link"
                detail = (
                    f"prev_hash points at {envelope.prev_hash[:20]}..., "
                    f"previous event hash is {previous.hash[:20]}..."
                )
                if before_previous is not None and envelope.prev_hash == before_previous.hash:
                    reason = "reordered"
                    detail = "this event is linked to the one two positions back"
                failures.append(
                    ChainFailure(
                        seq=envelope.sequence,
                        reason=reason,
                        detail=detail,
                        event_id=envelope.event_id,
                    )
                )
            elif project_id is None and previous is None and envelope.sequence == 1 and envelope.prev_hash != GENESIS_HASH:
                failures.append(
                    ChainFailure(
                        seq=envelope.sequence,
                        reason="broken_link",
                        detail="first event does not chain to the genesis hash",
                        event_id=envelope.event_id,
                    )
                )

            before_previous, previous = previous, envelope

        head_seq, head_hash = self.head()
        first_divergence = min((f.seq for f in failures), default=None)
        return ChainVerification(
            ok=not failures,
            checked=checked,
            head_seq=head_seq,
            head_hash=head_hash,
            first_divergence_seq=first_divergence,
            failures=tuple(failures[:50]),
            verified_at=self.clock.now(),
        )

    def assert_intact(self, *, project_id: str | None = None) -> ChainVerification:
        return self.verify_chain(project_id=project_id).require_ok()


def _payload_json(envelope: EventEnvelope) -> str:
    from ..contracts.canonical import canonical_json

    return canonical_json(envelope.payload)


def _row_to_envelope(row: Any) -> EventEnvelope:
    return EventEnvelope(
        event_id=row["event_id"],
        event_type=row["event_type"],
        schema_version=int(row["schema_version"]),
        sequence=int(row["seq"]),
        occurred_at=parse_dt(row["occurred_at"]),
        local_tz=row["local_tz"],
        local_utc_offset_minutes=int(row["local_utc_offset_minutes"]),
        actor=ActorIdentity.from_json_dict(load_json(row["actor"])),
        project_id=row["project_id"],
        task_id=row["task_id"],
        correlation_id=row["correlation_id"],
        logical_operation_id=row["logical_operation_id"],
        attempt_id=row["attempt_id"],
        payload=load_json(row["payload"]),
        prev_hash=row["prev_hash"],
        hash=row["hash"],
    )
