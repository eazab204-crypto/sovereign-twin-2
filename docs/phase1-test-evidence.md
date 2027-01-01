# Phase 1 — Test Evidence

What has been measured, at which evidence class, and what it does not establish.
This document is deliberately pessimistic: it is written so that an outside
reviewer can check every claim against a test that exists, and so that no claim
here is stronger than the test behind it.

Evidence classes, as the contract defines them:

- **E1** — isolated unit evidence on Linux, with fakes for the desktop, the job
  object and the worker process.
- **E2** — Windows CI, or a controlled Windows integration run.
- **E3** — native evidence on the owner's Windows 10 Pro 22H2 machine.

## Current state

| Task | Evidence | What it proves | What it does not prove |
|---|---|---|---|
| T0 — Playwright probe | E1 + **E3** (owner's run, 26 Dec) | Playwright drives a real browser on his machine; ten steps PASS | nothing about the desktop host |
| T1 — host settings | E1 | the host is off by default, every setting parses, nothing secret is printed, Phase 0 settings are untouched | nothing about Windows |
| T2 — pywinauto smoke | E1 + **E3** (owner's run, 26 Dec) | win32 and uia enumeration, typing, `ProcessNotFoundError` in 2.0 s, an unresponsive child killed and confirmed dead, on his machine | that the host's own guard behaves this way (that is T5) |
| T3 — provider seam | E1 | the six-method seam, the error taxonomy, the read path, the refusal off Windows | that pywinauto returns the shapes the fake returns |
| T4 — element refs | E1 + **E3** (`47b341c`) | a ref is a hash of the element, a changed element is refused before input, refs do not cross tasks, and a second read of a real window keeps its references — the tenth run's failure, fixed at `3fdd898` and green natively at `47b341c` | that a reference survives a window being rebuilt, which is refused by design rather than proven |
| T5 — worker, guard, availability, activity | E1 | the eighteen containment and termination tests, the availability grant, the activity signals, the vendored observer's presence-only import | that `Win32ActivitySource` reads a real desktop correctly |
| T5-I — implementation gate | E1 | all thirteen invariants, each with its canonical test; the assembly fails if one disappears | E2 for I1, I2, I8, I9 |
| T6 — five tools, separate entry point | E1 | five valid Draft 2020-12 schemas, the refusals at the schema boundary, the Phase 0 registry unchanged (superseded at `8fe4926` and `1c84bf5`: the registry carries the browser and host tools now), both entry points seeing one database | that the tools drive a real desktop |
| T7 — verifiers | E1 | an unchanged desktop is `effect_unknown`, an already-true post-condition is not proof, a tampered screenshot fails, a killed action leaves its pre-action image | that a real screenshot matches the real screen |
| T8 — classifier and approvals | E1 | the four categories, the digest binding, single use, refusal when approvals are off | that a planner will avoid the sensitive shapes |
| T9 — native suite | **E3, green, in the supported posture** (owner's machine, `b2eb30b`) | 29 passed, 4 skipped, 1 warning in 44.50 s from a medium-integrity window after UAC was enabled, with `keypress`, `set_value`, `select` (combo and toggle), `focus`, `close_window` and `launch` with its refusal among the 29. The earlier 41.60 s run from an elevated host is superseded, not counted | nothing in the automated suite; the owner scenarios are recorded separately and now pass against tests that can fail, and the elevated-session path is the separate manual test |
| T5-A — final acceptance | **closed at `47b341c` on the suite as it stood** (22 of 22), then reopened by a larger suite; at `b2eb30b` the 29 automated ones pass at E3 in the supported posture, the elevated refusal passed for the first time, and all four owner scenarios pass at `4f37150` against tests that can fail | at `47b341c` every scenario then in the suite passed on the owner's machine, the three keyboard ones included: 19 automated, then `reports_real_input` (2.58 s), `lock_and_unlock` (14.08 s) and `video_or_reading` (120.15 s) | the four owner scenarios on the current suite, and nothing about elevation |
| T10 — CI and acceptance wiring | **green since the setup fix, and green on the merged `main` at `cf13e6f`** | the separate `windows-2022` host job: the unit step green (476 passed, 3 skipped, 33 deselected at that commit; the count moves as tests are added), 29 passed and 4 skipped in the native step in 22.29 s, capability `PASS` with "29 native tests executed and passed, 4 skipped", and the report records the runner's own integrity: `high`, so it cannot establish the boundary either; it took two failures on a missing browser binary to get there | stability: a job that passes at the tips it has run has not been tested by time, dependency churn or a runner image update. The Actions page is the authority, not this table |

**E2 is now recorded.** The corrected run on Windows 10 Pro 22H2, 26 December
2026, commit `92991f6`: **370 passed, 2 skipped, 18 deselected, 0 failed**. That
is the E2 evidence for I1, I2, I8 and I9, and it is the first Windows evidence in
this project that was produced by the host's own suite rather than by a harness.

The two skips are the Linux-only refusal paths, which cannot run on Windows by
definition.

**The Windows CI native step is green: 29 passed, 4 skipped, 0 failed in 22.15 s,
and the capability report says `PASS` with "29 native tests executed and passed, 4
skipped"** (`80ce487`, run
https://github.com/eazab204-crypto/sovereign-twin-2/actions/runs/52032765568). Every
action this round set out to close has now been performed through the registered tool
against real Win32 controls on a real Windows desktop: `keypress`, `set_value`,
`select` on a combo box and as a toggle, `focus`, `close_window`, and `launch`
including its refusal. The four skips are the keyboard and elevated scenarios, which
need a person.

That is **E2**, not E3: it is Windows Server 2022 on a hosted runner, not the owner's
Windows 10 machine.

**E3 is now recorded at the same tip.** The owner ran the suite on his own machine on
the evening of 27 December 2026: Windows 10 Pro 22H2, build 10.0.19045, Python
3.12.10, at `b2eb30b` after `git pull --ff-only` fast-forwarded his clone from
`7846260` (10 files changed, 499 insertions, 234 deletions). **29 passed, 4 skipped,
0 failed in 41.60 s.** The 29 are the same tests CI ran, and the four skips are the
owner scenarios, each with the reason "this scenario needs the owner at the keyboard:
pass --run-native-manual or set ST_NATIVE_MANUAL=1".

That closes a gap this document carried until now. His clone had been at `1f297a0`,
before any of the fixes in this round, so `select`, `close_window` and `launch` had
E2 evidence and nothing from his machine. They now have both, and so do `keypress`,
`set_value` and `focus`.

One machine fact belongs in the record: `git` is still not on his PATH, so every git
command ran as `& "C:\Program Files\Git\cmd\git.exe"`.

**The first E3 run was collected from an elevated host, and it is superseded.** The
machine shipped with UAC disabled machine-wide (`EnableLUA = 0`,
`ConsentPromptBehaviorAdmin = 0`), so every process ran at High integrity:
`whoami /groups` reported `Mandatory Label\High Mandatory Level`, and PowerShell
started from Start or from Win+R both came up as "Administrator: Windows
PowerShell". The 29 tests passed there in 41.60 s, and the number was real, but the
posture was the one the design forbids: no window on that machine sat above the
host, so the integrity boundary could not be exercised at all.

**He then enabled UAC** (`EnableLUA = 1`, `ConsentPromptBehaviorAdmin = 5`),
rebooted, and `whoami /groups` now reports `Mandatory Label\Medium Mandatory
Level` in a window whose title has no "Administrator:". That is the posture the
design supports, and it is the first time the host has run in it.

**The medium-host run, at `b2eb30b` on 27 December 2026: 29 passed, 4 skipped, 1
warning in 44.50 s.** It was run with `--basetemp`, because the pytest temp folder
the elevated session created under `AppData\Local\Temp` now denies access to a
medium process; an attempt without the flag died with 26 `PermissionError` errors
before any test ran. That is an artefact of changing the posture on a machine, not
a product defect, and it is recorded here because it will happen to anyone who
follows the same path.

**The integrity boundary is now exercised for the first time.**
`test_an_elevated_target_is_refused_natively` passed in 1.67 s from the medium
window, with Notepad started elevated through `Start-Process notepad -Verb runAs`:
the host read the target's level, refused before building a step, named both levels
in the refusal, and left the elevated window untouched. That claim is sound because
the test asserts the target's level and the window's survival, not merely that
something was refused.

**The CI runner is at High integrity as well, and that limitation stands.** The
`windows-2022` host job prints the banner and writes `"host_integrity": "high",
"establishes_integrity_boundary": false` into `host-acceptance.json` at `1d55318`,
so E2 cannot cover the supported posture either: the runner is elevated, and no
window sits above the host there. His machine can now do what the runner cannot,
which is why the integrity boundary is an E3 claim and not an E2 one.

### The four owner scenarios, at `4f37150`, medium host

All four were run from the medium-integrity window after the strengthened tests
landed, one command each, with `--basetemp`. **The commit under test is `4f37150`.**
`62097c6` is a documentation-only commit on top of it, so the code is identical, but
the timestamps belong to `4f37150` and the record says so rather than rounding up to
the later tip.

| Scenario | Result | Is it evidence? |
|---|---|---|
| `test_win32_reports_real_input` | 1 passed, 32 deselected, 1 warning in 1.35 s (0.62 s without `--basetemp`) | **yes**: the detector was empty when it started, the event arrived after the instruction, and the run printed the kinds it saw |
| `test_win32_detects_lock_and_unlock` | 1 passed, 32 deselected, 1 warning in 10.79 s | **yes**: unlocked at the baseline, a lock seen, and the unlock seen after it. 10.79 s is the first lock number consistent with a person pressing Win+L and unlocking |
| `test_win32_does_not_treat_video_or_reading_as_input` | 1 passed, 32 deselected, 1 warning in 120.28 s | **yes**: the comparison is monotonic to monotonic now, and no input was reported for the full two minutes |
| `test_an_elevated_target_is_refused_natively` | 1 passed, 32 deselected, 1 warning in 1.67 s | **yes**: it asserts the target's integrity level appears in the refusal and that the window survives |

**The numbers from the earlier run are withdrawn, not just superseded.** That run
reported `lock_and_unlock` at 2.25 s and `video_or_reading` at 120.27 s, and neither
was evidence: the lock test had no baseline and accepted any failed probe as a lock,
and the video test's assertion was true whatever happened. The 10.79 s and 120.28 s
above come from the tests fixed at `4825748`, and the difference between 2.25 s and
10.79 s is the difference between a probe failing and a person locking a workstation.

**The recurring warning is the pytest cache, not a test.** Every run reports one
warning: `PytestCacheWarning: could not create cache path
...\sovereign-twin-2\.pytest_cache\v\cache\nodeids: [WinError 5] Access is
denied`. The folder is owned by the elevated session that ran before UAC was
enabled, so a medium process cannot write it. It is cleared once from an elevated
shell, or left alone and ignored knowingly; it says nothing about the host.

**Two of those tests had defects of the kind that reads as green**, and they were
found only because the numbers looked too good:

- the video test's clock. `last <= time.time()` against the adapter's monotonic
  timestamps is true on any machine that has not been up for fifty years, so the
  scenario could never fail. It had been that way since the suite was written on 26
  December (`6db5317`), which means the 120.15 s "pass" at `47b341c` was never
  evidence either. It now compares monotonic to monotonic and prints the interval it
  observed.
- the lock test's baseline. It accepted any non-empty probe answer as a lock, so a
  probe that failed for an environmental reason would pass in a second. It now
  requires the probe to say "not locked" first, to change when Win+L is pressed, and
  to change back when the session is unlocked. A probe stuck on "locked" fails
  instead of passing.

The real-input test gained the same baseline and now reports which kinds of input it
saw. All three were fixed at `4825748` and re-run at `4f37150`, which is where the
numbers in the table above come from.

### The merged code, accepted on his machine

**At `cf13e6f`, the merge commit, the native suite gave 29 passed, 4 skipped, 1
warning in 43.55 s, with no `HOST INTEGRITY` banner, and the capability report
returned PASS for that commit: 29 executed, 4 skipped, 0 failures, `posture`
`medium`, `establishes_integrity_boundary: true`.** The merge changed no files, so
this is the same tree the branch carried at `28f307b`, and it is the first E3 run
taken against what `main` now holds rather than against a branch.

**The earlier E3 rows in this document are provisional for the same reason.** UAC was
off for the whole project until tonight, so T0's Playwright probe and T2's pywinauto
smoke on 26 December, T4 and the 22 of 22 at `47b341c`, and the three keyboard
timings (2.58 s, 14.08 s, 120.15 s) were all collected from a High-integrity host.
They are measurements; they are not the supported posture, and the video timing
among them came from the test that could not fail.

**The mistaken re-run is recorded as a mistake, not as a defect.** During the
elevated run the lock scenario was run a second time by accident, with a video
started instead of Win+L pressed, and it failed after 121.04 s with "Failed: the
lock was not detected within 120 s". That is the test doing its job: it waited two
minutes for a lock that never came.

What E3 does not cover at this commit: nothing among the four owner scenarios, which
now pass against tests that can fail; and nothing about an elevated session beyond
the refusal, which is the boundary by design.

**The first Windows CI run of the rewritten application was 28 passed, 1 failed,
4 skipped, and the failure was the verifier rather than the action.**
`test_select_picks_the_named_item_in_a_combo_box` reported
`element_value_equals {Choice: Banana}` unsatisfied, while the backend's own read-back
of the control had already returned "Banana". The two read the control differently:
`select` used `get_value → selected_text → window_text`, and the verifier's
`read_text` used only `get_value → window_text`. A dropdown-list combo box has no
`get_value()`, and its `window_text()` is the label beside it, so the verifier was
reading "Choice" and calling a working selection a failure.

`read_text` now uses the same order as the verification that acts. The next CI run
failed the same test again, which showed that the read order was only half of it:
`_find` matched on name alone, and the **label** beside the combo box is called
"Choice" too, so the verifier was reading the static that labels the control rather
than the control itself.

An expectation may now say `"ComboBox:Choice"` — control type, then name — and
`_find` resolves it. That is not a workaround for one test: a Win32 control is named
after its label, so a label and a control sharing a name is the normal case, and an
expectation that cannot distinguish them will keep reading the wrong one.

Both lessons are the mirror of the earlier ones: a verifier that reads the wrong
control, or reads the right control the wrong way, fails a correct action — a false
negative rather than a false receipt, and it costs the same trust.

**`launch` failed twice before it worked, and the second failure is the instructive
one.** The first was ours: the arguments were unpacked positionally into
`Application.start`'s second parameter, which is `timeout`. The second was
pywinauto's:

```
HostUnavailable: launch: provider failure (error: (1471, 'WaitForInputIdle',
'Unable to finish the requested operation because the specified process is not a
GUI process.'))
```

`Application.start` waits for input idle on the child, and a child that creates its
window after it starts — `python.exe` running a module — is not a GUI process when
that wait happens. The tool's contract is "the window appeared", not "the process
reached idle", so pywinauto's launcher is gone: the process is started directly and
`list_windows` is polled for a window owned by its pid, with a bounded wait. Three
outcomes are now named and tested: the window found, the process exited without one,
and the wait expired.

**The fix for that was a second regression, and a worse one.** The replacement
started a WM_TIMER to publish control state. The handler ran inside the message
loop and returned nothing, and pywin32 requires an integer LRESULT, so every tick
raised; the application stayed up and produced an unbounded stream of

```
TypeError: WPARAM is simple, so must be an int object (got NoneType)
WNDPROC return value cannot be converted to LRESULT
```

That is an error loop rather than a crash, and it is harder to see: the window is
there, the process is alive, and the only evidence is a stream nobody was reading.

Two structural changes, neither of which patches a handler:

- **the timer is gone.** State is published from the controls' own notifications,
  and anything that needs certainty is verified by reading the control's value back
  through the tool rather than by waiting for the application to announce it. The
  only thing left on a clock is `--exit-after`, which posts `WM_CLOSE` from a
  thread: a message every window already handles, so nothing new runs inside the
  loop.
- **every message-map handler is wrapped** in `test_app.reply`, which coerces a
  `None` return to `0`. A handler can no longer return something pywin32 cannot
  convert, however it is written.

**Why the startup test did not catch it.** Three reasons, and all three are fixed.
It asserted only the exit code and waited up to sixty seconds for a process that,
under the loop, was never going to exit, so its failure would have been a mute
timeout. It never read stderr, so the tracebacks it captured were written to a file
nobody opened. And `--exit-after` could not have worked at all in that commit: its
timer id collided with the mirror's, so the mirror handler consumed the very
message that was supposed to close the window. The test also sat at the end of the
file, so twenty-one other tests each spent twenty seconds first.

Now: it runs first, `--exit-after` closes through `WM_CLOSE`, and `check_run`
judges a run on three separate grounds, a crash (exit code), a process that did not
stay up (elapsed), and an error loop (a traceback, or a stderr stream that keeps
growing while the window is fine). The judgement itself is tested against a
simulated loop and a simulated crash on any platform, and the `app_process` fixture
now fails within a second when the child writes more than 4 kB to stderr without
opening a window.

**What is not claimed here:** the loop was not reproduced on the build machine. It
cannot be: there is no Windows message loop and no pywin32 there. What is claimed is
narrower and checkable: the application installs no timer-driven work at all, every
handler returns an int through `reply`, and the first native test now runs the
application for five seconds and fails on a traceback, on a growing stream, or on an
early exit, with its output attached.

**The native run at `fcff708` was a regression, and it was the test application.**
7 passed, 4 failed, 21 errors, 433 s. Every one of the 21 errors was the same
thing: "the test application did not open a window within 20 s", at 20 s each.

The cause, once the application was run on its own:

```
File ".../host/test_app.py", line 195, in create
    win32gui.SetTimer(self.hwnd, MIRROR_TIMER, 250, None)
AttributeError: module 'win32gui' has no attribute 'SetTimer'
```

The extended application starts a timer to publish its control state, and
`win32gui` does not own `SetTimer`. It died before its window existed, so every
test that needed the window timed out, and the traceback was going to `DEVNULL`.

Three things were fixed, and the third is the one that matters beyond this defect:

- the timer now goes to `user32` through ctypes, where the signature is explicit
  and there is no module to be wrong about;
- the fixture captures the child's stdout and stderr and puts both in the failure
  message, and fails as soon as the child exits rather than waiting out the timeout;
- `tests/test_host_app_startup.py` runs the application's startup path against
  **strict** stand-ins for the three pywin32 modules that expose only the names the
  real modules have, and a native test starts the application with `--exit-after 3`
  and fails in seconds if it cannot come up. Three of those tests are red against
  the defective application and green against the fix.

The lesson is not that `win32gui` lacks `SetTimer`. It is that **a fixture which
waits out a timeout without reading the child's output turns a one-line error into a
mystery.** The timer was one line; the cost was seven minutes and twenty-one
identical failures, because the one stream that held the answer was pointed at
`DEVNULL`. Reading the child's output, failing the moment it exits, and running its
startup path against strict stand-ins on every platform are the parts worth keeping;
the timer fix is incidental next to them.

**The capability-closure round: two defects found before any native run.** The
specialist's closure brief asked for the five actions that had never been performed
against a real control. Reading the mapping first, rather than writing tests against
it, found two defects that would each have produced a false success receipt:

| Action | The defect | Why it mattered |
|---|---|---|
| `keypress` | the schema sends `keys: ["^a"]` and the backend did `str()` on the list, so the application received the literal text `['^a']` | the tool reported the shortcut performed; the application saw nonsense |
| `select` | the item travels in `text` and the backend called `select()` with no argument, which re-selects what is already current | the tool reported the item selected; nothing changed |

Both are fixed in `host/windows_backend.py`, five E1 tests pin them, and all five
fail against the previous code. `host/integrity.py` is new: it reads a target's
mandatory integrity level and `host.windows_act` refuses a target above the host
before a step is built. The controlled test application gained a combo box, a second
edit, a check box and a closable child window; its existing controls are untouched.

Nine native tests and one manual elevated test were written for the actions that had
none, and the first native run of them was **24 passed, 4 failed, 4 skipped**:

| Result | What it means |
|---|---|
| `keypress`, `set_value`, `focus` passed | the two BLOCKING actions are closed at E3, on real controls, through the registered tool |
| `select` on a combo box failed | it dispatched, raised nothing and changed nothing: a false receipt. Now read back, with the item-list path as a second attempt and a refusal when neither changes the control |
| `select` on a check box failed | `NoPatternInterfaceError`: the pattern is now chosen by control type, and a toggle is read back through its own state |
| `close_window` failed | it resolved an element the close was about to destroy; closing no longer resolves an element |
| `launch` failed | `Application.start` was given positional arguments where its second parameter is `timeout`; it now takes one command line, and an E1 test pins the call shape |

Nine more E1 tests pin those four, and the four native tests remain NATIVE PENDING
in the matrix until they re-run.

**The eleventh native run was green.** 19 passed, 3 skipped, 0 failed, 414
deselected, on the owner's Windows 10 Pro 22H2 machine at 01:07 on 27 December
2026, tip `47b341c`. The three skips are the keyboard scenarios, which need
`--run-native-manual` and a person at the machine.

This is the first time the host has driven a real desktop end to end, and it is E3
for everything the native suite covers: the job object and the suspended spawn,
the responsiveness probe, both enumeration backends, the reference path across
separate reads (the tenth run's fix), invoke and a physical click, typing into a
real edit control, the dialog and its own destruction, screenshots and their
verification, the post-condition readers, the foreground and session signals, the
quarantine after a killed action, and the two refusal paths that need a real
provider to refuse.

What it left open was the three keyboard scenarios, and they were then run
separately on the same machine and the same tip:

| Scenario | Result |
|---|---|
| `test_win32_reports_real_input` — a key pressed by hand is reported | 1 passed, 2.58 s |
| `test_win32_detects_lock_and_unlock` — Win+L is noticed | 1 passed, 14.08 s |
| `test_win32_does_not_treat_video_or_reading_as_input` — two minutes of a video, nobody touching the machine, is not activity | 1 passed, 120.15 s (this one was later found unable to fail; see the owner-scenario section above) |

**That closes T5-A: 22 of 22 native scenarios passed at E3 on the owner's
machine, 0 failed.** The distinction the earlier text drew still holds and is now
met rather than waived: the suite being green was not the acceptance gate, and the
three keyboard scenarios were the difference.

What E3 did not establish at that tip is named in the limitations document and in
`docs/phase1-native-windows-report.md`: the elevated-session refusal, the five
actions the suite then never performed (`keypress`, `set_value`, `select`, `focus`,
and `close_window`'s actual close), and any application other than the controlled
test app and Notepad. The capability-closure round then closed the five actions:
E2 first, 29 of 29 in CI at `80ce487`, and E3 after it, 29 passed and 4 skipped at
`b2eb30b`. What remains at E3 today is the four owner scenarios, the elevated
refusal among them.

**The Windows CI job ran, failed twice, and is now green.** Two runs of
`.github/workflows/windows-host.yml` — at `d9fa807` and at `47b341c` — failed at
the same step with `2 failed, 409 passed, 3 skipped, 22 deselected`. The two
failures are Phase 0 browser tests, and the cause is an omission in that job rather
than in the host: it installed the Python packages without the Playwright browser
binary. Phase 0's own job installs Chromium explicitly; this one did not. The step
is added, and the job has been green on every tip it has run since, most recently
at `b510e07` on 27 December 2026: 411 passed, 3 skipped, 22 deselected in the unit
step, 19 passed and 3 skipped in the native step, capability `PASS`.

Two corrections are recorded here rather than quietly removed: the earlier claim in
this document that the job had never executed was wrong, and the claim that it was
still failing was true only until the Chromium step landed. This document does not
count runs; the Actions page is the authority on the job's current state. What green
does not mean is that the job is stable, or that it says anything about the owner's
machine.

**T5's containment had never run natively.** This is worth stating on its own,
because it is the pattern a reviewer should see rather than a footnote. The job
object, the suspended spawn and the confirmed kill were green at E1 for the whole
build, and the first native run showed that `CreateJobObject` was being called
with `None` for the job's name, which pywin32 refuses with
`TypeError('None is not a valid string in this context')` before any Win32 call
happens. Every host test failed with "containment could not be established". The
E1 tests stub the controller, so nothing in them could have caught it. It is now
called with the empty string (which is how an unnamed job is asked for), the
refusal is translated into a `HostUnavailable` that says what happened, and
`test_containment_is_established_against_a_real_job_object` runs it against
pywin32 on Windows.

This is the second E1-green path to fail on first contact tonight: the first was
the responsiveness probe. Both were found by running the code where it actually
runs, which is the only thing that could have found them.

**The native suite ran for the first time on Windows and found four real defects.**
18 tests: 5 passed, 10 failed, 3 skipped. Every failure traced to one of four
causes, all of them in this project's own code, and each is now fixed with the
test that would have caught it:

| Cause | What was wrong | Fix |
|---|---|---|
| The responsiveness probe | it read the *message result* of `WM_NULL`, which is defined to return 0, so every healthy window looked hung. Six tests died on it | the probe now asks `SendMessageTimeout` whether the window answered and ignores the result; `test_a_healthy_window_passes_the_probe` and a native test against a live Tk window pin it |
| A quarantined session leaking between tests | one failed action quarantined the session, and the next test inherited it | the fixture deletes both host rows before handing the database over and fails loudly if the session does not start idle |
| The receipt test never started the application | it built the runtime but not the app, so there was no window to act on | the test now takes the app fixture |
| The vendored observer could not install its hooks | ctypes assumed a 32-bit return type, so the 64-bit module handle was truncated and `SetWindowsHookExW` failed with error 126 — and the payload was cast from a Python int, which raises inside the callback and silently swallows the input it exists to report | every Win32 signature is declared once, the callbacks are `WINFUNCTYPE` objects kept alive on the instance, and the payload is cast through `c_void_p` |

None of the four was papered over: no test was skipped, loosened or deleted to
get green, and the probe keeps its refusal for a window that really is hung.

**The second native run** was 2 passed, 1 failed, 2 skipped, 14 errors. The 14
errors were the containment defect above. The failure was
`test_win32_detects_injected_input`, and it was the test that was wrong: it
injected input with `keybd_event` and expected the observer to report it, while
the observer exists to ignore exactly that - injected keystrokes carry
`LLKHF_INJECTED`, and counting them as owner activity would let the agent revoke
or refresh its own grant. It is now two tests: `test_win32_ignores_injected_input`
(injected input is not reported, checked without anyone touching the machine) and
`test_win32_reports_real_input` (a key pressed by hand is reported, and that one
needs the owner, so it is marked manual rather than weakened). The plan's N1
wording assumed injected input would be reported; the filter is the design, and
the test now proves the filter.

**The ninth native run** was 17 passed, 2 failed, 3 skipped. `EnumWindows` fixed the
dialog's absence from the window list; both remaining failures are new information.

| Test | What the evidence says | What was done |
|---|---|---|
| the dialog test | after invoking "Yes", `read_tree` was called on the dialog's handle and pywinauto refused it: "Invalid handle 0x14088a passed to connect()". The action destroyed the window it acted on | a destroyed window is now an outcome, not a provider failure: `observe` treats a vanished handle as absent, `window_absent` is a first-class post-condition in the ACT schema, and the dialog test declares it. Three tests cover it, including a read that raises mid-observation |
| the typing test | `find_element` reports no usable element named "OK" and the tree holds `['Note', 'Note', 'OK', 'Open dialog', 'idle']` | **not yet settled.** The two "Note" nodes are expected — a static label and an edit that UIA names after it — but "OK" having a null reference needs the identities, so the failure message now dumps name, control type, automation id and reference for every node. The next run answers it rather than a guess |

**The tenth native run** was 18 passed and 1 failed, and it answered the ninth
run's open question rather than narrowing it: every node in the failing read came
back with a null reference, and the dump's automation ids (1001, 1002, 1003, 1004)
showed the elements were distinguishable. The read could see the elements; the
registry refused to name any of them.

| Question | Answer, from the code and a test that reproduces it |
|---|---|
| why the registry issued nothing on that read | `RefRegistry.register` treated any reference already in its table as a collision: it set the slot to `None` and returned nothing. `register_tree` registers every identity on every read, so the **second** read of a window found every reference already present and poisoned every one of them. The failing test reads the tree before it looks an element up, so its lookup was always at least a second read |

The three other candidates were checked and are not what happened: the reference
budget was not exhausted (the read is handed every identity it registers, and it
issued none), the snapshot hash is computed after the read and the registry never
consults it, and the registry is keyed by the task id, which did not change.

What changed (`3fdd898`): ambiguity is now a property of a read, not of a task.
`register_tree` counts the identities in the read it was given. Two elements that
cannot be told apart in that read get no reference, and the slot they share is
unusable. The same element seen again keeps the reference it already had. A slot
an earlier read had to refuse is restored once a read sees exactly one element
with that identity, so one element closing does not leave the survivor
permanently unusable. A null reference is still never acted on, and `find_element`
still refuses to fall back to a name-only match.

Four registry tests pin it and all four are red against the previous code:
`test_reading_the_same_window_twice_keeps_its_references`,
`test_registering_the_same_element_again_keeps_its_reference`,
`test_ambiguity_clears_when_a_later_read_is_unambiguous`, and the rewritten
`test_two_indistinguishable_elements_are_both_refused`, which now puts two
indistinguishable elements in one read — where the rule can actually be decided —
instead of calling `register` twice and asserting that a repeated registration
must fail. That assertion was the defect written down as a requirement: `register`
cannot tell "this element was read twice" from "these are two elements", and only
the whole-read call can.

At the tool level, `test_a_second_read_of_the_same_window_still_issues_refs` reads
one window twice and acts on a reference from the second read. The read payload
now carries `ref_refusal` per node and `refs_refused`, and the native failure dump
carries that reason, so the next run states the cause in the message instead of
reporting an absence.

### A test that defended the bug

`tests/test_host_refs.py::test_two_indistinguishable_elements_are_both_refused`
called `register` twice with the same identity and asserted that the second call
must return nothing and that the first reference must become unusable. That is
the tenth run's failure written down as a requirement. It did not merely fail to
catch the defect: it defended it. Anyone fixing the registry would have had to
break a green test to do it, and the honest reading of a green suite would have
been that the behaviour was intended.

A test that encodes a bug is worse than no test, because it turns the bug into a
specification. This one was written in good faith — the rule it meant to state,
"two elements that cannot be told apart must not both be usable", is right — but
it stated it at the wrong layer. `register` sees one element and cannot know
whether it is the same element again or a second one that happens to look
identical; only the call that is handed a whole read can tell those apart. So the
rule is only decidable across a read, and a test that asks a single-element call
to decide it is asking for the wrong answer.

It now puts two indistinguishable elements in one read and asserts that neither
gets a reference and that the slot they share is unusable — the same rule, at the
layer where it can be true. What the whole episode says about the suite: the E1
tests were green while the host could act once per window and never again, and one
of those green tests was holding the defect in place.

**What this does not establish.** Nothing beyond what the run it was proven by
covers: the fix is E3 as of the green run at `47b341c`, where the reference path is
exercised across separate reads on a real window. It says nothing about a window
being rebuilt between reads, which is refused by design rather than proven.

**The eighth native run** was 16 passed, 2 failed, 4 skipped, and the failure
messages settled both remaining questions without a guess.

| Test | What was actually wrong |
|---|---|
| `test_act_types_into_the_field` | **the test**. The tree was identical before and after — 11 nodes, not truncated, "OK" present in both. The lookup was wrong: an inline `next(...)` took the first node named "OK" and used its ref without checking it was non-null, so an element the read could not tell apart from another (a null ref) came back as `None`. `find_element` already required a non-null ref; the inline copy did not. The inline copy is gone and `find_element` is now the only place a name becomes a reference |
| `test_act_opens_and_confirms_the_dialog` | **the host, in one respect, and the app in another**. The dialog opened and its controls were in the owner's tree, but no window titled "Confirm" was listed: the app created it with `WS_OVERLAPPEDWINDOW` and an owner, and a UIA desktop walk nests an owned window under its owner, so it is not a child of the desktop. The app now creates a real owned popup, and `list_windows` no longer walks the UIA tree at all: it enumerates with `EnumWindows`, the real top-level window list, which includes owned windows |

The enumeration change is the substantive one. It means `list_windows` now reports
what Windows considers a top-level window rather than what the accessibility tree
happens to expose at its root, and the native dialog test is what proves it.

**The seventh native run** was 14 passed, 4 failed, 4 skipped, and all four
failures were test assumptions rather than new design defects. What each one was:

| Test | What was wrong |
|---|---|
| `test_act_opens_and_confirms_the_dialog` | not yet settled: the invoke returns and no window titled "Confirm" appears. Two candidates remain and the next run distinguishes them — a refusal inside the worker that nobody read, or a top-level enumeration that does not return an owned window. The failure message now prints every open window title and the whole act result |
| `test_act_types_into_the_field` | not yet settled, same two candidates plus a third: a partial read after the action. The failure message now prints both trees — names, node counts, truncation flags — before and after |
| `test_receipt_verifies_after_an_action` | **the test**. It built a runtime over a different database and created a task the lease had never heard of. The guard refused it, correctly: one lease, one holder. The test now uses the session's database and acts as the session's task |
| `test_killed_action_quarantines_the_session` | **the test**. It applied a deadline to an idle session, which the guard refuses, correctly. It now dispatches an action through the guard's own interface and lands the deadline on a busy session |

### The worst defect of the night

`host.windows_act` dispatched to the worker and never read the answer. A refusal
inside the child — a stale reference, an unresponsive window, an action the
provider does not implement — left the parent reporting `"sent": 1` and the caller
learning nothing. The host would have looked like it acted when it had not, which
is precisely the failure the guard, the verifiers and the whole plausible-but-wrong
argument exist to prevent, and it sat one layer below all of them.

**What would have caught it at E1:** a refusal round-trip test — a fake worker
that answers `{"ok": false}` and an assertion that the tool raises with the
worker's own error. That test now exists; it did not before, because the fake
worker in the E1 tests only recorded what it was sent and never answered.

The handler now reads one answer per step and raises a `HostUnavailable` carrying
the worker's error.

The schema finding deserves its own paragraph, because it is the strongest
argument in this document for running the code where it runs. `host.windows_act`
refused a reference that `host.windows_read_tree` had just issued: the schema
allowed 6 to 12 hex characters and the implementation issues 16. Both sides were
written by the same hand, both were green at E1, and every E1 test that exercised
the tool called the handler directly and so never passed an argument through the
validator. In production the first real action would have failed with
`arguments failed validation`, and nothing in the suite would have predicted it.
An interface refusing its own output is not a crash; it is a contract that was
never checked against itself.

**The sixth native run** was 12 passed, 6 failed, 4 skipped. The tree read returns
real controls now (Button "OK", Edit "Note"), so the Win32 application and the
reader both work. Two causes, both fixed:

| Cause | Which side was wrong | Fix |
|---|---|---|
| `IUIA.build_condition() got an unexpected keyword argument 'auto_id'` (5 tests) | the backend | it asked pywinauto to filter by keyword, which couples the host to a release it cannot pin. It now enumerates `descendants()` and filters in Python against the identity fields, stopping at the second match because a second match is a refusal anyway. A test uses a wrapper that accepts no keyword arguments at all |
| `PolicyDenied: arguments failed validation for host.windows_act` | the schema | the ref pattern allowed 6 to 12 hex characters and the implementation issues 16, so the tool refused a reference it had just handed out. The patterns are now built from `REF_HEX_LENGTH` and `WINDOW_HEX_LENGTH`, and a test drives a real reference through the real validator |

**The fifth native run** was 11 passed, 7 failed, 4 skipped: the spawn, the guard,
containment and the probe now work against real Windows. All seven failures had
one cause, and it was the test application, not the host: it was Tkinter, and Tk
exposes nothing to Windows accessibility, so `read_tree` returned a single node
with an empty name. The application is now a real Win32 window (`RegisterClass`,
`CreateWindowEx`, a real `BUTTON`, a real `EDIT`, and a second window for the
dialog), which is what both backends can enumerate and what T2 already proved with
Notepad. The reader was not changed. The Tk finding is recorded as a limitation of
the host, because it is one.

Three native tests were also rewritten where an `expect` block could not express
the claim: the dialog is destroyed by its own button, so the assertion is that the
window is gone and the application recorded the confirmation; typing is asserted
through the application's own echo of the field; the physical click asserts that
the "idle" label is gone.

**The fourth native run** was 4 passed, 1 failed, 3 skipped, 14 errors, and all
fourteen were the same new error in the new spawn:
`ValueError: invalid literal for int() with base 10: b' \x04\x00\x00\x00\x00\x00\x00'`
— an eight-byte little-endian HANDLE being parsed as text. Handles now cross the
boundary as plain ints in one place, `handle_value()`, which accepts an int, a
ctypes handle, or eight bytes and unpacks the bytes with `struct.unpack("<Q", ...)`.
Every consumer - the job object, `ResumeThread`, `TerminateProcess`, `CloseHandle`,
`open_osfhandle` - is given an int, and six tests pin the shapes, including a spawn
whose API hands back raw bytes.

**The third native run** was 4 passed, 3 skipped, 14 errors, and all fourteen were
one legible refusal: `assignment needs the process handle from CreateProcess, not
a pid`. The containment path was right; the *spawn* was the gap, because the test
fixture started its worker with `subprocess.Popen`, which cannot supply a process
handle and cannot start a child suspended. The suspended piped spawn that had been
refused as "not built" was therefore not optional, and it is now built: pipes with
only the child's ends inheritable, `CreateProcessW` with `CREATE_SUSPENDED`,
assignment with that handle, `IsProcessInJob`, then `ResumeThread`. The ordering is
proven at E1 against a stub, and at E3 by
`test_the_worker_is_suspended_until_it_is_resumed`, which passes on the owner's
machine and on the CI runner.

**Before the E2 run, an earlier Windows run failed six assertions.** The owner
ran the host suite on Windows 10 Pro 22H2 on 26 December 2026: **361 passed, 6
failed, 2 skipped, 18 deselected**. All six failures were test defects, not
product defects, and each one is recorded here rather than hidden behind a clean
re-run:

| Test | What it asserted | Why it was wrong |
|---|---|---|
| `test_only_the_owner_command_writes_availability` | a set of file paths built with `str()` | Windows path separators: `host\availability.py` is not `host/availability.py` |
| `test_off_windows_the_default_backend_is_a_refusal` | `default_backend()` is a `NullBackend` | on Windows it is correctly a `PywinautoBackend` |
| `test_importing_the_seam_pulls_in_no_windows_module` | no Windows module in `sys.modules` | cannot hold on a machine where those modules are installed |
| `test_importing_the_host_package_pulls_in_no_windows_module` | same | same |
| `test_off_windows_there_is_no_detector` | `NullPresenceAdapter` | on Windows a real detector is correct |
| `test_the_vendored_subset_refuses_to_construct_off_windows` | the observer raises | on Windows it is supposed to construct |

They were fixed as platform branches, not skips: each test now asserts the
correct answer on both sides, so a Windows regression (a null detector, a refusal
backend) still fails it. The corrected run is the one that counts as E2, and it was
taken at `92991f6`: 370 passed, 2 skipped, 18 deselected, 0 failed.

**T9 has run, and the native suite is green.** `tests/test_host_native.py` collects
22 tests, all of them skipped off Windows unless the suite is asked for. Nineteen
ran green on the owner's machine at `47b341c`, the three keyboard ones passed
separately on the same tip, and the same nineteen passed on `windows-2022` in CI at
`b51045e`. The run-by-run record is in `docs/phase1-native-windows-report.md`.

Two things the native suite does not establish, even green:

- **Elevation.** The design forbids an elevated host and refuses an elevated target,
  and that refusal is E1 only; the elevation of the session the native runs happened
  in was not recorded either.
- **Anything outside the controlled test application and Notepad.** Five of the eight
  actions have never been performed against a real control, and no application but
  those two has been driven.

## A recorded deviation

The plan names the test application's entry point as
`python -m sovereign_twin host-test-app`. That subcommand would have to be added
to the Phase 0 `cli.py`, which A17 forbids, so the application lives at
`python -m sovereign_twin.host.test_app` instead. Same program, same window, one
different path; the deviation is deliberate and is recorded here rather than
glossed.

## The suite as it stands

`pytest tests -q` → **460 passed, 33 skipped, 0 failed** (four of the 460 need a Chromium binary and the `mcp` package, which the build machine has and a bare sandbox does not). The 33 skips are the
native scenarios, which need Windows and `--run-native`, the four owner ones among
them; nothing is skipped to keep the suite green. On Windows the same suite reports
436 passed, 3 skipped and 33 deselected, which is what the CI job records.

| File | Tests | Covers |
|---|---|---|
| `tests/test_host_config.py` | 30 | T1 settings, defaults, parsing, redaction |
| `tests/test_host_backend.py` | 35 | T3 seam, errors, refusals, caps |
| `tests/test_host_refs.py` | 33 | T4 refs, staleness, task isolation, ambiguity per read |
| `tests/test_host_guard.py` | 40 | T5 containment, deadlines, lease, recovery |
| `tests/test_host_worker.py` | 13 | T5 worker protocol |
| `tests/test_host_worker_process.py` | 18 | the parent side of the worker pipe |
| `tests/test_host_jobs.py` | 3 | the job controller against pywin32's shapes |
| `tests/test_host_presence.py` | 25 | T5 activity signals, the vendored observer |
| `tests/test_host_availability.py` | 20 | T5/I10–I12 grant, expiry, revocation |
| `tests/test_host_invariants.py` | 10 | T5-I the thirteen-invariant assembly |
| `tests/test_host_tools.py` | 34 | T6 schemas, registration, the gate, a second read |
| `tests/test_host_verifiers.py` | 18 | T7 the five verifiers, effect unknown |
| `tests/test_host_policy.py` | 28 | T8 classifier, approval binding |
| `tests/test_host_cli.py` | 8 | the separate entry point |
| `tests/test_host_acceptance.py` | 9 | T10 the capability report that fails a skipped run |
| `tests/test_host_native_gate.py` | 8 | the two ways into the native suite |
| `tests/test_host_native.py` | 33 | T9 the twelve scenarios, N1–N5, kill-quarantine, and the nine action tests (Windows only) |

The Phase 0 suite is inside the same total and is unchanged: no Phase 0 file has
been edited, and the one place the host could have touched it (the migration
directory) is recorded as a deviation in the implementation report.

## How to re-run

```bash
python -m pytest tests -q                 # everything, on any platform
python -m pytest tests/test_host_invariants.py -q   # the thirteen invariants
python -m sovereign_twin.host tools --enabled       # the five host tools
python -m sovereign_twin tools            # the Phase 0 set, unchanged
```

The native suite runs only on Windows and only when asked. There are two ways to
ask, and they are the same gate:

```bash
python -m pytest tests/test_host_native.py -q -m windows --run-native
ST_HOST_NATIVE=1 python -m pytest tests/test_host_native.py -q -m windows
```

The flag exists because an environment variable name does not always survive the
trip from a chat window to a terminal: `ST_HOST_NATIVE` arrived as `ST___NATIVE`
twice, which looks like a suite that silently did nothing. `--run-native-manual`
is the same second way in for the two scenarios that need a person at the
keyboard. `tests/test_host_native_gate.py` holds the two paths to each other.

## T10: one conflict, and what was done instead

The plan's T10 lists `src/sovereign_twin/acceptance/scenario.py` and
`acceptance/gate.py` among its files. Both sit under `src/sovereign_twin/`, and
A17 requires every existing file there to remain byte-identical. Adding a
`windows_host_agent` row to the gate's capability list is therefore an edit the
contract forbids and the plan asks for.

Nothing was edited. What was built instead, additively:

- `.github/workflows/windows-host.yml` — a separate `windows-2022` job for the
  host, so Phase 0's own Windows job keeps its own meaning.
- `src/sovereign_twin/host/acceptance.py` — a gate-shaped capability report for
  `windows_host_agent` that fails when the native suite did not execute. It can
  be handed to the existing aggregator unchanged once the owner authorizes the
  name to be registered there.

Resolved: the Phase 0 files stay byte-identical and the host capability is read
beside the Phase 0 gate. A17 is the contract's absolute constraint; the plan's
file list is a plan. The release procedure therefore reads two reports, and the
host one fails when the native suite did not execute.
