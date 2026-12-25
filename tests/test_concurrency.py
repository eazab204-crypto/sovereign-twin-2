"""Concurrency: one writer at a time, one gapless chain, one side effect."""

from __future__ import annotations

import threading

from st.contracts.enums import ActionStatus, Permission, RiskClass, SideEffectClass
from st.contracts.identity import ActorIdentity
from st.ids import new_id
from st.runtime.executor import RegisteredTool
from st.security.registry import ToolSpec
from tests.conftest import counting_handler, lines

ACTOR = ActorIdentity.kernel("concurrency")


def test_parallel_appends_produce_one_gapless_chain(bare_db, bare_ledger, bare_project_id) -> None:
    threads_count = 6
    per_thread = 12
    errors: list[BaseException] = []

    def worker(index: int) -> None:
        try:
            for item in range(per_thread):
                bare_ledger.append(
                    event_type="task.created",
                    actor=ACTOR,
                    project_id=bare_project_id,
                    correlation_id=new_id("cor"),
                    payload={"thread": index, "item": item},
                )
        except BaseException as exc:  # noqa: BLE001 - surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(threads_count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert not errors, errors
    total = threads_count * per_thread
    assert bare_ledger.count() == total

    sequences = [event.sequence for event in bare_ledger.iter_events()]
    assert sequences == list(range(1, total + 1)), "no gaps, no duplicates"

    verification = bare_ledger.verify_chain()
    assert verification.ok
    assert len({event.event_id for event in bare_ledger.iter_events()}) == total


def test_concurrent_duplicate_operations_run_the_tool_once(kernel, task, tmp_path) -> None:
    marker = tmp_path / "runs.txt"
    spec = ToolSpec(
        name="demo.count",
        description="count invocations",
        input_schema={
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
            "additionalProperties": False,
        },
        risk=RiskClass.LOW,
        side_effect=SideEffectClass.IDEMPOTENT,
        permissions=frozenset({Permission.FS_WRITE}),
    )
    kernel.register_tool(RegisteredTool(spec=spec, handler=counting_handler(marker)))

    operation_id = new_id("op")
    results: list = []
    lock = threading.Lock()

    def run() -> None:
        outcome = kernel.execute(
            task.task_id, "demo.count", {"text": "same"}, logical_operation_id=operation_id
        )
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=run) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert len(results) == 4
    assert lines(marker) == 1, "exactly one side effect for one logical operation"
    completed = [outcome for outcome in results if outcome.status is ActionStatus.OK]
    assert len(completed) == 1
    assert kernel.operations.get(operation_id).attempt_count == 1
