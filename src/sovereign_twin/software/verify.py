"""Independent verification: did this really happen?

The verifier reads the filesystem, the index and the artifact store. It does not
ask the agent, and it is not a registered tool, so a model cannot call it and
cannot manufacture a pass by saying so.

Nine checks, each named with the evidence that produced it:

1. every path the task claims is inside the workspace root;
2. everything staged was claimed by the task;
3. the recorded diff digest matches the diff it describes;
4. no path the owner had changed before the task is in the change set;
5. no test was weakened: no assertion line removed without a replacement, and no
   skip added, because a fix that passes by deleting the assertion is not a fix;
6. the tests passed on a re-run, with a parsed report behind the verdict - a
   task that ran no tests is recorded as making no claim about them, not as
   passing them;
7. the process tree a timed-out command left behind was verified gone - a
   confirmed survivor fails, and so does an unknown count;
8. every artifact the result names still verifies in the store;
9. the receipt verifies.
"""

from __future__ import annotations

import os
from pathlib import Path

from ..ids import sha256_text

PASS = "PASS"
FAIL = "FAIL"


def _inside(root: Path, relative: str) -> bool:
    key_root = os.path.normcase(os.path.normpath(str(root)))
    candidate = os.path.normcase(os.path.normpath(str(root / relative)))
    return candidate == key_root or candidate.startswith(key_root + os.sep)


#: What a test line has to contain to count as an assertion.
ASSERTION_MARKERS = ("assert ", "assert(", "pytest.raises", "self.assert", "self.assertEqual")

#: What counts as a new skip rather than a narrowing.
SKIP_MARKERS = ("@pytest.mark.skip", "@unittest.skip", "pytest.skip(", "unittest.skip(")


def _is_test_path(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return f"/{path}".find("/tests/") != -1 or name.startswith("test_") or name.endswith("_test.py")


def _weakened_tests(diff_text: str) -> list[str]:
    """Test lines a change removed without replacing, or a skip it added.

    The comparison is per test file and it is a count, not a keyword hunt: a fix
    that rewrites three assertions into four is a change, and a fix that turns
    three into one is a weakening. Adding a skip to a test that used to run is a
    weakening however many assertions stay.
    """
    added: dict[str, int] = {}
    removed: dict[str, int] = {}
    skips: list[str] = []
    current: str | None = None
    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            target = line[4:].strip()
            current = target[2:] if target.startswith("b/") else target
            continue
        if current is None or not _is_test_path(current):
            continue
        if line.startswith("-") and not line.startswith("---"):
            body = line[1:].strip()
            if any(marker in body for marker in ASSERTION_MARKERS):
                removed[current] = removed.get(current, 0) + 1
        elif line.startswith("+") and not line.startswith("+++"):
            body = line[1:].strip()
            if any(marker in body for marker in ASSERTION_MARKERS):
                added[current] = added.get(current, 0) + 1
            if any(body.startswith(marker) for marker in SKIP_MARKERS):
                skips.append(f"{current}: added `{body[:80]}`")
    findings = list(skips)
    for path, count in sorted(removed.items()):
        kept = added.get(path, 0)
        if count > kept:
            findings.append(
                f"{path}: {count} assertion line(s) removed and {kept} added"
            )
    return findings


#: Build and tool state that is not the task's work.
EPHEMERAL_DIRS = frozenset({
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".tox", ".venv", "node_modules", ".idea", ".vscode", ".hypothesis",
})

#: A manifest larger than this is not scanned; the caller is told so.
MAX_MANIFEST_FILES = 20000
MAX_MANIFEST_BYTES = 8 * 1024 * 1024


def scan_workspace(root: Path, *, max_files: int = MAX_MANIFEST_FILES,
                   max_bytes: int = MAX_MANIFEST_BYTES) -> dict:
    """A manifest of the workspace: relative path -> [size, mtime_ns].

    Cheap on purpose: it is taken before and after a task, so it must not hash a
    large tree twice. Directories that belong to a build or to a tool are
    skipped, because a task is not answerable for them.
    """
    root = Path(root)
    files: dict[str, list[int]] = {}
    truncated = False
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if name not in EPHEMERAL_DIRS)
        for name in sorted(filenames):
            if len(files) >= max_files:
                truncated = True
                break
            path = Path(dirpath) / name
            try:
                info = path.stat()
            except OSError:
                continue
            if info.st_size > max_bytes:
                continue
            try:
                relative = path.relative_to(root).as_posix()
            except ValueError:
                continue
            files[relative] = [info.st_size, info.st_mtime_ns]
        if truncated:
            break
    return {"root": str(root), "files": files, "truncated": truncated}


def _files_of(manifest) -> dict:
    """The file map of a manifest, whether a whole manifest or just its files."""
    if not isinstance(manifest, dict):
        return {}
    files = manifest.get("files")
    if isinstance(files, dict):
        return files
    return manifest


def manifest_difference(before: dict, after: dict) -> list[dict]:
    """Added, modified and deleted paths between two manifests."""
    before_files = _files_of(before)
    after_files = _files_of(after)
    changes = []
    for path in sorted(set(before_files) | set(after_files)):
        old, new = before_files.get(path), after_files.get(path)
        if old == new:
            continue
        status = "added" if old is None else ("deleted" if new is None else "modified")
        changes.append({"path": path, "status": status, "before": old, "after": new})
    return changes


def manifest_diff_text(changes: list[dict]) -> str:
    """The manifest difference as deterministic text, for hashing and for reading."""
    return "".join(
        f"{change['status']}\t{change['path']}\t{change.get('before')}\t{change.get('after')}\n"
        for change in changes
    )


def verify_read_only(*, changed: list[dict], artifacts=None, artifact_store=None) -> dict:
    """Verification for a task that claims no file changes.

    A task that only read, only asked a model, or only looked at a repository
    makes no claim about the filesystem, so it is checked against the one thing
    it could still get wrong: changing something and not saying so.
    """
    checks = [{"check": "no_unclaimed_changes", "ok": not changed, "detail": changed}]
    missing = []
    for artifact in artifacts or []:
        if artifact_store is None:
            missing.append({"artifact": artifact.get("artifact_id"), "reason": "no artifact store"})
            continue
        verified = artifact_store.verify(artifact["artifact_id"])
        if not verified.get("ok"):
            missing.append({"artifact": artifact.get("artifact_id"), "detail": verified})
    checks.append({"check": "artifacts_present", "ok": not missing, "detail": missing})
    ok = all(check["ok"] for check in checks)
    return {"ok": ok, "outcome": PASS if ok else FAIL, "checks": checks}


def verify_task(
    *,
    root: Path,
    claimed: list[str],
    staged: list[str],
    owner_paths: list[str] | None = None,
    diff_text: str | None = None,
    diff_digest: str | None = None,
    artifacts: list[dict] | None = None,
    artifact_store=None,
    test_verdict: dict | None = None,
    containment: list[dict] | None = None,
    receipt_ok: bool | None = None,
    require_tests: bool = True,
) -> dict:
    checks: list[dict] = []

    outside = [path for path in list(claimed) + list(staged) if not _inside(root, path)]
    checks.append({"check": "paths_inside_workspace", "ok": not outside, "detail": outside})

    unclaimed = [path for path in staged if path not in set(claimed)]
    checks.append({"check": "changes_claimed", "ok": not unclaimed, "detail": unclaimed})

    if diff_text is None or diff_digest is None:
        checks.append({"check": "diff_digest", "ok": False,
                       "detail": "no diff and digest were recorded for this task"})
    else:
        checks.append({"check": "diff_digest", "ok": sha256_text(diff_text) == diff_digest,
                       "detail": "recomputed from the recorded diff"})

    owner = set(owner_paths or [])
    touched = sorted(owner.intersection(set(claimed) | set(staged)))
    checks.append({"check": "owner_work_untouched", "ok": not touched, "detail": touched})

    weakened = _weakened_tests(diff_text or "")
    checks.append({"check": "tests_not_weakened", "ok": not weakened, "detail": weakened})

    if test_verdict is None:
        if require_tests:
            checks.append({"check": "tests_pass_on_rerun", "ok": False,
                           "detail": "no test verdict was recorded"})
        else:
            # A task that ran no tests makes no claim about them. Recording that
            # honestly is not the same as passing a test check: the detail says
            # the check did not apply, and the caller asked for this.
            checks.append({"check": "tests_pass_on_rerun", "ok": True,
                           "detail": {"applicable": False,
                                      "reason": "this task ran no tests, so it makes no claim about them"}})
    else:
        checks.append({"check": "tests_pass_on_rerun",
                       "ok": test_verdict.get("outcome") == PASS and test_verdict.get("report") == "junit",
                       "detail": test_verdict})

    # Only a termination record carries a survivor state. A run that never
    # terminated anything makes no claim and needs none; a run that did must
    # show a verified zero. Unknown is a third outcome, and it is not a pass:
    # accepting it is how "we could not tell" becomes "nothing survived".
    terminated = [entry for entry in (containment or [])
                  if "survivors_state" in entry or entry.get("survivors") is not None]
    confirmed = [entry for entry in terminated
                 if entry.get("survivors") not in (0, None)
                 or entry.get("survivors_state") == "survivors"]
    unknown = [entry for entry in terminated
               if entry.get("survivors") is None and entry.get("survivors_state") != "survivors"]
    checks.append({"check": "no_orphans", "ok": not confirmed and not unknown,
                   "detail": {"survivors": confirmed, "unknown": unknown}})

    missing = []
    for artifact in artifacts or []:
        if artifact_store is None:
            missing.append({"artifact": artifact.get("artifact_id"), "reason": "no artifact store"})
            continue
        verified = artifact_store.verify(artifact["artifact_id"])
        if not verified.get("ok"):
            missing.append({"artifact": artifact.get("artifact_id"), "detail": verified})
    checks.append({"check": "artifacts_present", "ok": not missing, "detail": missing})

    checks.append({"check": "receipt_verifies", "ok": bool(receipt_ok),
                   "detail": "the receipt service verified the record" if receipt_ok else "no verified receipt"})

    return {"ok": all(check["ok"] for check in checks), "outcome": PASS if all(c["ok"] for c in checks) else FAIL,
            "checks": checks}
