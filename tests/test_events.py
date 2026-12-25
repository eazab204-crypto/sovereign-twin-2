"""Event creation, canonical serialisation and payload hygiene."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from st.contracts.event import GENESIS_HASH, EventEnvelope
from st.contracts.identity import ActorIdentity
from st.errors import ContractViolation, SecretInPayload
from st.ids import new_id

ACTOR = ActorIdentity.kernel("tests")
NOW = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)


def append(ledger, project_id, **overrides):
    fields = dict(
        event_type="task.created",
        actor=ACTOR,
        project_id=project_id,
        correlation_id=new_id("cor"),
        payload={"note": "hello"},
    )
    fields.update(overrides)
    return ledger.append(**fields)


def test_first_event_is_genesis(bare_ledger, bare_project_id) -> None:
    event = append(bare_ledger, bare_project_id)
    assert event.sequence == 1
    assert event.prev_hash == GENESIS_HASH
    assert event.is_genesis
    assert event.verify_hash()


def test_event_hash_is_stable_and_canonical(bare_ledger, bare_project_id) -> None:
    first = append(bare_ledger, bare_project_id, payload={"a": 1, "b": 2})
    second = append(bare_ledger, bare_project_id, payload={"b": 2, "a": 1})
    assert first.hash != second.hash  # different event ids
    assert first.computed_hash() == first.hash
    assert second.computed_hash() == second.hash
    assert first.payload == {"a": 1, "b": 2}


def test_hash_covers_every_field_but_itself(bare_ledger, bare_project_id) -> None:
    event = append(bare_ledger, bare_project_id)
    body = event.hash_body()
    assert "hash" in event.to_json_dict()
    assert "hash" not in body
    assert set(body) == set(event.to_json_dict()) - {"hash"}


def test_local_timezone_is_recorded_with_its_offset(bare_ledger, bare_project_id) -> None:
    event = append(bare_ledger, bare_project_id)
    assert event.local_tz == "Africa/Cairo"
    assert event.local_utc_offset_minutes == 120


def test_offset_must_match_the_timezone(bare_ledger, bare_project_id) -> None:
    event = append(bare_ledger, bare_project_id)
    with pytest.raises(ValidationError):
        EventEnvelope(**{**event.to_json_dict(), "local_utc_offset_minutes": 60})


def test_naive_timestamp_is_refused(bare_ledger, bare_project_id) -> None:
    with pytest.raises((ValidationError, ContractViolation)):
        append(bare_ledger, bare_project_id, occurred_at=datetime(2026, 3, 1))


def test_unknown_timezone_is_refused(bare_ledger, bare_project_id) -> None:
    with pytest.raises(ContractViolation):
        append(bare_ledger, bare_project_id, local_tz="Mars/Olympus")


def test_unknown_event_type_is_refused(bare_ledger, bare_project_id) -> None:
    with pytest.raises(ValidationError):
        append(bare_ledger, bare_project_id, event_type="task.exploded")


def test_credentials_are_refused_in_payloads(bare_ledger, bare_project_id) -> None:
    before = bare_ledger.count()
    with pytest.raises(SecretInPayload) as excinfo:
        append(bare_ledger, bare_project_id, payload={"api_key": "sk-live-abcdefghijklmnop"})
    assert excinfo.value.detail["paths"] == ["api_key"]
    with pytest.raises(SecretInPayload):
        append(bare_ledger, bare_project_id, payload={"nested": {"password": "hunter2"}})
    with pytest.raises(SecretInPayload):
        append(bare_ledger, bare_project_id, payload={"note": "token ghp_" + "a" * 30})
    assert bare_ledger.count() == before


def test_harmless_lookalike_keys_are_allowed(bare_ledger, bare_project_id) -> None:
    event = append(
        bare_ledger,
        bare_project_id,
        payload={"token_budget": 1000, "key_count": 3, "idempotency_key": "sha256:" + "a" * 64},
    )
    assert event.payload["token_budget"] == 1000


def test_payload_must_be_json_serialisable(bare_ledger, bare_project_id) -> None:
    with pytest.raises(ValidationError):
        append(bare_ledger, bare_project_id, payload={"when": object()})


def test_serialisation_round_trip(bare_ledger, bare_project_id) -> None:
    event = append(bare_ledger, bare_project_id)
    restored = EventEnvelope.model_validate(event.to_json_dict())
    assert restored.to_canonical_json() == event.to_canonical_json()
    assert restored.verify_hash()


def test_events_are_stored_with_their_migrated_payload(bare_ledger, bare_project_id) -> None:
    event = append(bare_ledger, bare_project_id)
    assert bare_ledger.migrated_payload(event) == event.payload


def test_ordering_is_by_sequence_not_by_clock(bare_ledger, bare_project_id) -> None:
    later = append(bare_ledger, bare_project_id, occurred_at=NOW + timedelta(hours=1))
    earlier = append(bare_ledger, bare_project_id, occurred_at=NOW)
    assert later.sequence < earlier.sequence
    sequences = [event.sequence for event in bare_ledger.iter_events()]
    assert sequences == sorted(sequences)
