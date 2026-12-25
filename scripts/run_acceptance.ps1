# Run the Phase 0 acceptance checks on Windows.
# Usage:  powershell -ExecutionPolicy Bypass -File .\scripts\run_acceptance.ps1

$ErrorActionPreference = "Stop"

Write-Host "Python:" (python -V)
Write-Host "SQLite:" (python -c "import sqlite3; print(sqlite3.sqlite_version)")

Write-Host "`n== Installing dependencies =="
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements-dev.txt

Write-Host "`n== Test suite =="
python -m pytest tests -q --junit-xml=results.xml
if ($LASTEXITCODE -ne 0) { Write-Error "tests failed"; exit 1 }

Write-Host "`n== Acceptance scenario =="
python -m st.runtime.demo --db .\data\st.db
if ($LASTEXITCODE -ne 0) { Write-Error "demo failed"; exit 1 }

Write-Host "`nDone. Evidence is above; results.xml has the per-test counts."
