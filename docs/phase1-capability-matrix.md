# Phase 1 — Capability Matrix

What the Windows Host Agent can do, what has been measured, what has not, and what
each gap means for real work. Written against the specialist's closure brief of
27 December 2026, which asks for one criterion: can the host reliably perform the
desktop tasks an AI workforce needs?

Two rules govern this document. Implementation is not evidence: a capability whose
code exists but which has never executed against a real control is marked
**NATIVE PENDING**, not VERIFIED. And a limitation is not a defect to be hidden:
each one names its fallback, or says there is none.

**Classes.** BLOCKING — prevents or materially compromises a core workflow.
CONDITIONAL — affects specific application types, permission levels or desktop
states, and has a documented fallback. NON-BLOCKING — does not prevent the work and
has a safe operational boundary.

**Evidence classes.** E1 unit evidence on Linux with fakes; E2 Windows CI or a
controlled Windows integration run; E3 the owner's Windows 10 Pro 22H2 machine.

## The matrix

| # | Capability | Implementation | Native evidence | Class | Fallback / remediation | Status |
|---|---|---|---|---|---|---|
| 1 | Discover and enumerate desktop windows | `host.windows_list_windows`, `EnumWindows` | E3 + E2: `test_list_windows_finds_the_test_app` | NON-BLOCKING | boundary: windows on another desktop or session are not listed | VERIFIED |
| 2 | Read window contents and UIA trees | `host.windows_read_tree`, pywinauto UIA | E3 + E2: `test_read_tree_returns_the_button_and_field` | NON-BLOCKING | boundary: Win32 and UIA only; a toolkit that draws its own widgets yields one empty node (see §3) | VERIFIED |
| 3 | Identify controls and reject ambiguity | `RefRegistry`: hashed refs, ambiguity decided per read | E3 + E2: exercised by every native test; the tenth run's defect fixed at `3fdd898` | NON-BLOCKING | none | VERIFIED |
| 4 | Click buttons and controls | `click`, including a physical click | E3 + E2: `test_act_clicks_the_button_physically` | NON-BLOCKING | none | VERIFIED |
| 5 | Type text | `type` | E3 + E2: `test_act_types_into_the_field` | NON-BLOCKING | none | VERIFIED |
| 5a | Send keyboard shortcuts | `keypress` → pywinauto `type_keys` | **E3**: `test_keypress_sends_a_shortcut_the_application_obeys` — Ctrl+A then a character left only that character in the field | was BLOCKING, now NON-BLOCKING | none needed | VERIFIED |
| 6 | Set values in input controls | `set_value` → `set_edit_text`, falling back to typing | **E3**: `test_set_value_writes_the_value_the_application_reads` — the application read back the value it was given | was BLOCKING, now NON-BLOCKING | none needed | VERIFIED |
| 7 | Select items and toggle controls | `select`, pattern chosen by control type, result read back | **E3 + E2**: it failed at E3 first, because the combo path dispatched and changed nothing and the check box was asked for a pattern it does not expose; fixed, and `test_select_picks_the_named_item_in_a_combo_box` and `test_select_toggles_a_check_box` then passed on the owner's machine at `b2eb30b` and on `windows-2022` | CONDITIONAL | click the item then type | VERIFIED |
| 8 | Focus and activate | `focus` → `set_focus` | **E3**: `test_focus_moves_the_keyboard_focus_the_application_can_see` — the application reported the focus arriving | CONDITIONAL | click then act, which the foreground rule already requires | VERIFIED |
| 9 | Open windows | `host.windows_launch`, executable allowlist, approval; starts the process and waits for a window owned by its pid | **E3 + E2**: it failed at E3 twice and was rewritten (first the arguments went positionally into `Application.start`'s `timeout`, then pywinauto refused the child with `WaitForInputIdle: the process is not a GUI process` (1471) because `python.exe` creates its window after it starts); `test_launch_starts_an_allowlisted_executable` and its refusal then passed on the owner's machine at `b2eb30b` and on `windows-2022` | CONDITIONAL | the application is already open; the allowlist refuses anything unnamed | VERIFIED |
| 9a | Close windows | `close_window`, approval for every window; the window path no longer resolves an element | **E3 + E2**: it failed at E3 first, because it resolved an element the close was about to destroy and refused as stale; fixed, and `test_close_window_closes_the_window_it_names` then passed on the owner's machine at `b2eb30b` and on `windows-2022` | CONDITIONAL | the owner closes it | VERIFIED |
| 10 | Dialogs, confirmations, application errors | `invoke` on the dialog, `window_absent` post-condition, unresponsive reported not retried, stale ref refused | E3 + E2: three native tests | NON-BLOCKING | none | VERIFIED |
| 11 | Save, open and verify files through the desktop | no host-specific capability; it is typing into a dialog | none | CONDITIONAL | use the runtime's file tools rather than the GUI, which is safer and already proven | CONDITIONAL |
| 12 | Elevated applications | `host/integrity.py` reads the target's integrity level; `host.windows_act` refuses a target above the host before any step is built | **E3, and only E3**: from a medium-integrity window with an elevated Notepad, `test_an_elevated_target_is_refused_natively` passed at `b2eb30b`, naming both levels and leaving the window untouched. E2 cannot cover it, because the CI runner is at High integrity | CONDITIONAL | the owner performs elevated steps; the refusal is the boundary | VERIFIED (E3) |
| 13 | Owner activity vs agent input | vendored observer, presence-only; injected input filtered | **E3**: injected input is filtered (an automated test); real input is reported; a lock and the unlock after it are seen (10.79 s); two minutes of video with nobody touching the machine is not activity (120.28 s). The last three at `4f37150` (the commit under test; `62097c6` is docs-only on top), against tests fixed at `4825748` that can fail | NON-BLOCKING | boundary: one machine, local session | VERIFIED |
| 14 | Recovery from timeouts, stale refs, process failure, uncertain outcomes | guard, job object, quarantine, `effect_unknown` verifiers | E3 + E2: killed action quarantined, unresponsive reported, stale ref refused | NON-BLOCKING | none | VERIFIED |

## 1. Four more defects, found by the first native run

The first native run of the new tests was **24 passed, 4 failed, 4 skipped**. The
four failures were all code, not tests, and none of them was a claim the API or the
E1 tests could have contradicted:

| Action | The defect | The fix |
|---|---|---|
| `select` on a combo box | dispatched, raised nothing, changed nothing: a false success receipt | the result is now read back from the control; if it did not change, the item list is tried, and if it still did not change the action is refused with the wanted and actual values |
| `select` on a check box | `NoPatternInterfaceError`: a check box exposes Toggle, not SelectionItem | the pattern is chosen by control type, and the toggle state is read back |
| `close_window` | resolved an element the close was about to destroy, and refused as a stale reference before sending anything | closing is a window operation and no longer resolves an element at all |
| `launch` | `Application.start() got multiple values for argument 'timeout'`: the arguments were unpacked positionally into pywinauto's second parameter | the call was rewritten; the second native run then showed that `Application.start` also waits for input idle and refuses a child that is not a GUI process yet (`WaitForInputIdle`, 1471), so it is gone: the process is started directly and the window is found by pid, with a bounded wait, and an E1 test pins all three outcomes (window found, process exited, timeout) |

### The two regressions that came after them

The next native run was worse than either: the test application itself would not
start. It called `win32gui.SetTimer`, which does not exist, and died before its
window was created, so all twenty-one tests that need that window failed with "did
not open a window within 20 s" and the traceback went to `DEVNULL`.

The first fix for that replaced the call with a WM_TIMER, and produced a second and
worse regression: the handler ran inside the message loop and returned nothing,
pywin32 requires an integer LRESULT, and the application stayed up while emitting an
unbounded stream of `WNDPROC return value cannot be converted to LRESULT`. An error
loop is harder to see than a crash: the window is there, the process is alive, and
the only evidence is a stream nobody reads.

Both are now guarded structurally rather than by patching a handler. The application
installs **no timer-driven work at all**; `--exit-after` posts `WM_CLOSE`, a message
every window already handles. Every message-map handler is wrapped so it always
returns an int. `tests/test_host_app_startup.py` executes the startup path against
strict stand-ins for pywin32 that expose only the names the real modules have, and
the first native test runs the application for five seconds and fails on a traceback,
a growing stderr, or an early exit, with its output attached.

Two of the four are the same failure mode as the two found by reading: a call that
returns success while the desktop is unchanged. That is the pattern worth carrying
into the next round: **every action that returns must read the desktop back.**

### Why the test application publishes its state on a timer

This is a property of UI Automation, not a quirk of the test application, and it
will happen to a real one: **a change made through UIA can alter a control without
the application ever receiving the notification a user's change would produce.**
Selecting a combo box item programmatically can set the selection without
`CBN_SELCHANGE`; the equivalent holds for other controls and their notifications.

Two consequences follow, and both are now how this project works.

- A verification that waits for the application's own notification will report a
  control that really did change as broken. The controlled application therefore
  publishes the combo box and check box state on a timer, reading the controls
  themselves rather than trusting its own message queue.
- The runtime verifies an action by reading the control back, never by waiting for
  an event. `select` reads the value it just set and refuses if it did not take;
  that is what turned a false success receipt into a refusal.

The same property explains why a real application may look unchanged to its own
logs after the host acted on it, and why "the application did not notice" is not
evidence that the host did nothing.

## 2. The two defects found before any native run

Neither was visible from the API, the schema or the E1 tests, and both would have
produced a **false success receipt**: the tool reports the action performed, and
the application is unchanged.

- **`keypress` stringified its key list.** The schema sends `keys: ["^a"]`; the
  provider takes one sequence. The backend did `str(kwargs["keys"])` and typed the
  literal text `['^a']` into the application. Fixed in `_key_sequence`, which joins
  the list and refuses an empty one instead of sending nothing.
- **`select` dropped the item.** The schema carries the item in `text`, and the
  backend called `select()` with no argument, which re-selects whatever is already
  current. Fixed: an item-selecting control receives the item, a toggle receives
  nothing, and the result records which happened.

Five E1 tests pin both, and all five are red against the previous code. Nine E1 tests now pin the four native failures as well.

## 3. What this round changed, and what it did not

Changed: the two mappings above; the integrity boundary in `host.windows_act`; the
controlled test application extended with a combo box, a second edit, a check box
and a closable child window — the existing controls are untouched; nine native
tests added for the actions that had none, plus the elevated test.

Not changed: Phase 0, the Phase 0 gate, the five-tool surface, the approval ladder,
the guard, and the reference rules. No new orchestration or policy authority was
introduced, and no dependency was added.

## 4. Application compatibility, stated as a boundary rather than a claim

The evidence supports Win32 and UIA controls, and nothing else. That is not a
formulation; it is what has run.

| Application type | Status | What happens |
|---|---|---|
| Classic Win32 | VERIFIED | the controlled test app and Notepad, driven end to end |
| UIA-exposing applications | CONDITIONAL | the same reader, untested against a real third-party application |
| Browser windows | CONDITIONAL, with a real alternative | the host reads the browser's own window; the Phase 0 Playwright path is the supported route for web content and is proven at E1 and E3 |
| Toolkits that draw their own controls (Tk, and anything similar) | NOT SUPPORTED | one node with an empty name: the information is not exposed to Windows at all. Detected in the sense that no element can be found, and refused in the sense that an action needs a reference |
| Applications with incomplete accessibility trees | NOT SUPPORTED for the missing parts | same as above, for the parts that are missing |

The honest summary: **the host can drive what Windows exposes, and cannot invent
what it does not.** A vision or OCR layer would be the only way past that, and this
round did not build one: the brief requires evaluating mature projects first, and
no core workflow has yet been shown to need it.

## 5. Security boundaries, stated plainly

- **Containment is not a sandbox.** The job object bounds a worker's lifetime and
  guarantees whole-job termination. It does not confine file access, network access
  or the applications the host drives. Nothing in this repository may call it a
  sandbox, and nothing does.
- **Elevation is refused, not attempted.** The host reads the target's integrity
  level and refuses a target above its own before a step is built. It has no code
  path that raises its own privileges: a test asserts that no `ShellExecute`,
  `AdjustTokenPrivileges` or `CreateProcessWithLogonW` appears in the host package.
- **Approvals and the allowlist are the boundary on writes.** Every write action
  passes the Phase 0 approval ladder, and `launch` additionally requires an
  executable named in the owner's allowlist.

## 6. Acceptance status

Phase 1 is **accepted with named conditions**, on the evidence recorded in
`docs/phase1-native-windows-report.md` and `docs/phase1-test-evidence.md`.

- No unresolved BLOCKING limitation remains: `keypress` and `set_value` were the
  two, and both passed natively on the owner's machine.
- The five actions that had no evidence at the start of this round, `keypress`,
  `set_value`, `select`, `focus` and `close_window`, now pass on a real Windows
  desktop in CI (29 of 29 automated native tests, 4 skipped as owner scenarios), and
  `launch` does too. That was E2. As of 27 December 2026 it is E3 as well: the owner
  ran the same suite on his Windows 10 machine in the supported posture at `b2eb30b`
  and got 29 passed, 4 skipped, 1 warning in 44.50 s, and all four owner scenarios
  pass at `4f37150`.
- **The posture was the open condition, and it is closed on his machine.** Every
  earlier E3 measurement was collected from a host at High integrity, on a machine
  with UAC disabled, where no window sits above the host and the boundary cannot be
  exercised. He enabled UAC on 27 December, and the run at `b2eb30b` is the first in
  the posture the design supports: medium host, elevated target, refusal shown. The
  CI runner is still at High integrity, which the host job's own report records, so
  E2 does not cover this and the claim rests on E3.
- **Three owner scenarios were not evidence until tonight.** The lock and video
  tests could pass without the thing they claimed, and the real-input test could not
  say what it saw. They were fixed at `4825748` and re-run at `4f37150`, where the
  lock took 10.79 s and the video 120.28 s: numbers a broken probe cannot produce.
- The conditional capabilities have fallbacks that are safe today, and each is
  named in the matrix rather than implied.
- **The gate policy is capability-aware, and it is final.** `windows_host_agent`
  stays optional in the capability spec, because a release that does not target the
  host must not be blocked by its absence. A release that enables it targets it, and
  targeting makes it required for that decision: `aggregate(..., targeted=...)`, or
  `python -m sovereign_twin gate --target windows_host_agent`. A host capability that
  is FAIL, INCOMPLETE, missing, or a PASS with nothing executed behind it blocks the
  release; the same release without the target is unaffected. Ten tests in
  `tests/test_gate.py` pin both directions.
- **The gate is connected, not just capable.** The release workflow waits for the
  host job of the same commit, downloads its artifact from that run, and refuses it
  unless its commit and the run's `headSha` both match the release candidate; then it
  calls the gate with `--target windows_host_agent`. How that works, and every case
  it refuses, is in `docs/release-gate-host-evidence.md`.
- The documentation matches the implementation at the commit this file ships with;
  where a claim has no evidence behind it, the row says NATIVE PENDING.

### What remains, by its effect on the intended workflows

| Limitation | Class | Effect on the work the host is for |
|---|---|---|
| Toolkits that draw their own controls (Tk, and similar) | CONDITIONAL | that application cannot be driven; use one that exposes its controls, or the runtime's own file and document tools |
| Incomplete accessibility trees | CONDITIONAL | the missing parts cannot be referenced; the host reports no element rather than acting on a guess |
| Browser windows | CONDITIONAL, with a real alternative | drive web content through Playwright, which is proven at E1 and E3; the host reads the browser's own window only |
| The integrity boundary is proven at E3 only | CONDITIONAL | the claim holds on his machine; the CI runner is elevated, so it cannot exercise it, and a medium-integrity CI path would make it continuous |
| The detector is proven on one machine, one session | NON-BLOCKING | on a machine it has not seen, a grant cannot be refreshed; that is the safe direction of the failure |
| Containment bounds lifetime, not file or network access | NON-BLOCKING for the host's actions | the host drives applications; it does not sandbox them, and nothing in the repository calls it a sandbox |
| One action at a time, and the foreground rule | NON-BLOCKING | no parallelism inside a desktop session is offered, by design |
