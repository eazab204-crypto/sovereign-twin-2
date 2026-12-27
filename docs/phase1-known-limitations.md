# Phase 1 — Known Limitations

Everything below is a real limit, stated as it is. None of it is a defect being
hidden; each line names what is missing and what would close it. A reviewer who
reads only this page should come away with a correct idea of what Phase 1 can and
cannot claim today.

## 1. The Windows CI job is green, and that is a dated statement

`.github/workflows/windows-host.yml` has been green on every tip it has run since the Chromium install step was added, most recently at `b510e07` on 27 December 2026, and the Actions page is the authority on its current state.

This document does not count runs, because every push starts another one and a
count would be wrong within minutes. What it states is the shape of the result and
the date it was last checked.

What a green run establishes: 411 passed, 3 skipped, 22 deselected in the unit and
adapter step; 19 passed, 3 skipped in the native step; and the capability step
reporting `PASS` — "19 native tests executed and passed, 3 skipped".

**It took two failures to get there**, at `d9fa807` and at `47b341c`, both in the
job rather than in the host: it installed the Python packages without the Playwright
browser binary, so two Phase 0 browser tests failed with "Executable doesn't
exist". Phase 0's own job installs Chromium explicitly; this one did not. The step
is added, and nothing here presents the job as having been green all along.

What a green run does not say:

- **Stability.** A job that passes at the tips it has run has not been tested by
  time, a dependency change or a runner image update.
- **It is Windows Server 2022, not the owner's machine.** That is E2, not E3:
  nothing about Windows 10, his DPI, his applications or the activity detector.
- **The three keyboard scenarios skip there**, so the CI native result is 19 of 22,
  which is the number the capability report carries.

E2 for I1, I2, I8 and I9 also stands from the owner's controlled Windows
integration run at `92991f6`: 370 passed, 2 skipped, 18 deselected, 0 failed.

## 2. T9 has run, and T5-A is closed

`tests/test_host_native.py` held 22 scenarios at tip `47b341c`, and all 22 passed at
E3 on the owner's Windows 10 Pro 22H2 machine: 19 automated, then the three keyboard
scenarios separately (2.58 s, 14.08 s, 120.15 s). Two of those three timings came
from tests that have since been found unable to fail, so they are history rather than
evidence; the suite now holds 33 scenarios, and the current numbers are in section 8.

The earlier form of this section said the first native run should be expected to
need corrections because the accessibility names the test app exposes could not be
checked from the build machine. That was right, and understated: **eleven runs were
needed, and every one of them found a defect in code that was green at E1.** The
run-by-run record is in `docs/phase1-test-evidence.md` and summarised in
`docs/phase1-native-windows-report.md`.

## 3. The suspended piped spawn: built, and only partly proven

`host/worker_process.py` now starts the worker the way the design says: pipes with
only the child's ends inheritable, `CreateProcessW` with `CREATE_SUSPENDED`,
`AssignProcessToJobObject` with the process handle that call returned,
`IsProcessInJob` to confirm it, and `ResumeThread` only after that.

**What is proven where:** the ordering is proven at E1 against a stub of the Win32
calls, and the child-is-suspended-until-resumed claim is proven at E3 by
`test_the_worker_is_suspended_until_it_is_resumed`, which passes on the owner's
machine at `47b341c`. What is not proven is the same ordering under an elevated
parent or a different job-object configuration; neither was run.

This was refused rather than half-built until the third native run showed what
its absence cost: containment cannot be established without the handle from
`CreateProcessW`, and a pid is not a handle.

## 4. The host migration lives in a different directory than the plan says

The plan puts the host schema at `src/sovereign_twin/migrations/0002_host_session.sql`.
Phase 0's `migrations.py` globs that directory, and Phase 0's own test
`test_migrations_apply_once_and_detect_edits` asserts that the applied list is
exactly `["0001_initial"]`. Adding a file there fails a Phase 0 test that A17
forbids editing.

So the host owns its schema at `src/sovereign_twin/host/migrations/`, applied by
its own runner, only when the host is enabled. Same additive effect, no Phase 0
file touched.

**Consequence worth stating:** `host/migrations` is not in the package data, and
A17 allows exactly one `pyproject.toml` change (the dependency group). A wheel
built from this tree would not carry the host migrations. Running from the source
tree is unaffected; a packaged install would need one more permitted change.

## 5. The test application's entry point differs from the plan

The plan says `python -m sovereign_twin host-test-app`. That subcommand would
have to be added to the Phase 0 `cli.py`, which A17 forbids. The application is at
`python -m sovereign_twin.host.test_app` instead. Same program, same window.

## 6. T10 cannot register its capability in the Phase 0 gate

The plan's T10 lists `src/sovereign_twin/acceptance/scenario.py` and
`acceptance/gate.py`. Both are Phase 0 files under A17's byte-identical rule, so
the `windows_host_agent` capability cannot be added to the gate's list without
violating the contract.

**Resolution (26 December 2026):** the owner explicitly authorized the edit —
"عدليه عادي زي ما الخطه بتقول", 11:03:10 PM EET. One file changed,
`src/sovereign_twin/acceptance/gate.py`, with four added lines and nothing else:
a `windows_host_agent` row in `SPECS`, marked optional because the plan says it
becomes required only once the native tests are stable.

**The limitation that remains:** the capability is *optional* in the gate today.
A release whose host report is missing or failing is reported as `INCOMPLETE` or
`FAIL` for that capability but is not refused by `gate` alone. The refusal comes
from `src/sovereign_twin/host/acceptance.py`, which exits non-zero when the native
suite did not execute. Flipping the row to required closes the gap and needs the
host report added to Phase 0's Windows job at the same time.

## 7. Four of the eight actions have never been performed against a real control

The host exposes eight actions. Three have run against a real control on the
owner's machine: `invoke`, `click` (including a physical click), and `type`.
`close_window` is exercised only in the approval test, which stops before it
closes anything.

This round closed the gap in the code and in the tests, and it found two defects
doing it. Neither could have been seen from the schema, and both would have
produced a false success receipt:

- **`keypress` stringified its key list.** The schema sends `keys: ["^a"]`; the
  provider takes one sequence; the backend sent `str(list)` and typed the literal
  text `['^a']` into the application while reporting success.
- **`select` dropped the item.** The item travels in `text`, and the backend called
  `select()` with no argument, which re-selects what is already current.

Both are fixed, five E1 tests pin them and are red against the previous code, and
nine native tests now exist for the actions that had none: `keypress`, `set_value`,
`select` on a combo box, `select` as a toggle, `focus`, `close_window`, `launch`,
its refusal, and an unissued-reference refusal. The controlled test application was
extended for them, without touching its existing controls.

The first native run of those tests was 24 passed, 4 failed, 4 skipped. `keypress`,
`set_value` and `focus` passed on real controls, which closes the two BLOCKING
items. Four failed, all in the code: `select` on a combo box dispatched and changed
nothing; `select` on a check box was asked for a pattern it does not expose;
`close_window` resolved an element the close was about to destroy; `launch` unpacked
its arguments into pywinauto's `timeout` parameter. All four are fixed and pinned by
E1 tests.

**What remained at that commit:** `select`, `close_window` and `launch` were NATIVE
PENDING until the re-run, and the matrix said so rather than assuming the fix worked.
They are closed now: green on `windows-2022` at `80ce487`, and green on the owner's
machine at `b2eb30b` (29 passed, 4 skipped, 41.60 s). What is still open is the four
owner scenarios, the elevated refusal among them.

## 7a. The plan's N1 wording contradicts the detector's design

N1 in the plan says a harness injects a keystroke and "the source reports input
within 1 s". The detector filters injected input on purpose: a synthetic keystroke
carries `LLKHF_INJECTED`, and if it counted as owner activity the agent could
revoke or refresh its own grant with its own actions. The tests follow the design,
not the sentence: injected input is not reported, and real input is. If the plan's
wording is what the owner meant, the filter is what has to change, and that is a
design decision rather than a test fix.

## 8. The activity detector is proven on one machine, and only there

The vendored OpenAdapt observer is wired in presence-only, with its licence and
notice, and the hand-written detector is the fallback. At E3 on the owner's machine,
at `4f37150` from a medium-integrity window, the observer reports input from the
owner's hands (1.35 s), ignores injected input, sees a workstation lock and the
unlock after it (10.79 s), and reports nothing while a video plays for two minutes
with nobody touching the machine (120.28 s).

The lock and video numbers were 2.25 s and 120.27 s before the tests were fixed, and
those two were not evidence: the video test's assertion was true whatever happened,
and the lock test had no baseline. The gap between 2.25 s and 10.79 s is the gap
between a probe that fails and a person locking a workstation.

- **Proven:** those four things, on that machine, in an interactive session, against
  tests that can fail.
- **Not proven:** any other machine, an RDP or remote session, multiple monitors, a
  session that is locked for hours, a machine with a hardware input device that
  looks synthetic, or the fallback detector rather than the observer.
- **What would close it:** runs on a second machine, and a session that is remote
  rather than local. Neither exists.

## 8a. The host cannot drive a Tk application

Found on the fifth native run, and it is a limit of the host rather than a defect
in it. Tkinter draws its widgets itself: one top-level HWND, no child HWNDs, no
UI Automation or MSAA providers. `read_tree` on a Tk window returns one node with
an empty name, and no element inside it can be enumerated by any backend.

The consequence is concrete: **the host can drive Win32 controls and cannot drive
a Tk application.** A user who wants a Tk app automated cannot have it, and no
change to the reader would help — the information is not exposed to Windows at
all. The controlled test application was rewritten as a real Win32 window for
exactly this reason, and the reader was left alone.

The same question applies to any application built on a toolkit that draws its own
controls (Qt can expose accessibility if its plugins are present; Electron and
browsers expose theirs through their own layers). Phase 1 does not test any of
them, so it does not claim any of them.

## 8b. Window enumeration is Win32, not UIA

`host.windows_list_windows` enumerates with `EnumWindows`, not with a UIA desktop
walk. The difference is not academic: in the accessibility tree an owned window is
nested under its owner, so a dialog that is plainly a window on screen does not
appear in the desktop's child list. The eighth native run found this with a dialog
the application had opened.

What this means in practice: the window list is the list Windows itself keeps, and
a window that `EnumWindows` does not return will not be listed. That includes
windows on another desktop or session, and windows that are not visible.

**Which surface answers which question:** the *list* of windows comes from Win32
(`EnumWindows`), and the *contents* of a window — its element tree, its references,
its values — come from UI Automation. A window can therefore be listed and still
have an unreadable tree, and an element inside a listed window can be invisible to
UIA. Neither surface is trusted for the other's question.

## 9. The elevated-session limit

T2's native smoke ran in an **elevated** session. The design forbids elevation and
has no path to it, and the integrity boundary is supposed to refuse an elevated
target — but the refusal is E1 only.

The eleven native runs happened in whatever session the owner's terminal was in,
and that was not recorded either. It is recorded now, and the answer is not the one
the design wants: **his machine has UAC disabled machine-wide** (`EnableLUA = 0`,
`ConsentPromptBehaviorAdmin = 0`), so every process runs at High integrity and
PowerShell cannot be started non-elevated. There is no medium-integrity session on
that machine without enabling UAC and rebooting, which nobody is asking him to do
tonight.

**What this round added:** `host/integrity.py` reads the target's mandatory
integrity level out of its token, and `host.windows_act` refuses a target above the
host before a single step is built — with a statement naming both levels, rather
than an access-denied arriving from pywinauto at the moment of input. A token that
cannot be read reports `unknown`, which is not evidence of elevation, and the
operating system's own refusal stays behind it as the backstop. A test asserts that
no code path in the host raises its own privileges.

**What changed on 27 December:** he enabled UAC (`EnableLUA = 1`,
`ConsentPromptBehaviorAdmin = 5`) and rebooted, so the machine now runs at Medium
integrity and the boundary could finally be exercised. It was: with Notepad started
through `Run as administrator`, the host refused the target, named both integrity
levels, and left the window untouched. That is the first E3 evidence of the refusal,
and it exists because the posture changed, not because the code changed.

What remains is coverage rather than proof: the CI runner is at High integrity, so
the same test cannot run there, and the boundary is an E3 claim only.

**What was added for it:** the acceptance report records the host's own integrity
level and refuses an owner-machine claim made from an elevated host, and the native
suite prints the reason at the end of every run collected from one. A run that is
green from an elevated host no longer reads as a clean E3.

## 10. One deliberate conservatism in the classifier

The design says `close_window` needs an approval "on a document window". The
classifier requires it for **every** window, because deciding what counts as a
document from a title is a guess, and a guess that under-approves closes someone's
unsaved work. The tool description says so, so a planner can avoid it.

## 11. There is no sandbox

An owner decision, recorded in the design: no WSL2, no container. The approval
ladder, the executable allowlist and the session safety machinery are the only
barrier between the model and the desktop. That is the design, and it is worth
saying out loud in any document that claims the host is safe to run.
