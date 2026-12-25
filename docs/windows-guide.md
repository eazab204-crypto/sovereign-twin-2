# Windows installation and execution guide

Target environment: Windows 10 Pro 22H2, Intel Core i7-8665U, 16 GB RAM, Python
3.12.x. No administrator rights, no Docker, no WSL2.

**Measured, not asserted.** The full suite and the acceptance scenario now run
on a real Windows machine in CI: `windows-2022`, Python 3.12.10, SQLite 3.49.1,
git 2.56.1.windows.2. Result: **145 tests passed, 0 failed, 0 skipped, 0 errors in
7.306 s**, and the acceptance scenario, including the child-process crash, exited
0 with its evidence in the log.

Run: https://github.com/eazab204-crypto/sovereign-twin-2/actions/runs/51772526483

The steps below are still the ones to follow on the target laptop, which is the
one surface CI does not cover: same Windows major version, but his own Python
install, his own antivirus and his own disk. If a step fails there, that is a
defect to report.

## Install

```powershell
# 1. A virtual environment (no administrator rights needed)
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1

# If PowerShell refuses to run the activation script:
#   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

# 2. Dependencies
python -m pip install --upgrade pip
pip install -r requirements-dev.txt

# 3. Check it
python -V
python -c "import sqlite3; print(sqlite3.sqlite_version)"
python -m pytest tests -q
```

`tzdata` is in `requirements.txt` on purpose: Windows has no system IANA
timezone database, so `zoneinfo` needs it. Without it, opening a kernel with a
local timezone raises a clear error telling you to install it.

## Run the acceptance scenario

```powershell
python -m st.runtime.demo --db .\data\st.db
```

It prints JSON evidence: the task lifecycle, the deduplicated retry, the approval
that blocked a spend, the child process that died mid-transfer, the
reconciliation, the integrity check, the tampered event and the receipt. The
database file is created if it does not exist.

Skip the child-process crash with `--no-crash` if you only want the rest.

## Run the tests

```powershell
python -m pytest tests -q            # all 145
python -m pytest tests -q -k crash   # the crash-recovery tests only
python -m pytest tests -v            # one line per test
```

The crash tests start a real child process that calls `os._exit`. That works on
Windows, but some antivirus products slow process creation; if a test times out,
raise the timeout in `tests/test_crash_recovery.py` rather than skipping the
test.

## Where things live

| Item | Path |
|---|---|
| Database (events, tasks, operations, receipts) | the `--db` path you pass, default `%TEMP%\st-phase0-demo.db` for the demo |
| Backups | `Database.backup_to(path)` writes a consistent copy with `VACUUM INTO` |
| Nothing else | there are no logs on disk, no cache directory and no service to install |

## Platform notes

- **Paths** are built with `pathlib` everywhere. No POSIX-only module is
  imported; `tests/test_windows_compat.py` fails the build if one appears.
- **Processes**: the crash tests use `subprocess` and `os._exit`, both available
  on Windows. No `fork`.
- **Signals**: no POSIX signals. `SIGKILL` is not used.
- **File locking**: only SQLite's own locking. No `fcntl`, no lock files.
- **Console encoding**: the demo prints ASCII-safe JSON. If your console mangles
  non-ASCII output, `chcp 65001` fixes it; the JSON itself is UTF-8.
- **Python 3.10 vs 3.12**: the code targets 3.10+ and uses no 3.11-only syntax,
  so 3.12 is expected to behave identically. The suite has not been executed on
  3.12 in this build box because only 3.10 was available.

## Verifying a claim rather than trusting it

```powershell
python -m pytest tests -q --junit-xml results.xml
```

The XML gives per-test pass and fail counts, which is what
`docs/test-report.md` quotes.
