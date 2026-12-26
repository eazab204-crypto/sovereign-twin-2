# Phase 1 — Known Limitations

Everything below is a real limit, stated as it is. None of it is a defect being
hidden; each line names what is missing and what would close it. A reviewer who
reads only this page should come away with a correct idea of what Phase 1 can and
cannot claim today.

## 1. No E2 evidence exists

The contract requires E2 — Windows CI or a controlled Windows integration run —
for I1, I2, I8 and I9. Nothing in this repository has produced it.

- **What is missing:** a run of the host tests on `windows-2022`.
- **What would close it:** the new `.github/workflows/windows-host.yml` job, once
  it has run and its log is recorded. It is written, not run.
- **Why it cannot be faked:** the job object, the suspended spawn and the
  confirmed kill are Windows-only; Linux cannot produce that evidence and no
  amount of fakes turns E1 into E2.

## 2. T9 has not run, so T5-A is open

`tests/test_host_native.py` exists, collects 18 tests, and has never executed
anywhere. The first native run should be expected to need corrections: the
accessibility names the controlled test app exposes through UIA are the one thing
that could not be checked from here.

T5-A requires N1 to N5 recorded at E3 on the owner's machine. Until that happens,
Phase 1 is not accepted, and no document here says otherwise.

## 3. The suspended piped spawn: built, and only partly proven

`host/worker_process.py` now starts the worker the way the design says: pipes with
only the child's ends inheritable, `CreateProcessW` with `CREATE_SUSPENDED`,
`AssignProcessToJobObject` with the process handle that call returned,
`IsProcessInJob` to confirm it, and `ResumeThread` only after that.

**What is proven where:** the ordering is proven at E1 against a stub of the Win32
calls, and the child-is-suspended-until-resumed claim has a native test
(`test_the_worker_is_suspended_until_it_is_resumed`) which has not passed yet.
Until it does, the ordering is E1 plus an unrun native test, not E2 or E3.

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

## 7. Five provider actions are written but natively unproven

`invoke`, `set_value`, `select`, `focus` and `close_window` are implemented in the
provider and mapped from the tool surface, and their mapping is tested at E1. That
pywinauto actually performs them against a real control is T9's evidence, and T9
has not run.

## 7a. The plan's N1 wording contradicts the detector's design

N1 in the plan says a harness injects a keystroke and "the source reports input
within 1 s". The detector filters injected input on purpose: a synthetic keystroke
carries `LLKHF_INJECTED`, and if it counted as owner activity the agent could
revoke or refresh its own grant with its own actions. The tests follow the design,
not the sentence: injected input is not reported, and real input is. If the plan's
wording is what the owner meant, the filter is what has to change, and that is a
design decision rather than a test fix.

## 8. The activity detector is unproven on a real desktop

The vendored OpenAdapt observer is wired in presence-only, with its licence and
notice, and the hand-written detector is the fallback. Neither has been measured
against a real desktop here. N1 to N5 are the only tests that can settle it, and
they are E3 only.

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
target — but a non-elevated run of the host has not been recorded, so the refusal
of an elevated target is E1 only.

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
