# Phase 2, final remediation

Three findings from the external review, closed where the code was wrong, with
the regression tests that hold them closed. This report says what was measured,
on which commit, on which platform, and what is still unverified.

Product code and tests last changed at `fb1b67b`, `bb559d3` and `8286bdc` - the
command-duration clock, the host responsiveness probe, and verification bound to a
task's diff with one receipt per run - merged into main at `1cdb9c0`, `ef95e5e` and
`70b1bb4`; the browser surface and the Windows host tools moved into the runtime at `8fe4926` and `1c84bf5`, with the CI corrections at `ea1e963` and `19a0ed5`; every commit after `19a0ed5` changes documentation only.

Two earlier commits are the subject of this report and are history, not the
current state: `4321ea9` carried the three corrections the external review asked
for, and `cda8fa2` fixed two defects in the tests those corrections added that
the Windows pools found (a missing repository identity, and a tab in a file name,
which Windows cannot create). Two further remediations landed after them, and
they are section E below: `fb1b67b`, the command-duration clock, and `bb559d3`,
the host responsiveness probe. The commit that carries this text adds
documentation only, so this document does not go stale when a later one lands
(`documentation-conventions.md`).

## A. Executive summary

| Finding | Severity | Status | Evidence |
|---|---|---|---|
| FIX-1: git command policy bypass through global options, and no coverage of destructive git forms | P1 | **Fixed** | 32 denied command lines, 15 allowed ones, and a test that a denied command never reaches process creation (`tests/test_git_command_policy.py`) |
| FIX-2: git filenames split on whitespace, corrupting ownership and change-set checks | P2 | **Fixed** | 10 tests against real repositories: spaces, a directory with a space, Unicode, a tab, mixed sets, exact commit names, and the owner-dirty refusal (`tests/test_software_git_paths.py`) |
| FIX-3: survivor detection counted the original pid, and unknown was accepted as zero | P1 | **Fixed and measured on both platforms** | Real process tests on Linux, the verifier's three outcomes, the job-object seam, and the owner's Windows 10 run at `cda8fa2` (`tests/test_process_tree_verification.py`) |

Two directly related issues were confirmed and closed in the same commit, both
demonstrable from the code:

1. **`git status` output was quoted.** Without `-z`, git quotes a path holding a
   non-ASCII byte (`"caf\303\251.md"`), and the quoted spelling matches nothing
   the task recorded. The owner-dirty check in `software.git_apply` therefore
   compared the wrong string for any non-ASCII path. `status()` now reads
   `--porcelain=v1 -z` and the path is the path. Severity: P2, correctness.
2. **The command verifier had the same unknown-as-zero rule** as the independent
   verifier (`survivors in (0, None)` in `software/tools.py`). Closed with FIX-3:
   the tool-level check now requires a verified zero and records the state.

No hypothetical risk is listed as a defect. The residual items in section D are
labelled as what they are.

## B. Implementation

### FIX-1: git command classification

**Root cause.** `inspect_command()` read `argv[1]` as the git subcommand. git
accepts global options before the subcommand, so `git -C <repo> push` presented
`-C` where the policy looked for `push`, and the denial never ran. The same
reading meant no destructive subcommand was covered at all beyond push, remote,
submodule and config.

**Files.** `src/sovereign_twin/software/policy.py`.

**Correction.** A parser, not a longer list of string checks:

- `_git_subcommand()` consumes git's global options the way git does, including
  attached forms (`-C<path>`, `--git-dir=<path>`), and returns the subcommand and
  its own argv. A global option the parser does not recognise is refused, and so
  is a value option with no value: an unreadable command line is not a routine
  one.
- `-c`, `--config-env`, `--git-dir`, `--work-tree`, `--namespace`,
  `--exec-path`, `--super-prefix` and `--attr-source` are refused outright. Each
  either points git at another repository, which escapes the workspace the
  command was confined to, or sets configuration that names programs git runs
  (`core.pager`, `core.sshCommand`, `diff.external`, `alias.*`,
  `core.hooksPath`). Reading such a command line is not the same as being able to
  bound what it does.
- `_git_read_only()` classifies the subcommand. `status`, `diff`, `log`, `show`,
  `rev-parse`, `ls-files`, `ls-tree`, `blame`, `describe`, `cat-file`,
  `shortlog`, `show-ref`, `for-each-ref`, `merge-base`, `name-rev`, `rev-list`,
  `whatchanged`, `diff-tree`, `diff-index`, `diff-files`, `check-ignore`,
  `check-attr`, `count-objects`, `symbolic-ref`, `var`, `version`, `help` and
  `grep` read. `branch`, `tag`, `stash`, `worktree`, `notes` and `reflog` are
  read-only only through their listing flags and first word; anything else on
  those command lines is a write. Every subcommand not named at all is refused,
  so a git subcommand nobody thought about fails closed.
- `grep -O` / `--open-files-in-pager` and `--ext-diff` / `--textconv` are
  refused: they make an otherwise reading subcommand run a program.
- A writing subcommand is **refused, not escalated**. The governed git tools
  (branch create, switch, stage, commit, apply) are the only route for writes;
  they record the change set and the verifier checks it. An approval prompt on
  `git commit` would have made `command_run` a second, unverified route to the
  same effect.

**Impact.** The bypass is closed for every position of every global option, and
the destructive forms the review named (`push`, `merge`, `branch -D`, `branch
-d`, `reset --hard`, `clean -fd`, `clean -fdx`) are refused, together with their
equivalents (`fetch`, `pull`, `checkout`, `switch`, `restore`, `stash` beyond
`list`/`show`, `tag -d`, `commit`, `add`, `apply`, `am`, `rebase`, `filter-branch`,
`worktree add`).

### FIX-2: NUL-delimited git paths

**Root cause.** `git diff --cached --name-only` prints one path per line, and the
code called `.split()` on it. A path containing a space became two paths, so the
staged set, the task's recorded change set and the owner-dirty set were compared
as different strings: the checks ran and passed for the wrong reason. The same
`.split()` appeared in three places (stage, commit, patch verification), and
`diff()` recovered names by splitting `diff --git a/x b/y` headers, which is
ambiguous the moment a path holds a space.

**Files.** `src/sovereign_twin/software/git.py`,
`src/sovereign_twin/software/tools.py`.

**Correction.** One helper reads NUL-separated output (`_git_nul`, with `-z`
placed before the `--` separator so it can never be read as a path), and
`staged_paths()` is the single way the code asks what is staged. Applied to
staged filename retrieval, commit filename retrieval, the change-set check in
`software.git_commit`, and the staged-versus-applied check in
`software.git_apply`'s verifier. `status()` moved to `--porcelain=v1 -z`,
including rename entries (whose source path is its own NUL field). `diff()` takes
its `changed_files` from `--name-only -z`.

**Impact.** Spaces, tabs, Unicode and directory names survive every path decision
unchanged. Windows paths are unaffected: the separator git emits is NUL on every
platform.

### FIX-3: process-tree termination and independent verification

**Root cause, three parts.**

1. `_survivors(pid)` counted processes whose pid equalled the original pid. A
   dead parent is not evidence about the children it started, so the sweep could
   report zero while a child kept running.
2. `verify_task()` accepted `survivors in (0, None)`, and `software.command_run`'s
   own verifier did the same. `None` means "no measurement was possible", so an
   unknown was reported as a pass - the exact false receipt this phase exists to
   remove.
3. `PywinautoJobController.wait_dead()` waited on the original process handle
   only. A signalled handle says the process we started exited; it says nothing
   about the job's other processes.

**Files.** `src/sovereign_twin/software/commands.py`,
`src/sovereign_twin/software/verify.py`, `src/sovereign_twin/software/tools.py`,
`src/sovereign_twin/host/windows_jobs.py`.

**Correction.**

- The run is started in its own session, and the process group id is recorded
  while the child is certainly alive. `_survivors(pid, pgid=...)` counts
  processes that carry the pid or belong to that group, and returns a state:
  `verified_zero`, `survivors`, or `unknown` with the reason it could not
  measure. The state and the method are recorded beside the count.
- `verify_task()` and the command verifier accept only a verified zero. A
  confirmed survivor fails, and so does an unknown. A run that never terminated
  anything makes no claim and needs none; only a termination record is judged.
- `wait_dead()` now requires both the original handle to be signalled **and** the
  job's `ActiveProcesses` count to be zero, polling until the timeout, and
  returns `False` when the count cannot be read. `_terminate()` records the
  count, and falls back to the process-table sweep when the job query fails
  rather than assuming zero.

**Impact.** The containment claim is now either measured or explicitly unknown,
and the two can no longer be confused in the record.

## C. Regression evidence

**Commit under test:** `cda8fa244c6c498e4255e3f44585656e6919a606`, whose product
code is `4321ea9a9a6788c94136d2c7df7bdda840749902` and whose only change after it
is in `tests/test_software_git_paths.py`.

### Tests added

| File | Tests | What they hold |
|---|---|---|
| `tests/test_git_command_policy.py` | 48 | 32 denied git command lines (direct, behind `-C`, behind `-c`, behind several globals, behind `--git-dir`, attached `-C`, merge, `branch -D`/`-d`, branch creation, `reset --hard`, `clean -fd`/`-fdx`, checkout, switch, commit, add, `stash drop`, `tag -d`, an alias, an unknown subcommand, an unknown global, a value option with no value, `grep -O`, fetch, pull, remote, config), 15 allowed read-only ones, a denied command never reaching process creation, and a reading one that does |
| `tests/test_software_git_paths.py` | 10 | real repositories: a name with a space, a directory with a space, Unicode, a tab, a mixed staged set, exact commit names, `status()` exactness, `diff()` names, and the owner-dirty refusal for a spaced name |
| `tests/test_process_tree_verification.py` | 10 (1 skipped on Linux) | a real timed-out tree leaving a verified empty group, a live tree counted before termination, `psutil` unavailable producing unknown rather than zero, the verifier's three outcomes, and the job-object seam: zero active processes, active processes, and a failed query |

### Commands and results

```
$ /workspace/venv/bin/python -m pytest tests/test_git_command_policy.py -q
48 passed

$ /workspace/venv/bin/python -m pytest tests/test_software_git_paths.py -q
10 passed

$ /workspace/venv/bin/python -m pytest tests/test_process_tree_verification.py -q
9 passed, 1 skipped

$ /workspace/venv/bin/python -m pytest tests -q
920 passed, 60 skipped, 8 failed, 10 errors in 96.93s
```

The eight failures and ten errors are the browser and Playwright set that cannot
run in this container, and they are the documented Linux baseline of this branch:
`phase2-final-acceptance.md` records the same clean-baseline result at `69fc297`.
No failure is in a path this change touched; the software and host groups are
green (692 passed, 59 skipped with `-k "software or host or process_tree or
launch_job or ledger"`).

**Platform and interpreter.** Linux container, Python 3.10.12, git 2.34.1,
`psutil` 7.2.2.

**CI, Windows.** Run `52962807486` on `0ae8612`, both pools green: **946 passed,
52 skipped, 0 failed**, and the work-package step **277 passed, 8 skipped, 713
deselected** on each pool (Python 3.12, windows-2022 and windows-2025). Three
tests skip on Windows, each with its reason in the skip: the two POSIX
process-group tests ("the process group is a POSIX facility") and the tab-name
case ("Windows forbids control characters in file names"). The native job-object
test, `test_a_real_job_object_reaches_zero_active_processes`, **ran on both pools
and passed** - evidence for the Windows code path at E2, on Windows Server
runners, and not the same claim as the owner's Windows 10 Pro 22H2 machine.

**Skipped, and why.** One test skips on Linux: the native Windows job-object test,
whose skip message is "the job object is a Windows API; this is the native E3
case". No other test was skipped, weakened or removed, and no assertion was
deleted to obtain a pass.

### The owner's Windows 10 run

On his own machine, Windows 10 Pro 22H2, Python 3.12.10 (MSC v.1943 64 bit), at
`cda8fa244c6c498e4255e3f44585656e6919a606`, after `py -3.12 -m venv .venv`,
`pip install -r requirements-dev.txt` and `pip install -e .`, with an import check
of `win32job`, `psutil`, `pywinauto` and `sovereign_twin` printing `ok` first:

| Target | Result |
|---|---|
| `tests/test_process_tree_verification.py::test_a_real_job_object_reaches_zero_active_processes` | **1 passed**, 0 skipped, 0.38 s |
| `tests/test_host_jobs.py` | **3 passed**, 0.18 s |
| `tests/test_launch_job.py` | **9 passed**, 0.45 s |
| `tests/test_host_native.py --run-native` | **35 passed, 4 skipped**, 51.45 s |

The four skips are the keyboard scenarios and their own reason line says so: "this
scenario needs the owner at the keyboard: pass --run-native-manual or set
ST_NATIVE_MANUAL=1".

**Those four were then run, separately, at the same commit.** With `--run-native
--run-native-manual`, one target at a time, on the same Windows 10 Pro 22H2
machine and the same `cda8fa2`, all four passed:

| Scenario | What the owner did | Result |
|---|---|---|
| `test_win32_reports_real_input` | pressed a key when the instruction appeared | **passed** |
| `test_win32_detects_lock_and_unlock` | pressed Win+L and signed back in | **passed** |
| `test_win32_does_not_treat_video_or_reading_as_input` | left the keyboard and mouse alone for two minutes with a video playing | **passed** |
| `test_an_elevated_target_is_refused_natively` | ran it from a non-elevated PowerShell with an administrator Notepad open | **passed** |

So the four are recorded at `cda8fa2` as passes rather than as skips, and the
earlier passes at `c4b981e` and `2071b6f` are no longer the only record of them.

Every run printed `PytestCacheWarning: could not create cache path ...
\.pytest_cache\v\cache\nodeids [WinError 5] Access is denied`. That is pytest's
own cache directory, no check reads it, and it changed no result. It is recorded
here so a later reader does not mistake it for a silent failure.

This is E3 for the Windows code path this change touches, on the platform the
review names.

## D. Residual limitations

**Genuine blockers.** None. The Windows job-object path was the one open evidence
gap, and the owner's Windows 10 Pro 22H2 run at `cda8fa2` closed it: the native
job-object test, the job controller's own tests, the launch path and the native
suite all pass there (section C). Nothing else was asked of that run, because the
change is confined to the job controller and its callers.

**Non-blocking known limitations.**

- **`git -C` remains allowed** for read-only subcommands. It relocates git's
  repository, so a reading command can read another repository on the machine;
  it cannot reach a writing subcommand. Refusing it outright would break
  legitimate use and is a containment decision of its own, not part of this
  finding.
- **`log --name-only` is still line-split.** It feeds a display listing, not an
  ownership or change-set decision, so it was left alone rather than widened
  beyond the finding.
- **`software.command_shell`, when the owner enables it, is not covered by the
  argv classifier.** It is off by default, is `critical`, and needs an explicit
  approval; parsing shell strings for git would be the fragile string matching
  this review asked to avoid. The gate is the existing one, unchanged.
- **`python -c` remains an approval-gated route to arbitrary code**, including
  git. That is the documented Phase 2 stance for code arguments, not a silent
  bypass.

**Unverified behaviour.**

- A descendant that leaves its process group (a child that calls `setsid`, or a
  daemon on Windows that breaks away) is outside the group sweep. On Windows the
  job object holds it - breakaway is not set - and on POSIX nothing in this
  change claims otherwise.
- Long-run behaviour of the survivor sweep under load is unmeasured.

## E. Two remediations after this report

Both were found by this repository's own CI, after the three findings above were
closed. They are recorded here so that a reader of this report knows what changed
after `cda8fa2`, and so that neither reads as an unrecorded change to the code
this report describes.

### E.1 `fb1b67b` - the command duration was measured on a clock that could not resolve it

**What failed.** `software.command_run`'s verification requires a recorded
duration above zero. On windows-2022 it reported `"duration_recorded": false`
twice, on a different test each time - `test_output_is_truncated_with_the_full_stream_in_an_artifact`
and `test_a_non_zero_exit_code_is_a_result_not_an_exception`. The tests were not
flaky; the measurement was.

**Why.** `software.commands` timed a run with `time.monotonic()`, which on
Windows is the 15.6 ms system tick, and rounded the result to a tenth of a
millisecond. A command that finishes inside one tick recorded 0.0 ms, and a real
run was reported as having no duration at all. The same clock timed the engine
path in `software.openhands_backend`.

**What changed.** Both now use `time.perf_counter`, which resolves a
sub-microsecond interval on every platform the project runs on, and the deadline
arithmetic moved with it. The check is unchanged: a duration above zero is still
required.

**What holds it closed.** Two tests: a fast command records a real duration and
passes its verification, and the measurement comes from the high-resolution clock
- proved with a fake whose coarse clock refuses to be read, so restoring the old
clock fails on Linux as well as on a Windows runner.

### E.2 `bb559d3` - a busy window was refused as a hung one

**What failed.** `tests/test_host_native.py::test_act_opens_and_confirms_the_dialog`
failed three times on the windows-2022 runner - pressing "Yes" on the Confirm
dialog - with `ApplicationUnresponsive: the window did not answer the
responsiveness probe`, after passing on the same code an hour earlier.

**Why.** The probe treated a missed two-second budget as proof that the window was
hung. The Confirm dialog is created by the same thread that answers the
accessibility query, so the window is at its busiest exactly when the probe fires;
on a loaded runner it answered late, and a live window was refused.

**What changed.** After a missed budget the probe asks Windows, through
`IsHungAppWindow` - the judgement Task Manager shows - and gives the window 5 s to
answer after all, because Windows forms that verdict on a timer of its own.
Windows says hung: refused as hung. The window answers inside the follow-up: the
act proceeds, and the finding is returned so the act record says the window was
busy rather than hung. Neither verdict nor answer: refused as unresponsive.
Platform cannot answer: refused. The 2 s budget, the refusals and every existing
test are unchanged.

**What the first attempt got wrong.** The first version of this fix (`d127296`)
asked Windows once, immediately after the missed budget. Windows had not yet
formed its verdict, so a window whose thread had genuinely stopped pumping was
allowed through, and the refusal became a bare COM provider error. The existing
native test `test_unresponsive_app_is_reported_not_retried` caught it on two CI
runs; the follow-up window in `bb559d3` is the correction.

**What holds it closed.** The existing native tests, plus two new ones: a window
whose thread never pumps its message queue is still refused with hung wording
(the test waits for the operating system's own verdict), and a live window is not
called hung.

### E.3 Evidence for the head that carries both

Both fixes reached main by regular merge: `1cdb9c0` merged the clock fix, and
`ef95e5e` merged the probe fix. On `ef95e5e`:

| Workflow | Run | Result |
|---|---|---|
| Phase 2 branch | `53011204321` | success; 959 passed, 54 skipped on both windows-2022 and windows-2025 |
| Phase 1 Windows Host Agent | `53011201569` | success; native 37 passed, 4 skipped |
| OpenHands bounded task | `53011201584` | success |
| Phase 0 on Windows | `53011201707` | success |
| Phase 0 acceptance (Linux, with Ollama) | `53011201492` | success |
| Phase 0 release gate | `53011201430` | success |

The probe fix was also run three times on its own commit before the merge
(`53005354141`, `53005357016`, `53005359996`), all success, so the claim is not
"it passed once".

### E.4 E3 on the owner's machine

Both fixes were run on the owner's Windows 10 machine on 2026-12-31, at main
`bb545e7`, in a non-elevated PowerShell, with the repository's own `.venv` and
Python 3.12.10. What he ran is the minimum set for each fix, not the full suite.

**The host responsiveness probe fix**, `tests/test_host_native.py` with
`--run-native`, three targets -
`test_a_genuinely_hung_window_is_refused_with_hung_wording`,
`test_a_live_window_is_not_called_hung` and
`test_unresponsive_app_is_reported_not_retried`: **3 passed, 0 skipped, 13.58 s**.
The hung-window test did not skip, so Windows' own verdict arrived and the refusal
fired.

**The clock fix**, `tests/test_software_commands.py`, two targets -
`test_a_fast_command_records_a_real_duration` and
`test_the_duration_comes_from_a_clock_that_resolves_a_short_interval`. The first
attempt gave 1 passed and 1 error: the error was in the test's own setup, which
prepares a repository and could not spawn `git`, because git was not on that
shell's PATH. Adding `C:\Program Files\Git\cmd` to PATH and re-running the same
two targets gave **2 passed, 0 failed, 1.33 s**. Nothing in the product changed
between the two attempts; the first was an environment failure and is recorded
here rather than presented as a pass or dropped.

**Still not claimed.** This is E3 for these two fixes only. The probe keeps its
deliberate time boundary: a window busy for longer than the 2 s budget plus the
5 s follow-up is still refused as unresponsive.

## F. Final acceptance decision

**PASS - READY FOR OWNER ACCEPTANCE.**

The three findings are corrected, their regression tests pass, and the affected
paths are measured on both platforms the review names: Linux from real processes
and real repositories (section C), the Windows code path on windows-2022 and
windows-2025 at E2 (runs `52962807486` and `52963926242`), and on the owner's own
Windows 10 Pro 22H2 machine at E3 (section C) - including the four keyboard
scenarios, run by hand at the same commit. No required fix remains open.

The two remediations that landed after that decision are closed on the same terms
(section E): the command-duration clock and the host responsiveness probe are
fixed, held by tests, green on both Windows pools at E2 on `ef95e5e`, and measured
on the owner's Windows 10 machine at E3 at `bb545e7` (section E.4). The probe's
time boundary is the one limitation they leave behind, and it is written down.

What this decision does not do is accept the phase. Acceptance is the owner's, and
the residual limitations in section D - a descendant that leaves its process
group, long-run behaviour under load, the shell tool when it is enabled, `python
-c` as an approved code route - are written down so that accepting these three
fixes is not mistaken for accepting those.
