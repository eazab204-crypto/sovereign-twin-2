# Phase 2, test evidence

Every number here was produced by running the command it names, on the commit it
names. Nothing is carried over from an earlier run.

## Windows CI, at `9541263` and `2071b6f`: the E2 evidence

The workflow's runners were assigned for the first time on 30 December. Two runs
completed green on both pools:

| Run | Commit | windows-2022 | windows-2025 |
|---|---|---|---|
| 52842739523 | `9541263` | 841 passed, 42 skipped, 0 failed | 841 passed, 42 skipped, 0 failed |
| 52847425889 | `2071b6f` | 841 passed, 42 skipped, 0 failed | 841 passed, 42 skipped, 0 failed |

The first assigned run, at `5d2dd4d`, failed on one test - a fixture that relied
on a machine having a global git identity, which a fresh runner does not - and
that is repaired at `4490989`. Every later run is green on both pools, and the
work-package step (`pytest tests -q -k software`) is green in each of them.

## What makes a run evidence

A run is evidence for the tree it imported, not for the tree it collected from.
`tests/test_install_matches_checkout.py` asserts that the imported package is
the checkout the tests came from, because the second Windows run after the
repairs reported four failures that were the pre-repair code: the tests were new
and the installed package was not.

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

## Native Windows, the full suite at `2caacf1`: the E3 evidence for Phase 2

| Field | Value |
|---|---|
| Machine | the owner's laptop, Windows 10 Pro 22H2 |
| Python | 3.12.10, the venv holding the editable install |
| Commit | `2caacf1` |
| Command | `python -m pytest tests -q --basetemp="$env:TEMP\st-phase2c-tmp"` |
| Result | **821 passed, 40 skipped, 0 failed, 343s** |

Run by the owner himself, at our request, because GitHub's Windows runners were
never assigned: six workflow runs were created on this branch and every job
stayed queued with no runner, on both labels, while GitHub reported Actions
operational.

It settles, on the real kernel, what the Linux suite could only test against
fakes: the Job Object is created, the child is assigned, the assignment is
verified, and a deadline expiry terminates the tree through
`TerminateJobObject` (`signal_sent == "job object terminate"`). It also runs and
passes every Windows-only case in the software packages that Linux skips:
junctions and reparse points, alternate data streams, the 259-character limit,
case variants, 8.3 aliases, a locked file, a read-only file, a repository path
with spaces and Arabic characters, and the PowerShell-backed shell.

One defect surfaced in that run as a warning rather than a failure: child output
was decoded with the Windows ANSI code page, so a UTF-8 hit, diff or path killed
subprocess's reader thread and took the output with it. It is repaired at
`3efeced` and that repair is Linux-proven only.

The runs that led there, for the record: `d2b08f2` (14 failed, 793 passed, 39
skipped, 345s), `97b87a4` (1 failed, 816 passed, 40 skipped, 336s), both
diagnosed and repaired in `c5414fb`, `bba80c1` and `abab740`.

## The suite after the acceptance matrix, at `45d2ec7`

| Command | Result |
|---|---|
| `python -m pytest tests -q` | 8 failed, 812 passed, 49 skipped, 10 errors |

The failure set is the clean-baseline one, unchanged. This tree adds the
acceptance matrix and the five tests it found missing (a weakened test, a write
killed mid-flight, an approval that exists only as text, an artifact edited after
the fact, and `network_used` never `none`), plus the ninth verification check
that three of them prove.

## The suite after the UTF-8 repair, at `3efeced`

| Command | Result |
|---|---|
| `python -m pytest tests -q` | 8 failed, 801 passed, 49 skipped, 10 errors |

The failure set is the clean-baseline one, unchanged.

## The suite after the termination repair, at `abab740`

| Command | Result |
|---|---|
| `python -m pytest tests -q` | 8 failed, 794 passed, 49 skipped, 10 errors |

The failure set is the clean-baseline one, unchanged. Windows at `97b87a4`, on
the owner's machine, gave 1 failed, 816 passed, 40 skipped, 336s: the Job Object
was created and the child assigned, and only the deadline path still reported
`taskkill /T`. `abab740` is that repair and has not been run on Windows.

## The suite after the Windows repairs, at `bba80c1`

| Command | Result |
|---|---|
| `python -m pytest tests -q` | 8 failed, 790 passed, 49 skipped, 10 errors |

At `c5414fb`, the first repair commit, the same suite gave 8 failed, 788 passed,
50 skipped, 10 errors. `bba80c1` corrects the Job Object fix in that commit: the
controller now opens its own process handle instead of being handed Popen's,
because it closes what it holds. One Windows-only test was replaced by two
fake-based ones, which is the one skip less.

The 18 failures and errors are the same set, test for test and message for
message, that a clean clone of `a2c5136` produces in this environment: the
Playwright launches that need a browser binary this container does not have
(`Executable doesn't exist ... chromium_headless_shell-1260`). Nothing Phase 2
touches is in that set.

Compared with `c99fb30`: 9 more passes and 1 more skip. The skip is the POSIX
mode assertion, which is now honest about NTFS; the extra passes are the tests
added by the repairs (three CRLF-preservation cases, the mode invariant, the two
byte-exact git stdin cases, and the Job Object handle wiring).

## Native Windows, the full suite at `d2b08f2`

The owner ran the whole suite on his machine (Windows 10 Pro 22H2, Python
3.12.10, plain PowerShell): **14 failed, 793 passed, 39 skipped, 345s**. This is
the first E3 evidence for WP-2 through WP-13, and it is evidence of failure: 14
tests named 13 real defects and one platform limit. All 14 are diagnosed in
`phase2-known-limitations.md` and repaired at `c5414fb`, which has not yet been
run on Windows.

## Native Windows, WP-1

The one package with E3 evidence. On the owner's machine (Windows 10 Pro 22H2,
Python 3.12.10, plain PowerShell at normal integrity) at `7fc7322`:

`python -m pytest tests/test_software_workspace.py -q` gave **50 passed, 0
skipped, 0 failed, 39.33s**. The six cases that skip on Linux (junction,
alternate data stream, long path, case variant, drive-relative, 8.3 alias) ran
and passed there.

## Native Windows, WP-2 onwards, per package

None. The full-suite run above covers the packages collectively; the
per-package Windows runs do not exist. Eight CI runs were created and pushed,
and none was assigned a runner.

## What this evidence does not cover

- No passing E3 evidence for WP-2 through WP-13: the one Windows run that exists
  is the run that found the 14 failures, and the repairs it led to are proven on
  Linux only.
- No real OpenHands SDK run: the bridge is tested against a stub.
- No network observation: `network_used` is `unknown` by design.
