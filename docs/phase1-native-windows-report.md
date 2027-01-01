# Phase 1 — Native Windows Report

What the Windows Host Agent was measured against, on which machine, at which
evidence class, and what the result does and does not establish. Written after the
eleven native runs and the two Windows CI runs of this round, and current to the
tip it names.

**Machine:** the owner's Windows 10 Pro 22H2, build 10.0.19045, Python 3.12.10.
**Branch:** `phase-0-reuse-first`.
**Green native run:** tip `b2eb30b`, 27 December 2026, evening EET: 29 passed,
4 skipped, 1 warning in 44.50 s, from a medium-integrity window after UAC was
enabled on the machine. That is the posture the design supports.
**Superseded:** an earlier run at the same tip, 41.60 s, was collected from a host at
High integrity with UAC disabled, where no window sits above the host.
**The run before it:** tip `47b341c`, 27 December 2026, 01:07 EET: 22 of 22, on the
suite as it stood then.
**Suite as it stands at `b2eb30b`:** 33 native scenarios, 29 of which run unattended
and 4 of which need a person; 460 passed, 33 skipped on the build machine.

## 1. The result

| What ran | Where | Result |
|---|---|---|
| The automated native suite, at `b2eb30b`, medium host | the owner's machine | **29 passed, 4 skipped, 1 warning in 44.50 s** |
| The same suite, at `b2eb30b`, elevated host | the owner's machine, earlier the same evening | 29 passed, 4 skipped in 41.60 s, **superseded**: the posture is one the design forbids |
| The keyboard scenarios, at `47b341c` | the owner's machine, run separately | **3 passed** (2.58 s, 14.08 s, 120.15 s) |
| The owner scenarios, at `4f37150` (the commit under test; `62097c6` is docs-only on top), medium host | the owner's machine, run separately | **all four passed**: `reports_real_input` 1.35 s, `lock_and_unlock` 10.79 s, `video_or_reading` 120.28 s, `elevated` 1.67 s. The first three were re-run against tests fixed at `4825748`; the earlier 2.25 s and 120.27 s are withdrawn |
| The same three, at `b2eb30b` | the owner's machine, earlier | 1.02 s, 2.25 s, 120.27 s, **not evidence**: two of the tests could pass without the thing they claimed |
| The elevated refusal, at `b2eb30b`, medium host | the owner's machine | **passed** in 1.67 s against a Notepad started with `Run as administrator`, naming both levels and leaving the window untouched |
| The native suite in total | the owner's machine | **22 of 22 at `47b341c`**, then **29 of 29 automated at `b2eb30b`**, with the four owner scenarios still to run |
| The host tests on Windows | `windows-2022` CI | **green at every tip it has run since the Chromium step was added**, most recently `b2eb30b`: 436 passed, 3 skipped, 33 deselected, and 29 passed with 4 skipped in the native step (see §5) |
| The whole suite off Windows | build machine | 439 passed, 33 skipped |

The three keyboard scenarios are not optional decoration. Two of them are the only
evidence that the activity detector reads a real desktop at all, and the third is
the only evidence that it correctly *ignores* two minutes of a video playing. A
detector that reports nothing passes a "no input was reported" test trivially, so
the three are meaningful only together: real input is reported, injected input is
not, a lock is noticed, and a person sitting still is not mistaken for activity.

## 2. The eleven runs, and what each one cost

Each run found a real defect in code that was green at E1. That is the pattern
worth reading, not the individual fixes: the fake desktop agreed with the code
because the same person wrote both.

| Run | Result | What it found |
|---|---|---|
| 1 | 5 passed, 10 failed, 3 skipped | four defects: the responsiveness probe read `WM_NULL`'s message result, a quarantined session leaked between tests, the receipt test never started the application, and the activity observer's ctypes signatures were 32-bit |
| 2 | 2 passed, 1 failed, 2 skipped, 14 errors | `CreateJobObject(None, None)` — pywin32 refuses a `None` name before any Win32 call, so containment was never established; and the injected-input test asserted the opposite of the design |
| 3 | 4 passed, 3 failed, 14 errors | the containment fix landing; the errors were the same cause until it did |
| 4 | 4 passed, 1 failed, 3 skipped, 14 errors | the same 14 errors, and a single remaining failure |
| 5 | 11 passed, 7 failed, 4 skipped | the host cannot drive a Tk application: Tk draws its own widgets, so no element inside it exists for Win32 or UIA |
| 6 | 12 passed, 6 failed, 4 skipped | the test application rewritten as a real Win32 window, which is what the host can actually drive |
| 7 | 14 passed, 4 failed, 4 skipped | three of the four were the tests being wrong: a second database, a deadline applied to an idle session, and a window list read from the wrong surface |
| 8 | 16 passed, 2 failed, 4 skipped | a test looked a name up without requiring a non-null reference; and an owned dialog was missing from a UIA desktop walk |
| 9 | 17 passed, 2 failed, 3 skipped | a window the action itself destroyed was treated as a provider failure; and the registry question opened |
| 10 | 18 passed, 1 failed | every reference in a second read of a window was null: the registry treated a repeated element as a collision with itself |
| 11 | 19 passed, 3 skipped, 0 failed | green |

Runs three and four are recorded by result rather than by cause: they were the
containment fix landing, and no distinct defect appeared in them.

## 3. The defect that mattered most

The tenth run's failure is the one to read. `RefRegistry.register` treated any
reference already in its table as a collision, and `register_tree` registers every
identity on every read. The consequence was not a corner case: **the host could
act on a window once and never again**, because the second read of any window
poisoned every reference in it. Every E1 test passed throughout, because the fake
trees were small and a second read in the same shape never happened.

Worse, one E1 test asserted the defect as a requirement —
`tests/test_host_refs.py::test_two_indistinguishable_elements_are_both_refused`
called `register` twice and demanded the second call fail. A test that encodes a
bug is worse than no test, because it defends the bug: fixing the registry meant
breaking a green test, and a green suite read as proof the behaviour was intended.
The rule it meant to state is right, but it is only decidable across a whole read,
which is where it now lives. Fixed at `3fdd898`, green natively at `47b341c`.

## 4. What E3 proves, and what it does not

**Proven on a real desktop:**

- containment: a real job object, a suspended spawn, `IsProcessInJob`, and a kill
  confirmed dead;
- the responsiveness probe against a healthy window and an unresponsive one;
- window enumeration through `EnumWindows`, including an owned dialog;
- the element tree, references, and the rule that a second read of the same window
  keeps its references;
- `invoke`, a physical click, and typing into a real edit control;
- a dialog the action destroys, reported as `window_absent` rather than as a
  provider failure;
- screenshots as artifacts, and a tampered screenshot failing verification;
- the post-condition readers against real state;
- `keypress`, `set_value`, `select` on a combo box and on a check box, `focus`,
  `close_window`, and `launch` with its refusal, all at `b2eb30b` on his machine,
  after CI had already shown them;
- the foreground and session signals, and the activity detector: real input
  reported, injected input ignored, a lock noticed, a video ignored (at `47b341c`,
  and not yet re-run on the suite as it stands);
- quarantine after an action is killed by its deadline;
- the two refusal paths that need a real provider to refuse.

**Not proven anywhere:**

- the elevated-session path on any machine other than his, and on CI: the
  `windows-2022` runner is at High integrity, so no window there sits above the host
  and the refusal cannot be exercised there;
- the detector's behaviour on any other machine, and in a remote or multi-monitor
  session: the four owner scenarios are one desktop, one session;
- a real screenshot matching the real screen beyond the tamper check;
- any application other than the controlled Win32 test app and Notepad.

**Proven at E1 only, still:** the provider seam's error taxonomy, the classifier's
four categories, the approval digest binding and single use, the recovery ladder,
and every invariant that is assembled rather than measured.

## 5. The Windows CI job: two failures, then green

The host's own job (`.github/workflows/windows-host.yml`) had never run before this
round. Its history is short and worth stating in full, because its green state was
not where it started.

**The first two runs, at `d9fa807` and at `47b341c`: failed, for the same reason.**

```
FAILED tests/test_browser.py::test_extracts_text_and_screenshots
FAILED tests/test_browser.py::test_session_closes_cleanly
2 failed, 409 passed, 3 skipped, 22 deselected in 25.37s
```

Both are Phase 0 tests that drive a real browser, and the job installed the Python
packages without the browser binary: `Executable doesn't exist at
...\ms-playwright\chromium_headless_shell-1260\...`. Phase 0's own Windows job
installs Chromium explicitly; this job did not. The step is now in it.

What those failures did establish, and it is worth keeping: **409 host tests passed
on Windows Server 2022**. That is E2 for the host unit and adapter tests, from a
real CI run rather than from the owner's laptop. The capability step also refused
the run, as designed — a skipped native suite is a failure, not a pass.

**Since the step was added the job has been green on every tip it has run**, most
recently at `b2eb30b` on 27 December 2026. Every step passes:

| Step | Result |
|---|---|
| Install Chromium for Playwright | success |
| Host unit and adapter tests on Windows | 436 passed, 3 skipped, 33 deselected in 38.94 s |
| The five tools register on Windows | success |
| Native suite (real UIA, real input, real kills) | 29 passed, 4 skipped in 25.97 s |
| Host capability (a skipped native suite is a failure, not a pass) | `PASS` — "29 native tests executed and passed, 4 skipped" |

**The runner is at High integrity too.** The job's own capability report records it
(`"host_integrity": "high"`, `"establishes_integrity_boundary": false`), and the
native step prints the banner saying so. The consequence is worth stating without
softening: the supported posture, a host at medium integrity with an elevated target
above it, has not been exercised on the runner or on the owner's machine.

This report deliberately does not count runs: every push starts another one, and a
count would be wrong within minutes. **The Actions page is the authority on the
job's current state; this document is a dated statement about it.** What the green
run does not say is three things: that the job is stable, since passing at the tips
it has run is not the same as surviving time, a dependency change or a runner image
update; that it says anything about the owner's Windows 10 machine, because the
runner is Windows Server 2022 and that is E2, not E3; or that the keyboard scenarios
ran there, because they skip, which is why the CI native result is 19 of 22.

## 6. What a reviewer should read first

1. `docs/phase1-known-limitations.md`. Read it before any claim in this repository.
   It is the only document whose job is to say what is not true yet.
2. `src/sovereign_twin/host/windows_refs.py`. The reference rule, and the
   ambiguity decision that took ten native runs to find.
3. `src/sovereign_twin/host/guard.py` and `host/worker_process.py`. One action at a
   time, containment, deadlines, and quarantine.
4. `src/sovereign_twin/host/policy.py`. The classifier sits in front of the Phase 0
   approval ladder rather than beside it.
5. The A17 exception in `docs/phase1-implementation-report.md`. It is the only edit
   inside the protected boundary, and it is recorded with the owner's words.

## 7. Release recommendation

**Accept Phase 1 as a working Windows host agent, on this evidence, with the limits
in §4 named in the acceptance.** The host has driven a real Windows desktop end to
end, reading, referencing, invoking, clicking, typing, keying shortcuts, setting
values, selecting, focusing, launching, closing, verifying and refusing, with 29 of
29 automated native tests passing on the owner's machine at `b2eb30b` from a medium
host, a Windows CI
job that is green at every tip it has run since its own setup was fixed, and no
failing test anywhere; what it has not done is prove the four owner scenarios, the
elevated refusal among them, or that its CI job stays green over time.

The three items that would change this verdict are, in order of value: time and
dependency churn passing over the host job without a failure, so that its green
state becomes a history rather than a state; a medium-integrity CI path, without
which the integrity boundary stays an owner-machine claim; and a second desktop for
the four owner scenarios, since every one of them ran on one machine in one session.

The posture itself is no longer open. He enabled UAC on 27 December, and the run at
`b2eb30b` is the first taken in the posture the design supports: medium host,
elevated target, refusal shown. The gate policy is settled too: the host capability
is required for any release that targets it and does not block one that does not.

## 8. Owner-machine evidence after Phase 1: the host tools in the runtime (1 January 2027)

The host tools used to be reachable only from `python -m sovereign_twin.host`. At
`1c84bf5` `build_runtime` registers them on Windows when the owner enables the host,
and on his laptop at `788053b` one of them was run through the runtime path:

- `host tools: 6` — the runtime registered all six, with the host enabled;
- `host.windows_list_windows` executed through the registry, the policy engine, the
  executor and the ledger;
- `state: committed | verified: True`, `count: 16` windows, `ledger ok: True`;
- read-only: it lists windows, sends no input, clicks nothing, types nothing and
  launches nothing, and the run wrote only under `%TEMP%`.

This is E3 for the registration and the call path, and it is one tool exercised
once. It does not claim that all six were exercised on his machine; the native
suite's evidence above is what covers the rest.
