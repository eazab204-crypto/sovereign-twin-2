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
6. the tests passed on a re-run, with a parsed report behind the verdict;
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
        checks.append({"check": "tests_pass_on_rerun", "ok": False, "detail": "no test verdict was recorded"})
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
