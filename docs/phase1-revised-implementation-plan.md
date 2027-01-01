# Phase 1 implementation plan - Windows Host Agent

**Project:** Sovereign Twin 2.0
**Baseline:** `main` at `816f1f95e19303bbeb96d8f61e2d89b0275ecb3c`
**Revision:** 9 - 26 December 2026, with the final targeted consistency correction applied inside the same revision identity (T0 is a measurement rather than a success gate; the containment and termination test inventory is unified in T5). Replaces the direct-child kill on the timeout path with an explicit whole-job termination procedure (`TerminateJobObject`, verified through `ActiveProcesses` and the process wait handle), spawns the worker with `win32process.CreateProcess` because `subprocess.Popen` cannot resume a suspended child, and states the Phase 0 boundary in the four classes of A17. Revision 8 closed O3 and O4 (D13, D14) and introduced A17. **No acceptance requirement is weakened, no invariant is relaxed, no dependency edge changes, and the graph remains acyclic.**
**Status:** plan only. Nothing here is implemented. **Implementation remains unauthorized and every gate below stays closed until the owner approves.**
**Interpreter:** Python 3.12, selected by the owner on 26 December 2026 (D14). The 3.14 migration design is retained as an appendix for the record (section 11) and is not adopted.

---

## 1. Shape of the work

Eleven implementation tasks, `T0` through `T10`, plus one closure gate, `T5-A`. Three produce no production code: `T0` (a measurement), `T2` (a gate on his machine) and `T5-A` (a closure record).

Estimated new code: roughly 1,890 to 2,335 own lines (estimate) plus roughly 350 to 450 vendored MIT lines, across eleven new modules (`windows_backend`, `windows_refs`, `windows_worker`, `windows_guard`, `availability`, `activity`, `presence`, `windows_tools`, `cli`, `config`, `errors`), one vendored package, tests, and one additive migration. **The Phase 0 boundary is an enumeration (A17):** every existing file under `src/sovereign_twin/` and `tests/` stays byte-identical, and the only modified files are two dependency manifests at the repository root - `pyproject.toml` (one added `host` optional-dependency group) and `requirements.txt` (one appended block) - plus rows in two documentation registers. The host tools are registered from a separate entry module (`host/cli.py`, `python -m sovereign_twin.host`), which called the unchanged `build_runtime` and then registered. **Superseded 1 January 2027:** `build_runtime` registers the host tools itself at `1c84bf5`, and the entry point reuses that registration.

### Task index

| Task | Title | Size | Depends on | Produces |
|---|---|---|---|---|
| T0 | Playwright Windows 10 practical-compatibility measurement | none (a run) | - | Evidence artifact, not code |
| T1 | Pin the providers, add configuration | S | - | Manifest, settings, licence register rows |
| T2 | **Native pywinauto smoke test on the owner's machine (gate: five PASS)** | S | T1 | Evidence artifact, not code |
| T3 | Provider seam and the read path | M | T2 | `host/windows_backend.py` |
| T4 | Element refs and staleness | S | T3 | `host/windows_refs.py` |
| T5 | Host worker, deadlines, containment, lease, availability grant, session safety. Two gates: **T5-I** and **T5-A** | L | T3 | `host/windows_worker.py`, `windows_guard.py`, `activity.py`, `presence.py`, `_vendor/openadapt_input/`, `availability.py`, migration |
| T6 | The five tools and the separate entry path | M | T3, T4, **T5-I** | `host/windows_tools.py`, `host/cli.py` |
| T7 | Verifiers and the effect-unknown path | M | T6 | Verifiers in `host/windows_tools.py` |
| T8 | Risk classes and approvals for sensitive actions | S | T6 | Classifier in `host/windows_tools.py` |
| T9 | Native Windows test suite, including N1 to N5 | M | T6, T7 | `tests/test_host_native.py` |
| **T5-A** | **T5 final acceptance (closure gate, no code)** | none | T5, T9 | The acceptance record: thirteen invariants at E1 plus N1 to N5 at E3 |
| T10 | CI and acceptance wiring | S | T9, T5-A | Workflow and gate changes |

Every task appears exactly once, and no task is a prerequisite of itself.

### The dependency graph, and why it has no cycle

```
T0   (no code, independent: the browser measurement on his machine)

T1 -> T2 -> T3 --+--> T4 ------+
                 |              +--> T6 --+--> T7 -> T9 -> T5-A -> T10
                 +--> T5-I -----+         +--> T8
```

`T6` needs both `T4` (refs) and `T5-I` (the guard). `T9` needs `T6` and `T7`. `T5-A` needs `T9`'s native evidence. `T10` needs `T9` and `T5-A`.

Topological order: `T0, T1, T2, T3, T4, T5-I, T6, T7, T8, T9, T5-A, T10`. Every edge points forward, so the graph is acyclic by construction.

**T0 is sequenced first by instruction, not by a dependency edge.** The sequencing decides when it runs: T0 before T1, with its result recorded. The absent edge is what makes its result non-blocking: nothing downstream depends on T0 passing, so a Playwright failure cannot stop T1, T2 or any later host task. The two facts are deliberately separate, and neither is a contradiction of the other.

**The cycle Revision 4 had.** T6 depended on T5; T7 on T6; T9 on T6 and T7 - and T5's final acceptance required N1 to N5, which T9 produces. T5 waited on T9, T9 waited on T6, T6 waited on T5. It was a modelling error, not a design problem.

**The fix, and why it weakens nothing.** T5 has two gates: **T5-I** (implementation: code exists and all thirteen invariants pass at E1 against `FakeBackend` and `FakeActivitySource`, plus I1, I2, I8 and I9 at E2) unblocks T6, T7 and T8; **T5-A** (all thirteen at E1 **and** N1 to N5 at E3) closes T5, and nothing else does.

**Revision 7 adds no edge and removes none.** Containment (A14) is enforced inside T5's implementation; the Python decision (section 11) changes no task boundary.

---

## 2. Tasks

### T0 - Measure Playwright's Windows 10 practical compatibility (no code)

**Why:** Playwright's current documentation lists Windows 11 and Windows Server 2019+ as supported, and no longer lists Windows 10. Phase 0's Windows evidence came from a `windows-2022` runner. Official support and practical compatibility are different claims, and only a run on his machine settles the second one.

**Steps, on his machine, in the existing virtual environment:** browser install and launch; navigation against a local page; DOM inspection and a locator interaction; a screenshot saved and re-hashed; a file upload and a file download; context and session lifecycle (a second context opens clean); graceful shutdown and error handling (closing twice, an invalid URL, a selector that never appears). Firefox and WebKit are optional, recorded separately, and WebKit never gates acceptance.

**Outcome, per step:** `PASS` means the step worked; `FAIL` means it did not, with the error, the environment and the exact call recorded; `NOT REPRODUCIBLE` and `NOT RUN` are recorded where applicable, and neither is ever counted as a pass.

**Outcome, for the capability as a whole:** one of three states, derived from the steps and recorded with the artifact.

| Capability state | When it is recorded | What follows from it |
|---|---|---|
| `operational` | All seven steps pass on his machine | Browser automation is available, and the Windows 10 limitation is recorded as measured rather than assumed |
| `limited` | Chromium launches and drives a page, but at least one step fails, for example download or upload | Browser automation is available for the steps that passed, and each failing step is named as a limitation with its error. Nothing is silently upgraded |
| `unavailable` | Chromium cannot launch or cannot drive a page at all | Browser automation is not available on that machine in Phase 1. This is a browser-provider limitation, and it is recorded as such |

**No Windows 10 compatibility claim is made from T0's absence or from E1 or E2.** Only a recorded E3 run on his machine produces any of the three states.

**Non-blocking rule:** a Playwright failure on Windows 10 does not invalidate the Windows Host Agent and does not block any desktop automation task.

**Sequencing rule, which is separate from the non-blocking rule.** T0 runs first, before T1, and its result is documented. That is an instruction about order, and it is deliberately not a dependency edge: T0 is a measurement and an evidence task, not a mandatory success gate for the Windows Host Agent. If T0 fails, T1, T2 and every subsequent host task proceed, and the browser capability is classified `limited` or `unavailable` in its own record. The only thing a T0 failure changes is what the documentation may claim about browser automation.

**Acceptance:** one artifact per step with the Chromium version and OS build, plus the capability classification for the run. Depends on: nothing. Sequenced before T1 by instruction, not by an edge, so its result cannot block T1.

### T1 - Pin the providers and add configuration (small)

**Files:** `pyproject.toml` and `requirements.txt` (additive only), `host/config.py` (new: `HostSettings`), `host/.env.example` (new), `docs/dependency-license-register.md` (rows). **Not touched:** `src/sovereign_twin/config.py`, `.env.example`, and every other existing file under `src/` and `tests/`.

**Work:**

- The five pins, each with a comment naming its decision:
  - `pywinauto==0.6.9` (BSD-3-Clause) - the provider (D1).
  - `Pillow==13.0.0` (`MIT-CMU`, as Revision 5 pinned).
  - `pywin32==312` (PSF) - job objects, session state, `GetLastInputInfo` (A14, D1's win32 backend).
  - `comtypes==1.5.1` (MIT) - the COM/UIA binding pywinauto's uia backend imports.
  - `psutil==7.2.2` (BSD-3-Clause) - child supervision in the guard.
- **Why the last three are explicit:** `pywinauto==0.6.9` declares `install_requires=['six']` and pulls `comtypes` and `pywin32` through an environment-marked extra with no version constraints (`setup.py:108-121`). Without pins the native gate would record "pywinauto 0.6.9" while running an arbitrary pywin32, whose `win32job` behaviour A14 depends on.
- Put those five pins in exactly two places, and nowhere else: a **new** `[project.optional-dependencies] host` group in `pyproject.toml`, and one appended commented block in `requirements.txt`. They are **not** added to `[project.dependencies]`: Phase 0 must keep installing without them, and a required dependency would change every existing install. The `requirements.txt` block is needed because `requirements-dev.txt` chains that file and it is the install path `README.md` and `docs/windows-install.md` document; the `pyproject.toml` group is needed because that file is the project's declared dependency list. **Both changes are additive only:** no existing line changes, and `requires-python`, `license`, `dependencies`, the `dev` and `openhands` groups and the build system stay as they are.
- Add `host/config.py` with a frozen `HostSettings` dataclass: the `ST_HOST_*` fields listed in the integration architecture, section 3.1, all defaulting to off or empty, plus `ST_HOST_PRESENCE_SOURCE` (`observer` | `handwritten`, default `observer`) - the withdrawal path D8 requires - with its own `from_env` and `redacted()`. `Settings`, `Settings.from_env` and `Settings.redacted()` are **not** edited.
- Document the host variables in a new `host/.env.example`. The root `.env.example` stays the Phase 0 record and is not edited.
- Record all five rows in the licence register with the source of each licence value.

**Tests (new file `tests/test_host_config.py`, not an edit to `tests/test_config.py`):** every `ST_HOST_*` default is off or empty; an explicit value parses; `HostSettings.redacted()` stays secret-free; the presence-source setting rejects an unknown value; `Settings.from_env` produces an object identical to the one it produced before this change.

**Acceptance:** `python -m pytest tests -q` green on Linux, where none of the Windows packages is installed and nothing imports them at module scope. Complexity: S. Depends on: nothing.

### T2 - Native pywinauto smoke test on the owner's machine (gate, no production code)

**Why this is a gate:** pywinauto installing is not evidence that it works. A package can install cleanly and still fail to enumerate windows, read a UI Automation tree, or send input on a specific build and session. Everything after this task assumes the provider works.

**Environment required:** Windows 10 Pro 22H2, Python 3.12.x, an interactive desktop session - not a service session and not a disconnected RDP session.

**The five checks:** (1) install and import, recording the resolved versions of `pywinauto`, `pywin32`, `comtypes` and `psutil`; (2) desktop and window discovery through both `uia` and `win32`, with the difference recorded; (3) UIA tree inspection of a harmless application, with a known control found by `control_type` and its value read; (4) controlled interaction - type a string and read it back, click a button and read the change; (5) timeout and error handling, itself bounded: a non-existent pid, a destroyed element, and a deliberately unresponsive window, with the last one running in a separate child process with a deadline, `terminate()` then `kill()`, a grace period, and `poll()` non-None before the harness continues.

**Gate rule (D11, and stricter than Revision 5):** **all five checks must be `PASS`.** A missing, skipped, `NOT RUN` or `NOT REPRODUCIBLE` check leaves the gate closed. Revision 5 accepted "a recorded result"; the owner has since made the rule explicit, and it is recorded as D11.

**What the record must contain:** the OS build, the Python version, the four resolved dependency versions, the DPI scaling factor, whether the session is elevated, and the raw output of each of the five checks.

**The probe's scaffolding:** the 30-line copy of the terminate/kill/wait sequence from Revision 5 is deleted from the plan. T2 runs the unresponsive-window call in a plain `subprocess` child, and the code is recorded as temporary probe scaffolding to be deleted at T5-I, with a test that the suite afterwards uses the real worker's path.

**Acceptance:** one artifact with five `PASS` results, the environment facts, and an explicit timeout record from check 5 showing the child was confirmed dead before the harness continued. A harness that hangs is a FAIL. Complexity: S. Depends on: T1.

### T3 - Provider seam and the read path (medium)

**Files:** `host/__init__.py`, `host/windows_backend.py`, `host/errors.py`.

**Work:** the six-method `WindowsBackend` protocol (`list_windows`, `read_tree`, `resolve`, `invoke`, `screenshot`, `launch`); `NullBackend` refusing everything off Windows; `PywinautoBackend` over `Desktop(backend="uia")` and `Desktop(backend="win32")` with depth and node caps and per-call `Application(...).connect(handle=...)`; DPI awareness declared once at construction; and the error taxonomy (`HostUnavailable`, `StaleRef`, `AccessDeniedByIntegrity`, `HostTimeout`, `ApplicationUnresponsive`, `DesktopSuspect`, all subclassing `SovereignError`).

The responsiveness probe uses pywinauto's `send_message_timeout(..., SMTO_ABORTIFHUNG)` rather than a hand-rolled `ctypes` call.

**Tests:** against `FakeBackend` - enumeration shape, caps respected, `resolve` on a missing element raises `StaleRef`, `HostUnavailable` is reported rather than swallowed.

**Acceptance:** imports on Linux; both implementations satisfy the protocol; no pywinauto import at module import time. Complexity: M. Depends on: T2.

### T4 - Element refs and staleness (small)

**Work:** a ref is `r` plus a short hash of `{window_handle, runtime_id, control_type, automation_id, name, class_name, rect}`; `resolve` re-reads and compares; a mismatch raises `StaleRef`; refs are namespaced per task.

**Tests:** hash stability; a changed rectangle or name changes the ref; a ref from task A is refused in task B; two identical controls produce an ambiguity refusal rather than a guess.

**Acceptance:** the property "an action can never be sent to an element that is not the one that was read" is covered by a test that mutates the fake desktop between read and act. Complexity: S. Depends on: T3.

### T5 - Host worker process, containment, deadlines, availability grant, session safety (large)

**Files:** `host/windows_worker.py`, `host/windows_guard.py`, `host/availability.py`, `host/activity.py`, `host/presence.py`, `host/_vendor/openadapt_input/` (`windows.py`, `LICENSE`, `NOTICE.md`, `__init__.py`), `src/sovereign_twin/migrations/0002_host_session.sql` (discovered by `migrations.py`, which globs `migrations/*.sql` - no registration edit), tests.

**1. Worker process.** `python -m sovereign_twin.host.windows_worker` starts, owns one pywinauto session, and serves one request at a time over stdin/stdout JSON lines. It holds no policy, no ledger and no task state.

**2. Containment is a precondition (A14 - this replaces Revision 6's fallback).**

```
hJob     = win32job.CreateJobObject(None, None)            # non-inheritable handle
win32job.SetInformationJobObject(hJob, JobObjectExtendedLimitInformation,
                                 {"LimitFlags": 0x2000})   # KILL_ON_JOB_CLOSE only
(hProcess, hThread, pid, tid) = win32process.CreateProcess(
        ..., creationFlags=win32process.CREATE_SUSPENDED)  # the child executes nothing
win32job.AssignProcessToJobObject(hJob, hProcess)          # takes a process HANDLE
win32job.IsProcessInJob(hProcess, hJob)                    # must be True
win32process.ResumeThread(hThread)                         # only now may it run
```

`subprocess.Popen` cannot be used here: it exposes no thread handle, so nothing in that API can resume a suspended child. The guard owns `hJob`, `hProcess`, `hThread` and the pipe handles, and reads liveness from `WaitForSingleObject(hProcess, 0)` rather than `Popen.poll()`.

Two handle rules make the containment real. The **job handle is created non-inheritable** and the pipes are the only inherited handles, because a child holding the job handle would keep the job alive after the parent closed its own and `KILL_ON_JOB_CLOSE` would never fire. And **`BREAKAWAY_OK` and `SILENT_BREAKAWAY_OK` are never set**, so a descendant cannot leave the job and `CREATE_BREAKAWAY_FROM_JOB` fails.

Any failure in that sequence - the job cannot be created, the limits cannot be set, the assignment fails, `IsProcessInJob` returns false, or the thread cannot be resumed - **terminates the still-suspended child, closes the handles, records the exact failure (step and WinError), and quarantines the session.** Nothing is dispatched, because the worker never ran. There is no weaker mode.

**Why there is no safe fallback.** Terminating the direct child does not establish that its descendants are dead. Enumerating descendants with `psutil` and killing each is a race: a descendant can spawn between the enumeration and the kill. Neither mechanism proves complete tree termination, so neither may be treated as equivalent. The only accepted mechanisms are ones that make the tree die by construction: a job object, a container, or a separate session. If the job object is unavailable, the honest answer is quarantine, not a smaller guarantee.

**3. Termination, when containment was established - whole-job, verified.** Send one request and wait with the deadline. On expiry:

```
1  ledger: host.session.suspect {operation_id, deadline_ms}
2  win32job.TerminateJobObject(hJob, EXIT_CODE_TIMEOUT)   # every process currently assigned
3  bounded loop, until ST_HOST_JOB_VERIFY_TIMEOUT_S (5 s), every ST_HOST_JOB_VERIFY_POLL_S (50 ms):
      active = win32job.QueryInformationJobObject(
                   hJob, win32job.JobObjectBasicAccountingInformation)["ActiveProcesses"]
      dead   = win32event.WaitForSingleObject(hProcess, 0) == win32event.WAIT_OBJECT_0
      if active == 0 and dead: verified
4  verified -> record host.session.terminated {attempts, elapsed_ms, active=0, exit_code}
                close hProcess, hThread, then hJob; state -> recovering
   not verified -> record host.session.quarantine {attempts, elapsed_ms, last_active,
                last_dead, winerror}; keep hJob open; state -> quarantined
```

**The verification primitive is `ActiveProcesses`, not the pid list.** pywin32 builds `JobObjectBasicProcessIdList` with `PyTuple_New(NumberOfAssignedProcesses)` and fills only the first `NumberOfProcessIdsInList` entries, leaving the rest unset; when a process has terminated but not been reaped the two counts differ, so the tuple's length is not a liveness signal and it must not be iterated. `ActiveProcesses` is a plain integer in a dict.

**Liveness of the direct worker is the wait handle, not the exit code.** `GetExitCodeProcess` cannot distinguish a running process from one that exited with 259; `WaitForSingleObject(hProcess, 0)` can.

**Handle lifetime.** The job handle stays open for the worker's life, because `KILL_ON_JOB_CLOSE` fires on the last close. It is closed in exactly one place: after the verification record is written, in the verified branch. In the failed branch it is deliberately left open to the process lifetime, which keeps the backstop armed until the agent exits. The ledger records observations, never the handle.

**4. No overlap.** The session manager holds at most one outstanding request; while one is outstanding, and while the session is `suspect`, `recovering` or `quarantined`, every new desktop action is refused with `DesktopSuspect`. There is no queue.

**5. Session states.** `idle`, `busy`, `suspect`, `recovering`, `quarantined`, each transition a ledger event. `quarantined` is now reachable from start-up as well as from a failed recovery, and it is only left by restarting the agent process.

**6. Recovery procedure.** From `suspect`: confirm the job empty and the child dead, spawn a fresh contained child, re-read the desktop, compare it to the pre-action screenshot, and resolve through the existing `RecoveryService`. If the comparison does not resolve the outcome, the operation stays `uncertain` and the task stays failed until the owner resolves it. From `quarantined`: restart the agent; the ledger records which operation was in flight and why the session was quarantined.

**7. Desktop lease.** A `desktop_lease` row with a single holder, acquired only in `idle`, released on completion, on task failure, and by recovery for an orphaned holder. Actions and launches require it; reads do not.

**8. The availability grant.** Unchanged: an owner-only writer, a TTL, expiry evaluated at every dispatch, durable revocation (D6, I10 to I13).

**9. The activity guard (D8, D9).** `host/activity.py` defines the `ActivitySource` seam and composes four signals: a session probe (lock and disconnect through `OpenInputDesktop` and `win32ts`), a presence adapter (`host/presence.py`) over the vendored observer, a foreground probe, and the post-grant grace window. Each signal calls `revoke(reason)` and refuses the request; nothing can grant, extend or resume. A 2-second watcher runs while a grant is live.

**The presence adapter's contract, which is D9's condition:**

```python
@dataclass(frozen=True)
class PresenceEvent:
    at: float      # monotonic timestamp
    kind: str      # "key" | "mouse" | "wheel" - an event class, never an identity
```

No key text, no key code, no scan code, no typed command, no password, no mouse coordinate beyond a motion threshold, no window title or content. Nothing is logged, persisted, placed in a ledger event or written to an artifact. If the vendored subset cannot be cut to that shape, `ST_HOST_PRESENCE_SOURCE=handwritten` and the Revision 5 detector is written instead; the adaptation is withdrawn and recorded.

**10. Vendored code, attributed.** `LICENSE` carries the full MIT text; `NOTICE.md` names the upstream, the file, the commit (`93b49f3`), what was removed and what was changed. `host/presence.py` is the only importer, and an AST test enforces it.

**Tests.** Revision 5's T5 tests stand. The table below is the **canonical inventory for containment and termination**: these names, spelled exactly like this, are the only names any document in the set may use for these behaviours. The invariant rows, the acceptance criteria, the correction report and the final review all use this list verbatim.

| # | Test | What it asserts | Evidence |
|---|---|---|---|
| 1 | `test_worker_spawned_suspended_and_assigned_before_first_instruction` | The child is created with `CREATE_SUSPENDED`, assigned to the job, and confirmed before it executes one instruction | E1, E2 |
| 2 | `test_assignment_verified_by_is_process_in_job` | Assignment is confirmed by `IsProcessInJob`, not inferred from a pid list | E1 |
| 3 | `test_breakaway_flags_are_not_set` | `LimitFlags` carries `KILL_ON_JOB_CLOSE` only: no `BREAKAWAY_OK`, no `SILENT_BREAKAWAY_OK` | E1 |
| 4 | `test_job_handle_is_not_inherited` | The job handle is non-inheritable, so a child cannot keep the job alive and defeat `KILL_ON_JOB_CLOSE` | E1 |
| 5 | `test_job_creation_failure_quarantines_without_dispatch` | With job creation forced to fail, zero requests are written and the session is quarantined | E1 |
| 6 | `test_job_assignment_failure_quarantines` | A forced assignment failure kills the still-suspended child, records the step and the error, and quarantines the session | E1 |
| 7 | `test_no_dispatch_while_containment_unverified` | A session whose containment cannot be confirmed refuses every desktop action | E1 |
| 8 | `test_worker_spawns_child_and_hangs_then_job_is_terminated` | A worker that starts a child and then blocks is terminated as a tree, child included | E2, E3 |
| 9 | `test_terminate_job_removes_worker_and_descendant` | `TerminateJobObject` runs, `ActiveProcesses` reaches 0, and both the worker and the child pid are gone | E1, E2 |
| 10 | `test_child_that_ignores_terminate_is_killed` | A worker that does not respond to a graceful stop is still terminated, because the job kill does not depend on the child cooperating | E1 |
| 11 | `test_job_object_kills_the_process_tree` | At the procedure level, against the fake controller, a job kill leaves no live descendant | E1 |
| 12 | `test_exit_code_259_is_not_treated_as_alive` | Liveness comes from `WaitForSingleObject(hProcess, 0)`, not from the exit code | E1 |
| 13 | `test_timeout_always_ends_dead_or_quarantined` | Every deadline ends in a verified-empty job with the worker dead, or in quarantine; never a third outcome | E1 |
| 14 | `test_failed_termination_leaves_session_quarantined` | A forced `TerminateJobObject` failure, or a verification that never converges inside the window, quarantines the session | E1 |
| 15 | `test_no_dispatch_while_termination_unverified` | Zero requests are written while the state is `suspect` or `quarantined` | E1 |
| 16 | `test_quarantine_survives_restart_until_recovery` | A restart does not clear a quarantine by itself | E1 |
| 17 | `test_killed_action_leaves_recovery_record` | A killed action leaves an `effect_unknown` record that recovery must resolve with evidence | E1 |
| 18 | `test_unknown_effect_is_not_retried` | An uncertain side effect is never re-executed | E1 |

**Coverage of the required areas.** Each required behaviour is owned by a named test, and no area is left to prose:

| Required area | Test |
|---|---|
| Suspended worker creation | 1 |
| Job assignment before the worker executes | 1, 2 |
| Breakaway flags not enabled | 3 |
| `IsProcessInJob` verification | 2 |
| Worker spawning a child process | 8, 11 |
| Whole-job termination with `TerminateJobObject` | 9, 11 |
| `ActiveProcesses` convergence | 9 |
| Process wait-handle verification | 12 |
| Timeout behaviour | 13 |
| Fail-closed when containment or termination cannot be verified | 5, 6, 14 |
| Quarantine, and `effect_unknown` handling | 16, 17, 18 |

**Privacy, boundary and withdrawal tests.** These are separate from the inventory above and are not part of the containment set:

| Test | What it proves |
|---|---|
| `test_presence_adapter_carries_no_key_identity` | The public event type cannot hold a key code, a scan code or text |
| `test_no_key_identity_in_ledger_logs_or_artifacts` | D9's tests 2, 3 and 4, asserted at the boundary |
| `test_injected_input_is_not_owner_activity` | D9's test 5 |
| `test_owner_activity_revokes_the_grant` | D9's test 6 |
| `test_presence_source_can_be_withdrawn` | `ST_HOST_PRESENCE_SOURCE=handwritten` passes every invariant test |
| `test_vendored_import_boundary` | The AST walk: `_vendor/**` is imported only by `presence.py` |
| `test_no_dispatch_in_unsafe_states` | The general state gate, of which test 7 and test 15 are the containment and termination instances |

**Two acceptance gates, unchanged in meaning.**

- **T5-I - implementation gate** (unblocks T6, T7, T8): the code exists; all thirteen invariants have a test that passes at E1; I1, I2, I8 and I9 also pass at E2.
- **T5-A - final acceptance gate** (closes after T9): all thirteen invariants pass at E1 **and** N1 to N5 are recorded at E3, with N4 permitted to be `NOT REPRODUCIBLE` (D7) and the other four required to be `PASS`.

Neither gate is optional, and T5-A cannot be satisfied by T5-I's evidence. Complexity: L. Depends on: T3.

### T6 - The five tools and the separate entry path (medium)

**Work:** the five `ToolSpec`s with the schemas in the integration architecture section 5.1, handlers that translate arguments into backend calls and results into dicts, the guard enforcing state, containment, lease and the availability grant; `register_windows_tools(registry, host_settings, artifacts)`; and `host/cli.py`, the separate entry point with `run`, `resume`, `tools` and `status`, which calls the unchanged `build_runtime` and registers afterwards. `app.py` and `cli.py` are not touched. No MCP surface is added. **Superseded 1 January 2027:** `app.py` and `host/cli.py` were changed at `1c84bf5` to register the host tools from the runtime.

**Tests:** every tool registers with a valid Draft 2020-12 schema; each is refused when unregistered; `host.windows_act` rejects a batch of nine steps, an unknown action and a malformed ref at the schema boundary; `host.windows_launch` refuses an executable outside the allowlist with `PolicyDenied`; with `ST_HOST_ENABLED` unset, `register_windows_tools` returns before touching the registry; the stock registry is unchanged; the host entry registry equals it plus exactly the five host names; a task created through either entry point is visible to the other's `status`.

**Acceptance:** `python -m sovereign_twin.host tools` lists the five tools with risk classes on Windows; `python -m sovereign_twin tools` still lists exactly the Phase 0 tools; a dry-run policy evaluation returns the expected decision for each host tool; on Linux with the flag off, the host entry registers nothing and starts no process. **Superseded 1 January 2027:** the host tools are registered by `build_runtime` at `1c84bf5`, so `python -m sovereign_twin tools` lists them too on Windows when the host is enabled, and there are six of them (`host.windows_process` was added later). Complexity: M. Depends on: T3, T4, T5-I.

### T7 - Verifiers and the effect-unknown path (medium)

**Work:** the five verifiers from the integration architecture section 9; `expect` post-conditions evaluated against a fresh read; screenshots stored as artifacts and re-hashed; the `effect: "unknown"` result shape; the pre-action screenshot recorded with every action so an interrupted or killed action is resolvable.

**Tests:** an action that emits input but leaves the desktop unchanged produces `effect_unknown`, a failed verification, a `verification_failed` step and a failed task, and no second attempt; a killed action leaves the operation resolvable from its pre-action screenshot; a screenshot artifact altered on disk fails verification; an `expect` already true before the action is not counted as proof.

**Acceptance:** the workflow's `verify` node records `tool.verifier` in its checks, so the evidence appears in the task report. Complexity: M. Depends on: T6.

### T8 - Risk classes and approvals for sensitive actions (small)

**Work:** the sensitive-action classifier (`close_window` on a document window, `type` into a path or command field, destructive accelerators) sets `requires_approval` for that call; the rules are in the tool description so a planner can avoid them.

**Tests:** a sensitive action returns `requires_approval` and an approval id; the approval is bound to the exact steps; changing one character invalidates it; a tainted task escalates a plain click to `high`.

**Acceptance:** the brief's four categories map to observable behaviour: A no approval, B no approval unless tainted, C approval, D refused (launch excepted, which is approved). Complexity: S. Depends on: T6.

### T9 - Native Windows test suite, including N1 to N5 (medium)

**Files:** `tests/test_host_native.py`, marked `@pytest.mark.windows` and `@pytest.mark.integration`.

**Work:** a controlled target application - a small window started by the test itself (`python -m sovereign_twin host-test-app`) with a button, a text field and a dialog - so the tests do not depend on Notepad's layout changing between builds. **The purpose-built application is the only fixture (D10).** No pywinauto sample binary is used.

**The twelve scenarios the brief names, mapped:**

| # | Brief scenario | Test |
|---|---|---|
| 1 | Discover active windows and applications | `test_list_windows_finds_the_test_app` |
| 2 | Read accessible UI elements | `test_read_tree_returns_the_button_and_field` |
| 3 | Identify and interact with a standard dialog | `test_act_opens_and_confirms_the_dialog` |
| 4 | Controlled keyboard interaction | `test_act_types_into_the_field` |
| 5 | Controlled mouse interaction | `test_act_clicks_the_button_physically` |
| 6 | Screenshot tied to an execution record | `test_screenshot_is_an_artifact_and_verifies` |
| 7 | Missing or inaccessible control | `test_act_on_absent_element_raises_stale_ref` |
| 8 | Application becomes unresponsive | `test_unresponsive_app_is_reported_not_retried` |
| 9 | Unregistered operation refused | `test_unregistered_tool_is_denied` (unit) |
| 10 | Approval required for a sensitive operation | `test_close_window_with_unsaved_state_needs_approval` |
| 11 | Action Receipt for a completed operation | `test_receipt_verifies_after_an_action` |
| 12 | Verify actual application state after execution | `test_post_condition_reads_the_real_state` |

Plus two session-safety tests, which are the end-to-end instances of the T5 inventory: `test_killed_action_quarantines_the_session` (inventory test 14) and `test_no_second_action_while_suspect` (inventory test 15).

Plus the five native activity tests, E3 only:

| # | Test | What must be observed |
|---|---|---|
| N1 | `test_win32_detects_injected_input` | A separate harness process injects a keystroke and a mouse move; the source reports input within 1 s. A second pass has the owner press a key by hand |
| N2 | `test_win32_detects_foreground_change` | Focusing another window is reported as a foreign foreground change and revokes a live grant |
| N3 | `test_win32_detects_lock_and_unlock` | A scripted manual step: the owner locks with Win+L; detection is recorded; the unlock is recorded |
| N4 | `test_win32_detects_disconnected_session` | `OpenInputDesktop` fails in a disconnected or non-interactive session, or the check is recorded as NOT REPRODUCIBLE (D7) |
| N5 | `test_win32_does_not_treat_video_or_reading_as_input` | With a video playing and no input for 120 s, the source reports no input |

Plus D9's privacy tests (T5's list) re-run at the native layer where they can be: injected input is not owner activity, and owner activity revokes the grant.

**Acceptance:** all fourteen functional tests pass on Windows Server 2022 and, in a recorded run, on Windows 10 Pro 22H2. N1 to N5 are E3 only and are what closes T5-A. No CI result is ever reported as evidence for them. Complexity: M. Depends on: T6, T7.

### T5-A - Final acceptance (closure gate, no code)

The record contains: the thirteen invariants at E1 (with I1, I2, I8, I9 also at E2), and N1 to N5 at E3. N4 may be `NOT REPRODUCIBLE` with its reason and environment (D7); N1, N2, N3 and N5 must be `PASS`. The summary must say which is which - "N1, N2, N3, N5 PASS at E3; N4 NOT REPRODUCIBLE (reason, environment)" - and may never say "N1 to N5 passed" when N4 was not reproduced. Depends on: T5, T9.

### T10 - CI and acceptance wiring (small)

**Work:** run `pytest -m windows` on the existing `windows-2022` job (`.github/workflows/windows.yml` already runs Python 3.12 there); add a `windows_host_agent` capability to the gate, required only once the native tests are stable; extend the acceptance scenario with one read and one act against the controlled test app; add `docs/phase1-windows-host.md` to the documentation table; record the dependencies in `docs/integration-register.md`.

**Acceptance:** the gate refuses a run where the native tests did not execute; the acceptance report names the capability with the commit it ran on. Complexity: S. Depends on: T9, T5-A.

---

## 3. Test strategy

| Layer | Where it runs | What it proves | Not allowed |
|---|---|---|---|
| Unit | Linux CI and Windows | Schemas, refs, policy decisions, error mapping, verifier logic, session state machine, containment state, presence-adapter shape | Mocks of pywinauto itself; the seam is `FakeBackend`, which returns real objects |
| Adapter integration | Linux CI and Windows | Tool -> guard -> backend -> result -> verifier, with `FakeBackend` | Claiming any Windows capability from this layer |
| Native | Windows only, `@pytest.mark.windows` | Real UIA reads, real input, real screenshots, real dialogs, real hangs, real kills, real job-object death | Skipping silently: a missing interactive desktop fails the job |
| End-to-end acceptance | `windows-2022`, then his machine | Task -> plan -> policy -> approval -> action -> verification -> receipt | Calling a scripted plan an end-to-end proof without saying the plan was provided |

**One rule added in Revision 6 and kept:** the vendored module is tested through our adapter, never on its own terms.

---

## 4. Evidence classes and acceptance gates

| Class | What it is | What it can prove | What it cannot prove |
|---|---|---|---|
| **E1 - Linux CI** | Ubuntu runner, Python 3.12, no Windows APIs | Schemas, policy, refs, state machine, containment state machine, adapter logic against `FakeBackend` and `FakeActivitySource` | Anything about Windows, UIA or real input |
| **E2 - Windows Server CI** | `windows-2022` runner, interactive desktop | That the code paths run on a supported Windows with a real desktop: UIA reads, input, screenshots, kills, job objects | Windows 10 behaviour, his DPI scaling, his applications |
| **E3 - Owner's native Windows 10** | Windows 10 Pro 22H2, Python 3.12.x, his session | The only evidence that counts for "works on his machine", including N1 to N5 | Nothing beyond his machine |

Gate rules:

1. **T2** requires E3, with five `PASS` results (D11). E2 cannot substitute.
2. **T9** requires E2 for the CI gate and E3 before Phase 1 is called accepted.
3. **T0** requires E3 only.
4. Phase 1 is not accepted while any required native check has E2 evidence only. The report must name, per check, which class produced it.
5. No document may claim Windows 10 compatibility on E1 or E2 evidence.

---

## 5. Invariant coverage

| Invariant | Statement (short) | Test | Evidence class required |
|---|---|---|---|
| **I1** | One request in flight | `test_no_second_action_while_busy` | E1 and E2 |
| **I2** | No dispatch until the previous worker **and every process assigned to its job** are confirmed dead: `TerminateJobObject` issued, `ActiveProcesses` is 0, and the worker's wait handle is signalled. If containment was never established or termination never verified, the session is quarantined and nothing is dispatched | `test_worker_spawned_suspended_and_assigned_before_first_instruction`, `test_terminate_job_removes_worker_and_descendant`, `test_job_assignment_failure_quarantines`, `test_job_creation_failure_quarantines_without_dispatch`, `test_failed_termination_leaves_session_quarantined` | E1 and E2 |
| **I3** | Unknown outcome never re-executed | `test_unknown_effect_is_not_retried` | E1 |
| **I4** | Every abandonment recorded | `test_killed_action_leaves_recovery_record` | E1 |
| **I5** | Recovery needs evidence | `test_session_requires_resolution_before_idle` | E1 |
| **I6** | One lease holder | `test_two_tasks_cannot_hold_lease`, `test_orphaned_lease_released` | E1 |
| **I7** | No dispatch in unsafe states | `test_no_dispatch_in_unsafe_states`, `test_no_dispatch_while_containment_unverified` | E1 |
| **I8** | Every deadline ends in a verified-empty job with the worker confirmed dead **or** in quarantine - never a live child with a free session, and never a weaker containment mode | `test_timeout_always_ends_dead_or_quarantined`, `test_terminate_job_removes_worker_and_descendant` | E1 and E2 |
| **I9** | Batch stops before its next input when the foreground window changes | `test_batch_stops_on_desktop_change` | E1 and E2 |
| **I10** | No physical desktop action without a live owner grant; unavailability is the default and no code path can infer it | `test_no_action_without_grant`, `test_inactivity_never_creates_a_grant`, `test_only_the_owner_command_writes_availability` | E1 |
| **I11** | Activity detection is subtractive only | `test_each_signal_revokes`, `test_activity_never_grants`, `test_presence_adapter_carries_no_key_identity`, `test_injected_input_is_not_owner_activity` | E1 policy; E3 for the detector (N1 to N5) |
| **I12** | A grant expires on its own, and revocation is durable across a restart | `test_grant_expires`, `test_revocation_survives_restart` | E1 |
| **I13** | The background exemption is closed: exactly two read tools | `test_exempt_set_is_exactly_the_two_read_tools`, `test_every_host_tool_is_classified` | E1 |

**I2 and I8 were restated in Revision 7 (A14).** The restatement is stricter than Revision 6 and stricter than Revision 5: containment failure is now a quarantine, not a degraded kill, and the confirmation is the job's pid list being empty rather than only `poll()` on the direct child.

---

## 6. The three-valued result vocabulary (D7), applied everywhere

| Result | Meaning | May it close a gate? |
|---|---|---|
| **PASS** | The condition was reproduced and the test passed | Yes |
| **NOT REPRODUCIBLE** | The condition could not be reproduced on the available machine; the reason and the environment are recorded | Only N4 (D7) |
| **NOT RUN** | The test was not attempted | No |

1. `NOT REPRODUCIBLE` is never equivalent to `PASS`, never labelled a pass, never counted in a pass total, never summarised as "passed".
2. A summary names each check: "N1, N2, N3, N5 PASS at E3; N4 NOT REPRODUCIBLE (no disconnected session; recorded on his desktop session, build recorded)".
3. **N4 only** may be `NOT REPRODUCIBLE` (D7). It does not make N4 a pass.
4. **N1, N2, N3, N5** must be `PASS` at E3.
5. **T0 and T2** use the same vocabulary; T2 requires five `PASS` (D11).
6. **T9:** a native test that cannot run is `NOT REPRODUCIBLE` or `NOT RUN`, never skipped silently and never reported as passing.

---

## 7. Acceptance criteria for Phase 1

1. `python -m sovereign_twin tools` lists the five Windows tools with risk classes, on Windows only.
2. T2's five smoke checks are `PASS` on the owner's machine, with the four resolved dependency versions recorded, including check 5's bounded probe.
3. All sixteen native tests of T5's suite pass on `windows-2022`, and the Windows 10 run is recorded with its OS build, DPI factor and session type. Fourteen were Revision 5's; the two added are the tree-termination case (test 8) and the descendant-removal case (test 9) in T5's canonical inventory, both of which need a real Windows kernel to mean anything. T9's fourteen functional tests are a different suite and are covered by criterion 8.
4. A task that reads the desktop and then tries to click without approval is refused, and the refusal is in the ledger.
5. A task that acts on a stale ref is refused before any input is sent.
6. An action whose effect cannot be verified ends the task as `verification_failed`, and no second attempt is made - proven by an effects log with one line.
7. A killed action leaves the session in `suspect`, no further action is dispatched, and recovery produces a ledger record and a resolution with evidence.
8. T5-I and T5-A are both closed: thirteen invariants at E1, I1/I2/I8/I9 also at E2, and N1 to N5 at E3 with N4 allowed to be `NOT REPRODUCIBLE` and the other four required to be `PASS`.
9. Every action produces `operation.planned`, `operation.attempted`, `tool.called`, `operation.committed`, `tool.verified` and a verifying receipt.
10. With `ST_HOST_ENABLED` unset, the runtime is Phase 0 behaviour: the existing Phase 0 suite passes unchanged, no host tool is registered, no migration runs, no host process starts.
11. **The Phase 0 boundary (A17) holds, proven by three tests:** `test_phase0_boundary_diff` (the set of modified paths equals exactly `pyproject.toml`, `requirements.txt`, `docs/dependency-license-register.md` and `docs/integration-register.md`; every other changed path is new), `test_manifest_changes_are_additive` (both manifests' diffs contain only added lines), and `test_phase0_sources_are_byte_identical` (a SHA-256 comparison of every pre-existing file under `src/` and `tests/` against the Phase 0 tree).
12. No code path requests elevation, writes to the registry, installs a service or schedules a task.
13. T0 has been run before T1, and its result is recorded with its artifact as one of three capability states: `operational`, `limited` or `unavailable`. A `limited` or `unavailable` result is recorded as a browser-provider limitation, with the failing steps and their errors, and blocks no host task: T1, T2 and every later task proceed regardless.
14. **Containment and whole-job termination:** a timed-out worker is terminated with `TerminateJobObject`, `ActiveProcesses` reads 0, the worker's wait handle is signalled, and the child it spawned is gone - proven at E1 against the fake controller and at E2 and E3 on a real machine; and a containment or termination failure (job creation, limit setting, assignment, `IsProcessInJob`, or a verification that never converges) quarantines the session with **zero** desktop dispatches, recorded with the failing step and the error.
15. **Privacy:** the presence adapter cannot carry key content - asserted on the public event type - and no ledger event, log line or artifact contains a keystroke, a key code or a scan code.
16. **No second provider:** `uiautomation` is absent from the dependency set and from the code (D12).
17. **Job flags:** the job is created with `KILL_ON_JOB_CLOSE` only - no `BREAKAWAY_OK`, no `SILENT_BREAKAWAY_OK` - and its handle is non-inheritable; both asserted by tests.

---

## 8. Complexity estimate (estimate, not measurement)

| Area | Effort | Own lines (estimate) | Risk |
|---|---|---|---|
| Configuration, pins, licence rows (T1) | Small | ≈45 | Low |
| Native smoke test (T2) | Small | ≈150 to 200 | Medium - the first thing that runs on his machine |
| Backend and refs (T3, T4) | Medium | ≈340 to 390 | Low |
| Worker, containment, lease, grant, activity, presence (T5) | Large | ≈370 to 470, plus ≈350 to 450 vendored (the process wrapper for `CreateProcess`, pipes and the termination loop adds ≈40 to 60) | Medium to high - process lifecycle, containment, orphan recovery, and a detector only his machine can establish |
| Tools, verifiers, classifier (T6, T7, T8) | Medium | ≈610 to 690 | Medium |
| Native tests (T9) | Medium to large | ≈320 to 470 | High - real applications, real timing, real DPI |
| CI wiring (T10) | Small | ≈50 to 70 | Low |

**Total own code: ≈1,890 to 2,335 lines (estimate).** The containment precondition adds roughly 30 to 50 lines over Revision 6 (the suspended spawn, the assignment verification and the quarantine path) and removes the fallback; whole-job termination with its verification loop adds a further 40 to 60.

---

## 9. What would make this plan wrong

- **T2 failing on his machine:** the provider decision returns to review with evidence; nothing after T2 starts.
- **Containment unavailable on his session** (for example, the process is already in a job that forbids nesting, or job creation is denied by policy): the session quarantines at start-up and Phase 1 cannot run on that machine. That is the correct outcome, and it would return to the owner as a blocker rather than being worked around.
- **The vendored observer failing N1 or N5:** `ST_HOST_PRESENCE_SOURCE=handwritten`, the adaptation is withdrawn, and T5 grows by roughly 250 to 300 lines.
- **The presence adapter unable to drop key identity:** the adaptation is withdrawn for the privacy reason (D9), not the functional one.
- **The controlled test application behaving differently on Windows 10 and Windows Server 2022:** T9 needs two target applications, or the tests move to his machine only.
- **An application he needs exposing no usable tree:** that reopens the deferred visual provider, not this plan.
- **A 3.12 defect in pywinauto 0.6.9 forcing `1.0.0b1`:** the beta restructured the package layout (HEAD has no `desktop.py` and no `uia_element_info.py`), so it is a port, not a bump, and it returns to the owner with the diff and the tests.
- **The owner reopening O4 and choosing Python 3.14:** the appendix in section 11 applies and every task boundary stays the same.

---

## 10. Open questions for the owner

**None are open for Phase 1.** The six audit questions (Q-R1 to Q-R6) are answered as D7 to D12, and the two direction questions are answered as D13 (Architecture A) and D14 (Python 3.12), both on 26 December 2026. Two owner questions remain open in the decisions register and neither touches Phase 1: the vault key location (O1) and the default model (O2). The only thing between this plan and implementation is the owner's authorization, which he has explicitly withheld.

---

## 11. Appendix - the Python 3.14 migration design, retained for the record

**Not adopted.** The owner retained Python 3.12 on 26 December 2026 (D14). This appendix is kept so the decision stays reviewable and so a future reopening starts from a concrete plan rather than a promise. Nothing in it is scheduled, and no task depends on it.

### 11.1 What the evidence says

| Question | Answer | Source |
|---|---|---|
| Does the project's dependency set install on 3.14? | Yes. Every pure-Python pin is `py3-none-any`; the four binary dependencies (pydantic-core, greenlet, psutil, pywin32) and Pillow publish `cp314` `win_amd64` wheels | PyPI release file lists, read 2026-12-26 |
| Does every dependency *declare* 3.14 support? | **No.** LangGraph 1.2.25 and 1.3.6 declare 3.10-3.13 only, and `langgraph-checkpoint-sqlite` declares no version classifiers at all | PyPI classifiers |
| Does CPython 3.14 support Windows 10? | Yes - PEP 11 keeps Windows 10 and later on Microsoft's Modern Lifecycle Policy | `peps.python.org/pep-0011` |
| Does Windows-MCP install on 3.14? | Yes: `dxcam`, `caio` and `rapidfuzz` publish cp314 wheels; the rest is pure Python | PyPI release file lists |
| Does Windows-MCP's source use 3.14-only syntax or APIs? | No. A grep for `annotationlib`, `compression.zstd` and template strings finds nothing; the newest syntax used is `match` (3.10) | `wmcp-test` checkout |
| What does 3.14 buy Phase 1? | The Windows-MCP components that require it are its ownership/consent subsystem (rejected by D6 and D4) and its `uia`/`tree` layer (a second UIA client, D12, replacing the approved provider, D1) | Audit Part II |

**Recommendation (A15): retain Python 3.12 for Phase 1.** The upgrade's only Phase 1-relevant prize requires reopening D1 and D12, and the orchestration layer does not declare 3.14 support at any released version.

### 11.2 The migration design, if he decides otherwise

1. **Separate environment, never the system interpreter.** `py -3.14 -m venv .venv314` beside the existing `.venv`. Python 3.12 and `.venv` stay installed and untouched; rollback is deleting the directory and re-pointing the shell.
2. **Pinned set, recorded before install.** A `requirements-py314.txt` generated from the same pins plus any pin that must move for 3.14 (LangGraph is the expected one), with the reason for each move written beside it.
3. **Install proof.** `pip install --only-binary=:all:` to prove every dependency has a wheel; a failure here is a stop, not a build.
4. **Regression before features.** The full Phase 0 suite (`pytest tests -q`), the acceptance scenario, the release gate, and the Windows workflow on the new interpreter, all green, before anything Phase 1 is attempted.
5. **Compatibility measurements.** Playwright's seven checks (T0) on 3.14; LangGraph and the MCP gateway's contract tests; the OpenHands direct-mode tests; SQLite checkpoint recovery; pywinauto and COM import plus the T2 five checks; the import-boundary tests.
6. **Rollback criteria, written down first.** Any Phase 0 test that cannot pass on 3.14, any dependency without a wheel, or a Playwright regression ends the migration and returns to 3.12.
7. **Register updates.** Every moved pin recorded in the licence register with its licence and the reason for the move.
8. **No global change.** No PATH edit, no system-wide install, no change to how the machine boots or which interpreter is default.

### 11.3 What does not change

The thirteen invariants, the gates, the evidence classes, the task graph, the five tools, the architecture, and every native evidence requirement. An interpreter change is an environment change, not an architecture change - unless it is taken as the occasion to replace the provider, which is a separate owner decision.
