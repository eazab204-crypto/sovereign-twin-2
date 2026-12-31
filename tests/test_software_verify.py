"""WP-10: independent verification.

Nine checks, and the point is that each one fails on its own negative case: a
verifier that always agrees is worse than none, because it turns "the agent says
so" into "the system says so".
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from sovereign_twin.ids import sha256_text
from sovereign_twin.software import changes
from sovereign_twin.software.verify import verify_task

PASSING = {"outcome": "PASS", "report": "junit", "totals": {"tests": 2}}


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
    (root / "app.py").write_text("x\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def good(tmp_path, repo, runtime):
    artifact = runtime.artifacts.write(name="diff.txt", data=b"--- a\n+++ b\n")
    return dict(
        root=repo,
        claimed=["app.py"],
        staged=["app.py"],
        owner_paths=[],
        diff_text="--- a\n+++ b\n",
        diff_digest=sha256_text("--- a\n+++ b\n"),
        artifacts=[artifact.to_dict()],
        artifact_store=runtime.artifacts,
        test_verdict=PASSING,
        containment=[{"survivors": 0}],
        receipt_ok=True,
    )


def test_everything_good_is_a_pass(good):
    result = verify_task(**good)
    assert result["outcome"] == "PASS"
    assert result["ok"] is True
    assert len(result["checks"]) == 9


def test_a_path_outside_the_root_fails(good):
    good["claimed"] = ["../outside.txt"]
    result = verify_task(**good)
    assert result["outcome"] == "FAIL"
    assert next(c for c in result["checks"] if c["check"] == "paths_inside_workspace")["ok"] is False


def test_a_change_the_task_did_not_claim_fails(good):
    good["staged"] = ["app.py", "other.py"]
    result = verify_task(**good)
    assert next(c for c in result["checks"] if c["check"] == "changes_claimed")["ok"] is False


def test_an_altered_diff_digest_fails(good):
    good["diff_digest"] = "0" * 64
    result = verify_task(**good)
    assert next(c for c in result["checks"] if c["check"] == "diff_digest")["ok"] is False


def test_owner_work_in_the_change_set_fails(good):
    good["owner_paths"] = ["app.py"]
    result = verify_task(**good)
    assert next(c for c in result["checks"] if c["check"] == "owner_work_untouched")["ok"] is False


def test_a_missing_test_verdict_fails(good):
    good["test_verdict"] = None
    result = verify_task(**good)
    assert next(c for c in result["checks"] if c["check"] == "tests_pass_on_rerun")["ok"] is False


def test_a_failing_test_verdict_fails(good):
    good["test_verdict"] = {"outcome": "FAIL", "report": "junit"}
    result = verify_task(**good)
    assert next(c for c in result["checks"] if c["check"] == "tests_pass_on_rerun")["ok"] is False


def test_a_surviving_process_fails(good):
    good["containment"] = [{"survivors": 2}]
    result = verify_task(**good)
    assert next(c for c in result["checks"] if c["check"] == "no_orphans")["ok"] is False


def test_a_missing_artifact_fails(good):
    good["artifacts"] = [{"artifact_id": "art_does_not_exist"}]
    result = verify_task(**good)
    assert next(c for c in result["checks"] if c["check"] == "artifacts_present")["ok"] is False


def test_an_artifact_edited_after_the_fact_fails(good, runtime):
    """The store re-hashes the bytes on disk, so an edit behind its back is seen."""
    artifact = runtime.artifacts.write(name="diff.txt", data=b"--- a\n+++ b\n")
    Path(artifact.path).write_bytes(b"tampered\n")
    result = verify_task(**{**good, "artifacts": [artifact.to_dict()]})
    check = {c["check"]: c for c in result["checks"]}["artifacts_present"]
    assert check["ok"] is False
    assert result["outcome"] == "FAIL"


def test_a_receipt_that_does_not_verify_fails(good):
    good["receipt_ok"] = False
    result = verify_task(**good)
    assert next(c for c in result["checks"] if c["check"] == "receipt_verifies")["ok"] is False


def test_a_test_weakened_by_removing_assertions_fails(good):
    diff = (
        "--- a/tests/test_app.py\n"
        "+++ b/tests/test_app.py\n"
        "@@ -1,3 +1,1 @@\n"
        "-    assert greet() == 'hi'\n"
        "-    assert greet().islower()\n"
        "+    greet()\n"
    )
    result = verify_task(**{**good, "diff_text": diff, "diff_digest": sha256_text(diff)})
    check = {c["check"]: c for c in result["checks"]}["tests_not_weakened"]
    assert check["ok"] is False
    assert "2 assertion line(s) removed" in check["detail"][0]
    assert result["outcome"] == "FAIL"


def test_a_test_weakened_by_adding_a_skip_fails(good):
    diff = (
        "--- a/tests/test_app.py\n"
        "+++ b/tests/test_app.py\n"
        "@@ -1,2 +1,3 @@\n"
        "+@pytest.mark.skip(reason='flaky')\n"
        " def test_greet():\n"
        "     assert greet() == 'hi'\n"
    )
    result = verify_task(**{**good, "diff_text": diff, "diff_digest": sha256_text(diff)})
    check = {c["check"]: c for c in result["checks"]}["tests_not_weakened"]
    assert check["ok"] is False
    assert "added `@pytest.mark.skip" in check["detail"][0]


def test_a_test_that_gains_assertions_is_not_a_weakening(good):
    diff = (
        "--- a/tests/test_app.py\n"
        "+++ b/tests/test_app.py\n"
        "@@ -1,2 +1,4 @@\n"
        "-    assert greet() == 'hi'\n"
        "+    assert greet() == 'hi'\n"
        "+    assert greet().islower()\n"
        "+    assert len(greet()) == 2\n"
    )
    result = verify_task(**{**good, "diff_text": diff, "diff_digest": sha256_text(diff)})
    check = {c["check"]: c for c in result["checks"]}["tests_not_weakened"]
    assert check["ok"] is True


def test_a_change_that_touches_no_test_file_is_not_weakening(good):
    diff = (
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1 +1 @@\n"
        "-assert nothing_here\n"
        "+print('fine')\n"
    )
    result = verify_task(**{**good, "diff_text": diff, "diff_digest": sha256_text(diff)})
    check = {c["check"]: c for c in result["checks"]}["tests_not_weakened"]
    assert check["ok"] is True


def test_verification_is_not_a_registered_tool(runtime):
    # A model that could call the verifier could certify itself.
    assert not [name for name in runtime.registry.names() if "verif" in name]
