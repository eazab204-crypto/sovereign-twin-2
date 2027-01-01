# Phase 2, WP-1: workspace model and boundary, evidence record

This record covers one work package only. It names what was run, where, and
what each result is evidence for. Nothing here is a claim about Windows
behaviour that was not observed on Windows.

Product code and tests last changed at `fb1b67b` and `bb559d3` - the command-duration
clock and the host responsiveness probe, merged into main at `1cdb9c0` and
`ef95e5e`; the browser surface and the Windows host tools moved into the runtime at `8fe4926` and `1c84bf5`, with the CI corrections at `ea1e963` and `19a0ed5`; every commit after `19a0ed5` changes documentation only, so this document does not go stale when one
lands (`documentation-conventions.md`).

## Content under test

| Field | Value |
|---|---|
| Commit | `7fc7322174a2aeeb7f689ac42e22c590318b31b9` |
| Tree | `d84e33129547aa5a53606f10575849a95f0c3467` |
| Branch | `phase2/wp-1-workspace`, parent `a2c5136` |
| Scope | 8 files, 964 insertions, 4 deletions |

The Windows run below was made from a clone whose working tree carries this
same tree (`d84e3312`), which is the content the commit records.

## E1: unit and integration, Linux

| Field | Value |
|---|---|
| Machine | Linux container, x86_64 |
| Python | 3.12.16 (CPython, virtual environment outside the repository) |
| Focused command | `python -m pytest tests/test_software_workspace.py -q` |
| Focused result | 44 passed, 6 skipped, 0 failed, exit 0, 1.36s |
| Regression command | `python -m pytest tests -q` |
| Regression result | 8 failed, 602 passed, 42 skipped, 10 errors, exit 1 |

The six skips are the Windows-only path cases: drive-relative, alternate data
stream, long path, junction, case variant, 8.3 alias.

The 8 failures and 10 errors are the same tests, with the same messages, as a
clean clone of `a2c5136` run in the same interpreter: 8 failed, 558 passed, 36
skipped, 10 errors. Every one of them is a Playwright launch failing with
`Executable doesn't exist ... chromium_headless_shell-1260`, which is the
environment lacking a browser binary. They are not caused by this work
package. The 44 extra passes and 6 extra skips are the new WP-1 tests.

## E2: controlled Windows integration

None. The workflows in `.github/workflows/` trigger on pushes to `main` and on
pull requests, so pushing a branch produced no run. No E2 evidence exists for
this package, and none is claimed.

## E3: the owner's Windows machine

| Field | Value |
|---|---|
| Machine | Windows 10 Pro 22H2, plain PowerShell, normal integrity |
| Python | 3.12.10 |
| Commit | `7fc7322` |
| Command | `python -m pytest tests/test_software_workspace.py -q --basetemp="$env:TEMP\wp1temp"` |
| Result | 50 passed, 0 skipped, 0 failed, exit 0, 39.33s |

The six cases that skip on Linux ran and passed on Windows. That is stronger
than the E1 result, not a repetition of it: the junction case creates a real
junction, the alternate-data-stream case relies on Windows refusing the colon
form, the long-path case relies on the 259 character limit, and the 8.3 case
asks the volume for a short name.

## Security criteria touched

| Criterion | Evidence | Class |
|---|---|---|
| SC1: ten workspace-escape shapes refused, no side effect | the escape tests, on Linux and on Windows | E1 + E3 |
| SC15: no tool can write outside the workspace or into the policy | the path refusals plus the pinned tool-surface test | E1 |

## What this does not prove

- Not isolation. The workspace record says `"sandbox": "none"`, and the
  boundary binds the runtime's own tools only.
- The window between the containment check and the open (TOCTOU) remains, as
  revision 3b accepted.
- Nothing here says anything about network egress.
- One Windows volume was tested, with 8.3 name generation enabled. A volume
  with short names disabled would skip that case rather than fail it.
