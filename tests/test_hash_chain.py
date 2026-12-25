"""Hash-chain construction and verification."""

from __future__ import annotations

from st.contracts.event import GENESIS_HASH
from st.contracts.identity import ActorIdentity
from st.ids import new_id

ACTOR = ActorIdentity.kernel("tests")


def append_many(ledger, project_id, count: int, *, task_id: str | None = None) -> list:
    events = []
    for index in range(count):
        events.append(
            ledger.append(
                event_type="task.transitioned",
                actor=ACTOR,
                project_id=project_id,
                task_id=task_id,
                correlation_id=new_id("cor"),
                payload={"index": index},
            )
        )
    return events


def test_chain_links_each_event_to_the_previous_one(bare_ledger, bare_project_id) -> None:
    events = append_many(bare_ledger, bare_project_id, 5)
    assert [event.sequence for event in events] == [1, 2, 3, 4, 5]
    for previous, current in zip(events, events[1:]):
        assert current.prev_hash == previous.hash
    verification = bare_ledger.verify_chain()
    assert verification.ok
    assert verification.checked == bare_ledger.count()
    assert verification.first_divergence_seq is None


def test_head_matches_the_last_event(bare_ledger, bare_project_id) -> None:
    events = append_many(bare_ledger, bare_project_id, 3)
    head_seq, head_hash = bare_ledger.head()
    assert head_seq == events[-1].sequence
    assert head_hash == events[-1].hash


def test_reads_can_be_filtered(bare_ledger, bare_project_id) -> None:
    task_id = new_id("tsk")
    append_many(bare_ledger, bare_project_id, 2, task_id=task_id)
    by_task = list(bare_ledger.iter_events(task_id=task_id))
    assert len(by_task) == 2
    assert all(event.task_id == task_id for event in by_task)


def test_get_by_sequence(bare_ledger, bare_project_id) -> None:
    events = append_many(bare_ledger, bare_project_id, 2)
    assert bare_ledger.get(events[0].sequence).hash == events[0].hash
    assert bare_ledger.get(9999) is None


def test_project_scoped_verification_checks_hashes_for_that_project(
    bare_ledger, bare_project_id
) -> None:
    other = new_id("prj")
    append_many(bare_ledger, bare_project_id, 2)
    append_many(bare_ledger, other, 2)
    scoped = bare_ledger.verify_chain(project_id=other)
    assert scoped.ok
    assert scoped.checked == bare_ledger.count()


def test_genesis_is_only_the_first_event(bare_ledger, bare_project_id) -> None:
    events = append_many(bare_ledger, bare_project_id, 3)
    assert events[0].prev_hash == GENESIS_HASH
    assert all(event.prev_hash != GENESIS_HASH for event in events[1:])
