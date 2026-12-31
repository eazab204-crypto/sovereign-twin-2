"""WP-13: the acceptance harness runs the scenarios and records outcomes.

The harness itself is under test: every scenario must come back with one of the
five outcomes, the counts must add up, and the ones this branch can drive must
actually pass.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from sovereign_twin.acceptance.phase2 import SCENARIOS, run_all
from sovereign_twin.software import tests as taxonomy


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=Esmail Azab", "-c", "user.email=eazab204@gmail.com", *args],
        capture_output=True, text=True, encoding="utf-8",
        errors="replace",
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "README.md").write_bytes(("hello\n").encode("utf-8"))
    (root / "test_sample.py").write_bytes(("def test_ok():\n    assert True\n").encode("utf-8"))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def task(runtime, project, repo):
    workspace = runtime.workspaces.open("repo", repo)
    runtime.workspaces.trust(workspace.workspace_id)
    created = runtime.tasks.create(project_id=project["project_id"], goal="acceptance")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    return runtime.tasks.get(created.task_id)


def test_twenty_scenarios_are_defined():
    assert len(SCENARIOS) == 20
    assert [s.identifier for s in SCENARIOS] == [f"S{n}" for n in range(1, 21)]


def test_every_scenario_returns_one_of_the_five_outcomes(runtime, task, repo):
    bundle = run_all(runtime, task, repo)
    assert bundle["total"] == 20
    assert sum(bundle["counts"].values()) == 20
    for scenario in bundle["scenarios"]:
        assert scenario["outcome"] in taxonomy.OUTCOMES
        assert scenario["evidence_class"]


def test_the_core_scenarios_pass_on_a_simple_repository(runtime, task, repo):
    bundle = run_all(runtime, task, repo)
    by_id = {scenario["id"]: scenario for scenario in bundle["scenarios"]}
    for identifier in ("S1", "S2", "S3", "S11", "S14", "S18"):
        assert by_id[identifier]["outcome"] == taxonomy.PASS, by_id[identifier]


def test_a_scenario_that_cannot_run_says_so(runtime, project):
    loose = runtime.tasks.create(project_id=project["project_id"], goal="no workspace")
    bundle = run_all(runtime, loose, Path("."))
    assert bundle["counts"].get(taxonomy.NOT_RUN, 0) >= 1
