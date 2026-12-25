#!/usr/bin/env bash
# Run the Phase 0 acceptance checks on Linux or macOS.
# Usage:  ./scripts/run_acceptance.sh

set -euo pipefail

echo "Python: $(python3 -V)"
echo "SQLite: $(python3 -c 'import sqlite3; print(sqlite3.sqlite_version)')"

echo
echo "== Installing dependencies =="
python3 -m pip install --quiet --upgrade pip
python3 -m pip install --quiet -r requirements-dev.txt

echo
echo "== Test suite =="
python3 -m pytest tests -q --junit-xml=results.xml

echo
echo "== Acceptance scenario =="
python3 -m st.runtime.demo --db ./data/st.db

echo
echo "Done. results.xml has the per-test counts."
