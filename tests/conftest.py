"""Shared fixtures and tool builders.

Every fixture opens a real SQLite database in a temporary directory. Nothing is
mocked: the tests exercise the same code path the kernel uses.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from st.clock import FixedClock, SystemClock
from st.ids import new_id
from st.store.events import EventLedger
from st.store.sqlite_db import Database
from st.contracts.enums import Permission, RiskClass, SideEffectClass
from st.runtime.executor import RegisteredTool
from st.runtime.kernel import Kernel
from st.security.registry import ToolSpec

ECHO_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string", "minLength": 1}},
    "required": ["text"],
    "additionalProperties": False,
}

TRANSFER_SCHEMA = {
    "type": "object",
    "properties": {"amount": {"type": "integer", "minimum": 1}},
    "required": ["amount"],
    "additionalProperties": False,
}


def echo_spec(name: str = "demo.echo", **overrides) -> ToolSpec:
    fields = dict(
        name=name,
        description="echo the supplied text back",
        input_schema=ECHO_SCHEMA,
        risk=RiskClass.LOW,
        side_effect=SideEffectClass.NONE,
        permissions=frozenset({Permission.FS_READ}),
    )
    fields.update(overrides)
    return ToolSpec(**fields)


def echo_tool(name: str = "demo.echo", **overrides) -> RegisteredTool:
    return RegisteredTool(spec=echo_spec(name, **overrides), handler=lambda args: {"echoed": args["text"]})


def counting_handler(marker: Path):
    """A handler that appends one line to ``marker`` each time it runs."""

    def handler(arguments: dict) -> dict:
        with marker.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(arguments, sort_keys=True) + "\n")
        return {"count": sum(1 for _ in marker.open("r", encoding="utf-8"))}

    return handler


def lines(marker: Path) -> int:
    if not marker.exists():
        return 0
    return sum(1 for _ in marker.open("r", encoding="utf-8"))


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock()


@pytest.fixture
def system_clock() -> SystemClock:
    return SystemClock()


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "state" / "st.db"


@pytest.fixture
def bare_db(tmp_path: Path, clock: FixedClock):
    database = Database(tmp_path / "ledger" / "events.db", clock=clock)
    database.migrate()
    yield database
    database.close()


@pytest.fixture
def bare_ledger(bare_db, clock: FixedClock) -> EventLedger:
    return EventLedger(bare_db, clock=clock, default_tz="Africa/Cairo")


@pytest.fixture
def bare_project_id() -> str:
    return new_id("prj")


@pytest.fixture
def kernel(db_path: Path, clock: FixedClock) -> Kernel:
    instance = Kernel.open(db_path, local_tz="Africa/Cairo", clock=clock)
    yield instance
    instance.close()


@pytest.fixture
def project(kernel: Kernel):
    return kernel.create_project("foundation-tests")


@pytest.fixture
def task(kernel: Kernel, project):
    return kernel.create_task(project_id=project.project_id, goal="prove the foundation works")
