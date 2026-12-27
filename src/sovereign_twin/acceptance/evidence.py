"""Evidence collection for the release gate: is this artifact the right artifact?

The gate in ``gate.py`` decides whether a capability passed. This module decides
something narrower and earlier: whether a downloaded artifact is evidence for the
commit being released at all. The two are deliberately separate. A gate that
accepted a report because it had the expected filename would be trusting the
filesystem instead of the source, and a stale artifact from an earlier commit looks
exactly like a fresh one.

What is checked, in order, and each failure is fatal:

1. the artifact directory and the report file exist;
2. the report parses as a JSON object;
3. its ``commit`` is the release candidate's SHA, not a prefix, not another commit;
4. the workflow run that produced it ran on that same SHA, when the caller can say;
5. it carries the capability entry the gate is about to look for.

Nothing here decides PASS or FAIL. A report that fails its own tests is valid
evidence of a failure, and the gate is what refuses it.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HOST_CAPABILITY = "windows_host_agent"
REPORT_NAME = "host-acceptance.json"


class EvidenceError(Exception):
    """An artifact that cannot be used as evidence, with the reason it cannot."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise EvidenceError(message)


def _normalise(sha: str | None) -> str:
    return (sha or "").strip().lower()


def validate_host_evidence(*, sha: str, artifact_dir: str | Path,
                           run_sha: str | None = None, run_id: str | None = None,
                           capability: str = HOST_CAPABILITY) -> dict:
    """Return the parsed report, or raise ``EvidenceError`` saying why not."""
    candidate = _normalise(sha)
    _require(len(candidate) == 40 and all(c in "0123456789abcdef" for c in candidate),
             f"the release candidate SHA is not a full 40-character commit id: {sha!r}")

    directory = Path(artifact_dir)
    _require(directory.is_dir(), f"no artifact directory at {directory}")
    report_path = directory / REPORT_NAME
    _require(report_path.is_file(), f"the artifact has no {REPORT_NAME} in {directory}")

    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EvidenceError(f"{REPORT_NAME} is not valid JSON: {exc}") from exc
    _require(isinstance(report, dict), f"{REPORT_NAME} is not a JSON object")

    reported = _normalise(report.get("commit"))
    _require(bool(reported), f"{REPORT_NAME} does not say which commit it is for")
    _require(reported == candidate,
             f"{REPORT_NAME} is for commit {reported}, not the release candidate {candidate}")

    if run_sha is not None:
        runner = _normalise(run_sha)
        _require(bool(runner), "the workflow run did not report a head SHA")
        _require(runner == candidate,
                 f"the workflow run ran on {runner}, not the release candidate {candidate}")

    capabilities = report.get("capabilities")
    _require(isinstance(capabilities, list) and bool(capabilities),
             f"{REPORT_NAME} carries no capabilities")
    names = [entry.get("name") for entry in capabilities if isinstance(entry, dict)]
    _require(capability in names,
             f"{REPORT_NAME} has no {capability!r} capability; it carries {names}")
    if run_id is not None:
        report.setdefault("evidence", {})["workflow_run_id"] = str(run_id)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sovereign-twin-host-evidence",
        description="validate a downloaded host acceptance artifact against a commit")
    parser.add_argument("--sha", required=True, help="the release candidate commit")
    parser.add_argument("--artifact-dir", required=True, help="where the artifact was downloaded")
    parser.add_argument("--run-sha", default=None, help="the head SHA the workflow run reports")
    parser.add_argument("--run-id", default=None, help="the workflow run id, recorded in the report")
    parser.add_argument("--out", default=None, help="where to write the validated report")
    args = parser.parse_args(argv)

    try:
        report = validate_host_evidence(sha=args.sha, artifact_dir=args.artifact_dir,
                                        run_sha=args.run_sha, run_id=args.run_id)
    except EvidenceError as exc:
        print(f"evidence rejected: {exc}", file=sys.stderr)
        return 3

    payload = json.dumps(report, indent=2, sort_keys=True)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":  # pragma: no cover - process entry
    raise SystemExit(main())
