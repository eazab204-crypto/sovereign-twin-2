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
| 5a | Send keyboard shortcuts | `keypress` → pywinauto `type_keys` | **none yet**: `test_keypress_sends_a_shortcut_the_application_obeys` is written and awaits a native run | was BLOCKING, now pending | the mapping had a defect, fixed below; no fallback for shortcuts | NATIVE PENDING |
| 6 | Set values in input controls | `set_value` → `set_edit_text`, falling back to typing | **none yet**: `test_set_value_writes_the_value_the_application_reads` awaits a native run | was BLOCKING, now pending | none needed if the test passes | NATIVE PENDING |
| 7 | Select items and toggle controls | `select`, item for item-selecting controls, toggle otherwise | **none yet**: `test_select_picks_the_named_item_in_a_combo_box`, `test_select_toggles_a_check_box` | CONDITIONAL | click the item then type; both paths are implemented and the item path was defective until this round | NATIVE PENDING |
| 8 | Focus and activate | `focus` → `set_focus` | **none yet**: `test_focus_moves_the_keyboard_focus_the_application_can_see` | CONDITIONAL | click then act, which the foreground rule already requires | NATIVE PENDING |
| 9 | Open windows | `host.windows_launch`, executable allowlist, approval | **none yet**: `test_launch_starts_an_allowlisted_executable` and the refusal test | CONDITIONAL | the application is already open; the allowlist refuses anything unnamed | NATIVE PENDING |
| 9a | Close windows | `close_window`, approval for every window | **none yet**: `test_close_window_closes_the_window_it_names`; the approval requirement itself is E1 + E3 | CONDITIONAL | the owner closes it | NATIVE PENDING |
| 10 | Dialogs, confirmations, application errors | `invoke` on the dialog, `window_absent` post-condition, unresponsive reported not retried, stale ref refused | E3 + E2: three native tests | NON-BLOCKING | none | VERIFIED |
| 11 | Save, open and verify files through the desktop | no host-specific capability; it is typing into a dialog | none | CONDITIONAL | use the runtime's file tools rather than the GUI, which is safer and already proven | CONDITIONAL |
| 12 | Elevated applications | `host/integrity.py` reads the target's integrity level; `host.windows_act` refuses a target above the host before any step is built | **none yet**: `test_an_elevated_target_is_refused_natively` needs an elevated window and a person | CONDITIONAL | the owner performs elevated steps; the refusal is the boundary | NATIVE PENDING |
| 13 | Owner activity vs agent input | vendored observer, presence-only; injected input filtered | E3: key 2.58 s, lock 14.08 s, video 120.15 s, injected ignored | NON-BLOCKING | boundary: one machine, local session | VERIFIED |
| 14 | Recovery from timeouts, stale refs, process failure, uncertain outcomes | guard, job object, quarantine, `effect_unknown` verifiers | E3 + E2: killed action quarantined, unresponsive reported, stale ref refused | NON-BLOCKING | none | VERIFIED |

## 1. The two defects this round found, before any native run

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

Five E1 tests pin both, and all five are red against the previous code.

## 2. What this round changed, and what it did not

Changed: the two mappings above; the integrity boundary in `host.windows_act`; the
controlled test application extended with a combo box, a second edit, a check box
and a closable child window — the existing controls are untouched; nine native
tests added for the actions that had none, plus the elevated test.

Not changed: Phase 0, the Phase 0 gate, the five-tool surface, the approval ladder,
the guard, and the reference rules. No new orchestration or policy authority was
introduced, and no dependency was added.

## 3. Application compatibility, stated as a boundary rather than a claim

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

## 4. Security boundaries, stated plainly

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

## 5. Acceptance status

Phase 1 is **accepted with named conditions**, on the evidence recorded in
`docs/phase1-native-windows-report.md` and `docs/phase1-test-evidence.md`.

- No unresolved BLOCKING limitation remains once the two pending action tests pass
  natively: both are written, and neither can be claimed until it has run.
- The conditional capabilities have fallbacks that are safe today, and each is
  named in the matrix rather than implied.
- The documentation matches the implementation at the commit this file ships with;
  where a claim has no evidence behind it, the row says NATIVE PENDING.
