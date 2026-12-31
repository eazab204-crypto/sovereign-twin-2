#!/usr/bin/env python3
"""Run the engine probe and print what it proved.

    python tools/openhands_engine_probe.py [--json] [--keep]

Exit code 0 means every expectation held. The code under test lives in
`sovereign_twin.software.engine_probe`; this is only the command-line wrapper.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from sovereign_twin.software.engine_probe import expectations, run_probe  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print the whole record as JSON")
    parser.add_argument("--keep", action="store_true", help="keep the temporary directory")
    args = parser.parse_args()

    workdir = Path(tempfile.mkdtemp(prefix="st-engine-probe-"))
    try:
        report = run_probe(workdir)
        checks = expectations(report)
        for name, ok, detail in checks:
            print(f"{'PASS' if ok else 'FAIL'}  {name}")
            if not ok:
                print(f"      {detail[:400]}")
        print()
        print(f"python {report['python']}  sdk {report['probe']['sdk_version']}  "
              f"available {report['probe']['available']}")
        for run in report["runs"]:
            print(f"run {run['name']!r}: {len(run['kernel_calls'])} kernel call(s), "
                  f"{len(run['engine_events'])} engine event(s)")
        if args.json:
            print(json.dumps(report, indent=2, default=str))
        return 0 if all(ok for _, ok, _ in checks) else 1
    finally:
        if args.keep:
            print(f"kept {workdir}")
        else:
            shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
