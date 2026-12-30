# Phase 2, test evidence

Every number here was produced by running the command it names, on the commit it
names. Nothing is carried over from an earlier run.

## The environment

| Field | Value |
|---|---|
| Machine | Linux container, x86_64 |
| Python | 3.12.16 (CPython, virtual environment outside the repository) |
| Install | `pip install -r requirements-dev.txt`, `pip install -e .` |
| Branch | `phase2` |

## The suite at `c99fb30`

| Command | Result |
|---|---|
| `python -m pytest tests -q` | 8 failed, 779 passed, 49 skipped, 10 errors |

The 8 failures and 10 errors are the same tests, with the same messages, as a
clean clone of `a2c5136` run in the same interpreter (8 failed, 558 passed, 36
skipped, 10 errors). All 18 are Playwright launches failing with `Executable
doesn't exist ... chromium_headless_shell-1260`: this environment has no browser
binary. They are not caused by Phase 2 and they are not fixed by it.

The 221 extra passes are the Phase 2 tests. The 13 extra skips are the
Windows-only cases.

## Per work package, at its own commit

| Package | Commit | Focused command | Result |
|---|---|---|---|
| WP-1 workspace and boundary | `7fc7322` | `pytest tests/test_software_workspace.py -q` | 44 passed, 6 skipped |
| WP-2 read tools | `9140423` | `pytest tests/test_software_read.py -q` | 29 passed, 1 skipped |
| WP-3 write and edit tools | `f78e40d` | `pytest tests/test_software_write.py -q` | 23 passed, 2 skipped |
| WP-4 delete and sensitive read | `66c2c10` | `pytest tests/test_software_destructive.py -q` | 14 passed, 1 skipped |
| WP-5 command engine | `22abe44` | `pytest tests/test_software_commands.py -q` | 22 passed, 2 skipped |
| WP-6 argument policy | `a7a37d5` | `pytest tests/test_software_command_policy.py -q` | 18 passed |
| WP-7 git read tools | `4053872` | `pytest tests/test_software_git_read.py -q` | 13 passed, 1 skipped |
| WP-8 git write tools | `c6c74bd` | `pytest tests/test_software_git_write.py -q` | 10 passed |
| `git apply` | `1344f88` | `pytest tests/test_software_git_apply.py -q` | 6 passed |
| WP-9 test execution | `d7af8b7` | `pytest tests/test_software_tests.py -q` | 16 passed |
| WP-10 independent verification | `03df417` | `pytest tests/test_software_verify.py -q` | 11 passed |
| WP-11 engine bridge | `a2679c8` | `pytest tests/test_software_engine.py -q` | 7 passed |
| WP-13 acceptance harness | `c99fb30` | `pytest tests/test_phase2_acceptance.py -q` | 4 passed |

## Native Windows, WP-1

The one package with E3 evidence. On the owner's machine (Windows 10 Pro 22H2,
Python 3.12.10, plain PowerShell at normal integrity) at `7fc7322`:

`python -m pytest tests/test_software_workspace.py -q` gave **50 passed, 0
skipped, 0 failed, 39.33s**. The six cases that skip on Linux (junction,
alternate data stream, long path, case variant, drive-relative, 8.3 alias) ran
and passed there.

## Native Windows, WP-2 onwards

None. See `phase2-known-limitations.md`: eight CI runs, zero runners assigned.

## What this evidence does not cover

- No E2 or E3 evidence for WP-2 through WP-13.
- No real OpenHands SDK run: the bridge is tested against a stub.
- No network observation: `network_used` is `unknown` by design.
