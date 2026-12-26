"""The host's own acceptance capability (T10).

The Phase 0 gate aggregates capability reports into one release decision, and
its list of capabilities lives in a Phase 0 file that A17 keeps byte-identical.
So the host cannot add a row to that list. What it can do, additively, is produce
a gate-shaped report for its own capability and refuse to pass when the native
tests did not actually run.

The rule this encodes: a run where every native test was skipped is not a pass.
A run with no native tests collected is not a pass. Only tests that executed, and
none of which failed, produce PASS.

    python -m sovereign_twin.host.acceptance --junit native.xml --out host.json

The report is shaped like the Phase 0 ones (``{"job": ..., "capabilities": [...]}``)
so it can be handed to the existing aggregator once the owner authorizes the
capability to be registered there.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from xml.etree import ElementTree

CAPABILITY = "windows_host_agent"
JOB = "host"


def summarise_junit(path: str | Path) -> dict:
    """Count what actually happened in a JUnit XML report."""
    tree = ElementTree.parse(path)
    root = tree.getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    tests = failures = errors = skipped = 0
    names: list[str] = []
    for suite in suites:
        tests += int(suite.get("tests", 0) or 0)
        failures += int(suite.get("failures", 0) or 0)
        errors += int(suite.get("errors", 0) or 0)
        skipped += int(suite.get("skipped", 0) or 0)
        for case in suite.iter("testcase"):
            names.append(case.get("name") or "")
    executed = max(0, tests - skipped)
    return {"tests": tests, "executed": executed, "failures": failures,
            "errors": errors, "skipped": skipped, "names": names}


def capability(summary: dict, *, commit: str | None = None) -> dict:
    """PASS only when native tests executed and none of them failed."""
    if summary["tests"] == 0:
        status, detail = "FAIL", "no native tests were collected, so nothing was proven"
    elif summary["executed"] == 0:
        status, detail = "FAIL", "every native test was skipped, so nothing was proven"
    elif summary["failures"] or summary["errors"]:
        status, detail = ("FAIL", f"{summary['failures']} failed and {summary['errors']} errored "
                                  f"of {summary['executed']} executed")
    else:
        status, detail = ("PASS", f"{summary['executed']} native tests executed and passed, "
                                  f"{summary['skipped']} skipped")
    return {
        "job": JOB,
        "commit": commit,
        "capabilities": [{
            "name": CAPABILITY,
            "status": status,
            "detail": detail,
            "job": JOB,
            "evidence": "tests/test_host_native.py",
            "required": True,
            "group": "platform",
            "counts": {key: summary[key] for key in ("tests", "executed", "failures", "errors", "skipped")},
        }],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sovereign-twin-host-acceptance",
                                     description="turn a native test report into a host capability")
    parser.add_argument("--junit", required=True, help="JUnit XML written by pytest")
    parser.add_argument("--out", default=None, help="where to write the gate-shaped report")
    parser.add_argument("--commit", default=None, help="the commit this ran on")
    args = parser.parse_args(argv)

    summary = summarise_junit(args.junit)
    report = capability(summary, commit=args.commit)
    payload = json.dumps(report, indent=2, sort_keys=True)
    if args.out:
        Path(args.out).write_text(payload + "\n", encoding="utf-8")
    print(payload)
    status = report["capabilities"][0]["status"]
    return 0 if status == "PASS" else 3


if __name__ == "__main__":  # pragma: no cover - process entry
    raise SystemExit(main())
