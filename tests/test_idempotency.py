"""Idempotency: stable keys, unique attempts, no double side effects."""

from __future__ import annotations

from st.contracts.enums import ActionStatus, OperationStatus, Permission, RiskClass, SideEffectClass
from st.runtime.executor import RegisteredTool, ToolFailure
from st.runtime.idempotency import derive_idempotency_key
from st.security.registry import ToolSpec
from tests.conftest import counting_handler, echo_tool, lines

ARGS = {"text": "hello"}
COUNT_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
    "additionalProperties": False,
}


def test_key_is_stable_for_the_same_logical_operation() -> None:
    first = derive_idempotency_key(
        project_id="prj_a", logical_operation_id="op_1", tool_name="demo.echo", arguments=ARGS
    )
    second = derive_idempotency_key(
        project_id="prj_a", logical_operation_id="op_1", tool_name="demo.echo", arguments=ARGS
    )
    assert first == second


def test_key_changes_with_operation_arguments_project_and_tool() -> None:
    base = dict(
        project_id="prj_a", logical_operation_id="op_1", tool_name="demo.echo", arguments=ARGS
    )
    reference = derive_idempotency_key(**base)
    assert derive_idempotency_key(**{**base, "logical_operation_id": "op_2"}) != reference
    assert derive_idempotency_key(**{**base, "arguments": {"text": "other"}}) != reference
    assert derive_idempotency_key(**{**base, "project_id": "prj_b"}) != reference
    assert derive_idempotency_key(**{**base, "tool_name": "demo.other"}) != reference


def test_key_does_not_depend_on_attempt(kernel, task) -> None:
    kernel.register_tool(echo_tool())
    first = kernel.execute(task.task_id, "demo.echo", ARGS)
    second = kernel.execute(
        task.task_id, "demo.echo", ARGS, logical_operation_id=first.operation_id
    )
    operations = kernel.operations.list_for_task(task.task_id)
    assert len(operations) == 1
    assert first.operation_id == second.operation_id
    assert operations[0].idempotency_key == first.receipt.idempotency_key


def test_repeating_an_operation_does_not_run_the_tool_again(kernel, task, tmp_path) -> None:
    marker = tmp_path / "runs.txt"
    spec = ToolSpec(
        name="demo.count",
        description="count invocations",
        input_schema=COUNT_SCHEMA,
        risk=RiskClass.LOW,
        side_effect=SideEffectClass.IDEMPOTENT,
        permissions=frozenset({Permission.FS_WRITE}),
    )
    kernel.register_tool(RegisteredTool(spec=spec, handler=counting_handler(marker)))

    first = kernel.execute(task.task_id, "demo.count", ARGS)
    second = kernel.execute(
        task.task_id, "demo.count", ARGS, logical_operation_id=first.operation_id
    )

    assert first.status is ActionStatus.OK
    assert second.status is ActionStatus.SKIPPED_DUPLICATE
    assert second.deduplicated
    assert lines(marker) == 1
    assert second.receipt.receipt_id == first.receipt.receipt_id


def test_two_separate_operations_with_identical_arguments_both_run(
    kernel, task, tmp_path
) -> None:
    marker = tmp_path / "runs.txt"
    spec = ToolSpec(
        name="demo.count",
        description="count invocations",
        input_schema=COUNT_SCHEMA,
        risk=RiskClass.LOW,
        side_effect=SideEffectClass.IDEMPOTENT,
        permissions=frozenset({Permission.FS_WRITE}),
    )
    kernel.register_tool(RegisteredTool(spec=spec, handler=counting_handler(marker)))

    kernel.execute(task.task_id, "demo.count", ARGS)
    kernel.execute(task.task_id, "demo.count", ARGS)

    assert lines(marker) == 2
    operations = kernel.operations.list_for_task(task.task_id)
    assert len(operations) == 2
    assert operations[0].idempotency_key != operations[1].idempotency_key


def test_retry_after_transient_failure_reuses_the_key(kernel, task) -> None:
    calls = {"count": 0}

    def flaky(arguments: dict) -> dict:
        calls["count"] += 1
        if calls["count"] == 1:
            raise ToolFailure("upstream hiccup", failure_code="tool.hiccup", retryable=True)
        return {"ok": True}

    spec = ToolSpec(
        name="demo.flaky",
        description="fails once then succeeds",
        input_schema=COUNT_SCHEMA,
        risk=RiskClass.LOW,
        side_effect=SideEffectClass.NONE,
    )
    kernel.register_tool(RegisteredTool(spec=spec, handler=flaky))

    first = kernel.execute(task.task_id, "demo.flaky", ARGS)
    assert first.status is ActionStatus.ERROR
    assert first.failure.retryable

    second = kernel.execute(
        task.task_id, "demo.flaky", ARGS, logical_operation_id=first.operation_id
    )
    assert second.status is ActionStatus.OK

    operation = kernel.operations.get(first.operation_id)
    assert operation.status is OperationStatus.SUCCEEDED
    assert operation.attempt_count == 2
    attempts = kernel.operations.attempts(first.operation_id)
    assert [attempt.attempt_number for attempt in attempts] == [1, 2]
    assert len({attempt.attempt_id for attempt in attempts}) == 2


def test_permanent_failure_is_not_retried(kernel, task) -> None:
    def broken(arguments: dict) -> dict:
        raise ToolFailure("nope", failure_code="tool.broken", retryable=False)

    spec = ToolSpec(
        name="demo.broken",
        description="always fails",
        input_schema=COUNT_SCHEMA,
        risk=RiskClass.LOW,
        side_effect=SideEffectClass.NONE,
    )
    kernel.register_tool(RegisteredTool(spec=spec, handler=broken))

    first = kernel.execute(task.task_id, "demo.broken", ARGS)
    assert first.status is ActionStatus.ERROR
    again = kernel.execute(
        task.task_id, "demo.broken", ARGS, logical_operation_id=first.operation_id
    )
    assert again.status is ActionStatus.ERROR
    assert "permanently" in again.message
    assert kernel.operations.get(first.operation_id).attempt_count == 1
