"""Independent verification: did this really happen?

The verifier reads the filesystem, the index and the artifact store. It does not
ask the agent, and it is not a registered tool, so a model cannot call it and
cannot manufacture a pass by saying so.

Eight checks, each named with the evidence that produced it:

1. every path the task claims is inside the workspace root;
2. everything staged was claimed by the task;
3. the recorded diff digest matches the diff it describes;
4. no path the owner had changed before the task is in the change set;
5. the tests passed on a re-run, with a parsed report behind the verdict;
6. no process survived a timed-out command;
7. every artifact the result names still verifies in the store;
8. the receipt verifies.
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

    if test_verdict is None:
        checks.append({"check": "tests_pass_on_rerun", "ok": False, "detail": "no test verdict was recorded"})
    else:
        checks.append({"check": "tests_pass_on_rerun",
                       "ok": test_verdict.get("outcome") == PASS and test_verdict.get("report") == "junit",
                       "detail": test_verdict})

    survivors = [entry for entry in (containment or []) if entry.get("survivors") not in (0, None)]
    checks.append({"check": "no_orphans", "ok": not survivors, "detail": survivors})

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
