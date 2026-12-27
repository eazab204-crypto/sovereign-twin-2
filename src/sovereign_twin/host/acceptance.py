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

The second rule is about posture rather than tests. The design forbids an elevated
host, and an elevated host has no target above it, so a run collected from one can
never exercise the integrity boundary. Every report therefore records the host's
own integrity level, and a run offered as owner-machine evidence is refused when
that level is elevated. The tests can be green and the boundary still unproven;
saying both is the point.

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


def posture(host_integrity: str | None) -> dict:
    """What a run at this integrity level can and cannot establish.

    The boundary this project claims is "the host refuses a target above itself".
    An elevated host has nothing above it on an ordinary desktop, so the refusal
    cannot be exercised from there, whatever the tests say.
    """
    level = host_integrity or "unknown"
    if level == "medium":
        establishes, detail = True, (
            "the host is at medium integrity, so an elevated target sits above it and "
            "the integrity boundary can be exercised")
    elif level in ("high", "system"):
        establishes, detail = False, (
            f"the host is at {level!r} integrity, which the design forbids: no target "
            "sits above it, so this run cannot establish the integrity boundary")
    else:
        establishes, detail = False, (
            "the host's own integrity level could not be read, so this run cannot "
            "establish the integrity boundary")
    return {"host_integrity": level, "establishes_integrity_boundary": establishes,
            "detail": detail}


def capability(summary: dict, *, commit: str | None = None,
               host_integrity: str | None = None,
               claim: str | None = None) -> dict:
    """PASS only when native tests executed and none of them failed.

    ``claim="owner_machine"`` says this run is being offered as owner-machine
    evidence. Such a claim is refused from an elevated host, because that host
    cannot establish the integrity boundary no matter how green the tests are.
    """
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

    run_posture = posture(host_integrity)
    if claim == "owner_machine" and not run_posture["establishes_integrity_boundary"]:
        status = "FAIL"
        detail = (f"offered as owner-machine evidence, but refused: "
                  f"{run_posture['detail']}")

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
            "posture": run_posture,
            "claim": claim,
        }],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sovereign-twin-host-acceptance",
                                     description="turn a native test report into a host capability")
    parser.add_argument("--junit", required=True, help="JUnit XML written by pytest")
    parser.add_argument("--out", default=None, help="where to write the gate-shaped report")
    parser.add_argument("--commit", default=None, help="the commit this ran on")
    parser.add_argument("--claim-owner-machine", action="store_true",
                        help="this run is offered as owner-machine evidence; refused "
                             "when the host itself is elevated")
    args = parser.parse_args(argv)

    from . import integrity

    summary = summarise_junit(args.junit)
    report = capability(summary, commit=args.commit,
                        host_integrity=integrity.own_level(),
                        claim="owner_machine" if args.claim_owner_machine else None)
    payload = json.dumps(report, indent=2, sort_keys=True)
    if args.out:
        Path(args.out).write_text(payload + "\n", encoding="utf-8")
    print(payload)
    status = report["capabilities"][0]["status"]
    return 0 if status == "PASS" else 3


if __name__ == "__main__":  # pragma: no cover - process entry
    raise SystemExit(main())
