"""T6: the separate entry point, and the Phase 0 one left alone.

Two claims are being tested here. The first is that the host entry point adds
exactly its own Windows tools to the registry ``build_runtime`` produces, and that
the Phase 0 entry point produces exactly the runtime set - which now includes the
browser surface, because the browser surface is part of the runtime rather than of
one entry point. The second
is that both entry points are looking at the same runtime state, because they
are the same runtime over the same database.
"""

from __future__ import annotations

import json

import pytest

from sovereign_twin import cli as phase0_cli
from sovereign_twin.app import build_runtime
from sovereign_twin.host import cli as host_cli
from sovereign_twin.browser import tools as bt
from sovereign_twin.host import windows_tools as wt
from sovereign_twin.host.config import HostSettings

PHASE0_TOOLS = (
    "artifact.write_text",
    "browser.extract",
    "demo.record_effect",
    "model.complete",
    "software.openhands_task",
)

#: Phase 2 adds the read tools to the same registry. They are named here so
#: these tests still catch a host tool leaking into the base registry, or a base
#: tool disappearing, rather than merely tolerating whatever is registered.
PHASE2_TOOLS = (
    "software.command_run",
    "software.command_shell",
    "software.file_delete",
    "software.file_edit",
    "software.file_list",
    "software.file_meta",
    "software.file_patch",
    "software.file_read",
    "software.file_read_sensitive",
    "software.file_search",
    "software.file_write",
    "software.git_apply",
    "software.git_branch",
    "software.git_branch_create",
    "software.git_commit",
    "software.git_diff",
    "software.git_log",
    "software.git_stage",
    "software.git_status",
    "software.git_switch",
    "software.repo_map",
    "software.test_run",
)

BASE_TOOLS = tuple(sorted(PHASE0_TOOLS + PHASE2_TOOLS + bt.BROWSER_TOOL_NAMES))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    values = {
        "ST_DATA_DIR": str(tmp_path / "data"),
        "ST_DB_PATH": str(tmp_path / "data" / "test.db"),
        "ST_CHECKPOINT_PATH": str(tmp_path / "data" / "checkpoints.db"),
        "ST_ARTIFACTS_DIR": str(tmp_path / "artifacts"),
        "ST_OPENHANDS_WORKSPACE": str(tmp_path / "data" / "software"),
        "ST_PROVIDER_ORDER": "ollama",
        "ST_LOG_LEVEL": "CRITICAL",
        "ST_LOG_FORMAT": "json",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("ST_HOST_ENABLED", raising=False)
    return monkeypatch


def run(capsys, main, argv):
    code = main(argv)
    out = capsys.readouterr().out
    return code, (json.loads(out) if out.strip() else None)


# -- disabled by default --------------------------------------------------

def test_the_host_entry_lists_nothing_when_disabled(env, capsys):
    code, payload = run(capsys, host_cli.main, ["tools"])
    assert code == 0
    assert payload["host_enabled"] is False
    assert payload["registered"] == []
    assert payload["tools"] == []
    assert payload["phase0_tools"] == list(BASE_TOOLS)


def test_the_disabled_host_entry_builds_no_provider(env, capsys, monkeypatch):
    def refuse(**kwargs):
        raise AssertionError("a disabled host must not construct a backend")

    monkeypatch.setattr(wt, "default_backend", refuse)
    code, payload = run(capsys, host_cli.main, ["tools"])
    assert code == 0
    assert payload["registered"] == []


def test_the_host_entry_lists_the_six_tools_when_enabled(env, capsys, monkeypatch):
    monkeypatch.setenv("ST_HOST_ENABLED", "1")
    code, payload = run(capsys, host_cli.main, ["tools"])
    assert code == 0
    assert payload["registered"] == list(wt.TOOL_NAMES)
    risks = {tool["name"]: tool["risk"] for tool in payload["tools"]}
    assert risks == {
        wt.LIST_WINDOWS: "low",
        wt.READ_TREE: "low",
        wt.SCREENSHOT: "low",
        wt.ACT: "medium",
        wt.LAUNCH: "high",
        wt.PROCESS: "high",
    }
    assert payload["phase0_tools"] == list(BASE_TOOLS)


# -- the Phase 0 registry is untouched ------------------------------------

def test_the_phase0_entry_point_lists_exactly_its_own_tools(env, capsys):
    code, payload = run(capsys, phase0_cli.main, ["tools"])
    assert code == 0
    names = {tool["name"] for tool in payload}
    # On Windows with the host enabled the runtime registers the host tools, so
    # the entry point lists them too; nothing else may appear.
    assert set(BASE_TOOLS) <= names
    assert names - set(BASE_TOOLS) <= set(wt.TOOL_NAMES)


def test_the_host_registry_is_the_phase0_registry_plus_six(env):
    from sovereign_twin.config import Settings

    settings = Settings.from_env()
    with build_runtime(settings, start_mcp=False, build_gateway=False) as runtime:
        before = list(runtime.registry.names())
        if runtime.host_tools:
            # Windows with the host enabled: the runtime is the one place they
            # are wired, so this asserts that rather than registering again.
            assert set(runtime.host_tools) == set(wt.TOOL_NAMES)
            assert set(wt.TOOL_NAMES) <= set(before)
            return
        registered = wt.register_windows_tools(runtime.registry, HostSettings(enabled=True),
                                               runtime.artifacts)
        after = runtime.registry.names()
    assert before == list(BASE_TOOLS)
    assert registered == list(wt.TOOL_NAMES)
    assert after == sorted(before + list(wt.TOOL_NAMES))


def test_the_disabled_host_leaves_the_registry_exactly_as_it_was(env):
    from sovereign_twin.config import Settings

    settings = Settings.from_env()
    with build_runtime(settings, start_mcp=False, build_gateway=False) as runtime:
        before = runtime.registry.names()
        assert wt.register_windows_tools(runtime.registry, HostSettings(enabled=False),
                                         runtime.artifacts) == []
        assert runtime.registry.names() == before


# -- one runtime, two doors -----------------------------------------------

def test_both_entry_points_see_the_same_task(env, capsys):
    from sovereign_twin.config import Settings

    settings = Settings.from_env()
    with build_runtime(settings, start_mcp=False, build_gateway=False) as runtime:
        project = runtime.tasks.create_project("shared-project")
        task = runtime.tasks.create(project_id=project["project_id"], goal="a shared goal")

    code, payload = run(capsys, host_cli.main, ["status"])
    assert code == 0
    assert [t["task_id"] for t in payload["tasks"]] == [task.task_id]
    assert payload["entry"] == "sovereign_twin.host"

    code, payload = run(capsys, phase0_cli.main, ["status"])
    assert code == 0
    assert [t["task_id"] for t in payload["tasks"]] == [task.task_id]


def test_the_enabled_flag_is_the_environment_variable(env, capsys, monkeypatch):
    """--enabled must mean exactly what ST_HOST_ENABLED=1 means.

    It exists because an environment variable name does not always survive being
    typed on someone else's machine, and a mangled name looks like a host that
    refused to start.
    """
    code, by_flag = run(capsys, host_cli.main, ["tools", "--enabled"])
    assert code == 0
    assert by_flag["host_enabled"] is True
    assert by_flag["registered"] == list(wt.TOOL_NAMES)

    monkeypatch.setenv("ST_HOST_ENABLED", "1")
    code, by_variable = run(capsys, host_cli.main, ["tools"])
    assert code == 0
    assert by_variable["registered"] == by_flag["registered"]
