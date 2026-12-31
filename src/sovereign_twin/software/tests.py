"""Turning "I ran the tests" into a verdict that can be checked.

Five outcomes and no sixth: PASS, FAIL, INCOMPLETE, SKIPPED, NOT RUN. The one
that matters most is the one that is not there: a collection error, a timeout or
a missing report is never PASS, because "the suite did not tell us" and "the
suite said yes" are different facts and only one of them is evidence.

The verdict comes from an exit code plus a report the runner actually wrote. A
zero exit code with no report is INCOMPLETE, not PASS.
"""

from __future__ import annotations

import xml.etree.ElementTree as ElementTree
from pathlib import Path

PASS = "PASS"
FAIL = "FAIL"
INCOMPLETE = "INCOMPLETE"
SKIPPED = "SKIPPED"
NOT_RUN = "NOT RUN"

OUTCOMES = (PASS, FAIL, INCOMPLETE, SKIPPED, NOT_RUN)

#: pytest's own exit codes. 1 means tests failed; everything else that is not 0
#: means the run itself did not produce a usable verdict.
PYTEST_USAGE_ERROR = 4
PYTEST_NO_TESTS = 5


def parse_junit(path: Path) -> dict:
    """Read a JUnit XML report into counts and identifiers, or say it is unusable."""
    try:
        tree = ElementTree.parse(path)
    except (OSError, ElementTree.ParseError) as exc:
        return {"ok": False, "reason": f"the report could not be read: {exc}"}
    root = tree.getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    if not suites:
        return {"ok": False, "reason": "the report contains no testsuite"}
    totals = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    failed_ids: list[str] = []
    skipped_ids: list[str] = []
    for suite in suites:
        for key in totals:
            totals[key] += int(float(suite.get(key) or 0))
        for case in suite.iter("testcase"):
            identifier = f"{case.get('classname', '')}::{case.get('name', '')}".strip(":")
            if case.find("failure") is not None or case.find("error") is not None:
                failed_ids.append(identifier)
            elif case.find("skipped") is not None:
                skipped_ids.append(identifier)
    return {"ok": True, "totals": totals, "failed": failed_ids, "skipped": skipped_ids}


def parse_failed_from_output(text: str) -> list[str]:
    """The node ids pytest prints as FAILED lines, when there is no report."""
    identifiers = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("FAILED ") or stripped.startswith("ERROR "):
            identifier = stripped.split(" ", 1)[1].split(" - ")[0].strip()
            if identifier:
                identifiers.append(identifier)
    return identifiers


def classify(*, exit_code: int | None, report: dict | None, stdout: str = "", stderr: str = "",
             timed_out: bool = False, cancelled: bool = False, configured: bool = True,
             reason: str = "") -> dict:
    """One of the five outcomes, with the evidence that produced it."""
    if not configured:
        return {"outcome": NOT_RUN, "reason": reason or "no test command is configured"}
    if cancelled:
        return {"outcome": INCOMPLETE, "reason": "the run was cancelled before it finished"}
    if timed_out:
        return {"outcome": INCOMPLETE, "reason": "the run exceeded its deadline"}
    if report is None or not report.get("ok"):
        detail = (report or {}).get("reason", "the run produced no report")
        # A failing run with no report is still a failure we can see in its
        # output; a passing run with no report is not evidence of anything.
        if exit_code == 1:
            failed = parse_failed_from_output(stdout + stderr)
            if failed:
                return {"outcome": FAIL, "reason": detail, "failed": failed, "evidence": "output"}
        return {"outcome": INCOMPLETE, "reason": detail}
    totals = report["totals"]
    executed = totals["tests"] - totals["skipped"]
    if exit_code == 0:
        if totals["tests"] == 0:
            return {"outcome": INCOMPLETE, "reason": "the report contains no tests", "totals": totals}
        if executed == 0:
            return {"outcome": SKIPPED, "reason": "every test was skipped",
                    "totals": totals, "skipped": report["skipped"]}
        return {"outcome": PASS, "totals": totals, "report": "junit"}
    if exit_code == 1:
        return {"outcome": FAIL, "totals": totals, "failed": report["failed"], "report": "junit"}
    if exit_code in (PYTEST_USAGE_ERROR, PYTEST_NO_TESTS):
        return {"outcome": INCOMPLETE, "reason": f"the runner exited {exit_code}; the run never executed",
                "totals": totals}
    return {"outcome": INCOMPLETE, "reason": f"the runner exited {exit_code}", "totals": totals}
