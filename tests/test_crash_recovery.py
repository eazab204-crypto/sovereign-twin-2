"""Crash recovery: the side effect landed, the record did not.

Each test runs a real child process that writes its side effect and then kills
itself with ``os._exit``. The parent reopens the same database and reconciles.
No simulation of the crash inside one process: the file descriptor is really
gone, the transaction is really lost.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from st.contracts.enums import OperationStatus, PermissionMode, RecoveryState
from st.runtime.kernel import Kernel
from tests.conftest import lines
from tests.crash_worker import build

ROOT = Path(__file__).resolve().parents[1]


def run_worker(db_path: Path, marker: Path, task_id: str, mode: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "tests.crash_worker",
            str(db_path),
            str(marker),
            task_id,
            mode,
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def prepare(db_path: Path, marker: Path, mode: str) -> str:
    kernel = Kernel.open(db_path, local_tz="Africa/Cairo", mode=PermissionMode.FULL)
    project = kernel.create_project("crash-tests")
    task = kernel.create_task(project_id=project.project_id, goal="transfer 25 credits")
    _, tool = build(mode, marker, crashing=False)
    kernel.register_tool(tool)
    kernel.close()
    return task.task_id


def reopen(db_path: Path, marker: Path, mode: str) -> Kernel:
    kernel = Kernel.open(db_path, local_tz="Africa/Cairo", mode=PermissionMode.FULL)
    _, tool = build(mode, marker, crashing=False)
    kernel.register_tool(tool)
    return kernel


def crash(db_path: Path, marker: Path, task_id: str, mode: str) -> None:
    result = run_worker(db_path, marker, task_id, mode)
    assert result.returncode == 9, (
        f"the worker was supposed to die with exit code 9, got {result.returncode}: "
        f"{result.stderr[-2000:]}"
    )


def test_a_crash_leaves_an_unresolved_operation(db_path, tmp_path) -> None:
    marker = tmp_path / "side-effects.txt"
    task_id = prepare(db_path, marker, "irreversible")
    crash(db_path, marker, task_id, "irreversible")
    assert lines(marker) == 1

    kernel = reopen(db_path, marker, "irreversible")
    try:
        in_flight = kernel.operations.list_in_flight()
        assert len(in_flight) == 1
        assert in_flight[0].attempt_count == 1
        assert in_flight[0].status is OperationStatus.IN_FLIGHT
    finally:
        kernel.close()


def test_irreversible_operation_requires_manual_review_and_is_not_repeated(
    db_path, tmp_path
) -> None:
    marker = tmp_path / "side-effects.txt"
    task_id = prepare(db_path, marker, "irreversible")
    crash(db_path, marker, task_id, "irreversible")

    kernel = reopen(db_path, marker, "irreversible")
    try:
        report = kernel.recover()
        assert report.scanned == 1
        assert len(report.manual_review) == 1
        assert lines(marker) == 1, "the money moved exactly once"

        operation = kernel.operations.get(report.manual_review[0])
        assert operation.recovery_state is RecoveryState.REQUIRES_MANUAL_REVIEW
        assert operation.status is OperationStatus.IN_FLIGHT

        events = [event.event_type for event in kernel.ledger.iter_events()]
        assert "recovery.reconciliation_required" in events
        assert "recovery.manual_review_required" in events
        assert len(kernel.review_queue()) == 1
    finally:
        kernel.close()


def test_idempotent_tool_is_retried_with_the_same_key(db_path, tmp_path) -> None:
    marker = tmp_path / "side-effects.txt"
    task_id = prepare(db_path, marker, "idempotent")
    crash(db_path, marker, task_id, "idempotent")

    kernel = reopen(db_path, marker, "idempotent")
    try:
        report = kernel.recover()
        assert len(report.retried) == 1
        operation = kernel.operations.get(report.retried[0])
        assert operation.status is OperationStatus.SUCCEEDED
        assert operation.recovery_state is RecoveryState.RECONCILED_SUCCEEDED
        assert operation.attempt_count == 2
        assert lines(marker) == 2, "an idempotent tool may be called again by contract"
        attempts = kernel.operations.attempts(operation.operation_id)
        assert attempts[0].attempt_id != attempts[1].attempt_id
    finally:
        kernel.close()


def test_verifier_confirmation_prevents_a_second_execution(db_path, tmp_path) -> None:
    marker = tmp_path / "side-effects.txt"
    task_id = prepare(db_path, marker, "verified_true")
    crash(db_path, marker, task_id, "verified_true")

    kernel = reopen(db_path, marker, "verified_true")
    try:
        report = kernel.recover()
        assert len(report.reconciled_succeeded) == 1
        operation = kernel.operations.get(report.reconciled_succeeded[0])
        assert operation.status is OperationStatus.SUCCEEDED
        assert operation.result == {"reconciled": True, "evidence": "tool_verifier"}
        assert lines(marker) == 1, "verified as already executed, so never repeated"
    finally:
        kernel.close()


def test_verifier_denial_allows_a_retry(db_path, tmp_path) -> None:
    marker = tmp_path / "side-effects.txt"
    task_id = prepare(db_path, marker, "verified_false")
    crash(db_path, marker, task_id, "verified_false")

    kernel = reopen(db_path, marker, "verified_false")
    try:
        report = kernel.recover()
        assert len(report.retried) == 1
        assert lines(marker) == 2
        assert kernel.operations.get(report.retried[0]).status is OperationStatus.SUCCEEDED
    finally:
        kernel.close()


def test_inconclusive_verification_requires_a_human(db_path, tmp_path) -> None:
    marker = tmp_path / "side-effects.txt"
    task_id = prepare(db_path, marker, "verified_unknown")
    crash(db_path, marker, task_id, "verified_unknown")

    kernel = reopen(db_path, marker, "verified_unknown")
    try:
        report = kernel.recover()
        assert len(report.manual_review) == 1
        assert lines(marker) == 1
        operation = kernel.operations.get(report.manual_review[0])
        assert operation.recovery_state is RecoveryState.REQUIRES_MANUAL_REVIEW
    finally:
        kernel.close()


def test_a_second_call_while_in_flight_is_refused(db_path, tmp_path) -> None:
    marker = tmp_path / "side-effects.txt"
    task_id = prepare(db_path, marker, "irreversible")
    crash(db_path, marker, task_id, "irreversible")

    kernel = reopen(db_path, marker, "irreversible")
    try:
        operation = kernel.operations.list_in_flight()[0]
        outcome = kernel.execute(
            task_id, "demo.transfer", {"amount": 25}, logical_operation_id=operation.operation_id
        )
        assert outcome.reconciliation_required
        assert "in flight" in outcome.message
        assert lines(marker) == 1
    finally:
        kernel.close()


def test_recovery_is_repeatable(db_path, tmp_path) -> None:
    marker = tmp_path / "side-effects.txt"
    task_id = prepare(db_path, marker, "irreversible")
    crash(db_path, marker, task_id, "irreversible")

    kernel = reopen(db_path, marker, "irreversible")
    try:
        first = kernel.recover()
        second = kernel.recover()
        assert first.scanned == 1
        assert second.scanned == 0, "an operation already reviewed is not re-scanned"
        assert len(second.manual_review) == 1, "but it is still reported as outstanding"
        assert lines(marker) == 1
    finally:
        kernel.close()
