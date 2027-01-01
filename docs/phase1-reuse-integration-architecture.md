# Phase 1 - reuse integration architecture

**Project:** Sovereign Twin 2.0
**Phase:** Phase 1 - Windows Host Agent
**Baseline:** `main` at `816f1f95e19303bbeb96d8f61e2d89b0275ecb3c`; Stage 0 Revision 5
**Revision:** 9 - replaces the direct-child kill on the timeout path with whole-job termination verified through `ActiveProcesses` and the process wait handle (section 4), and states the spawn through `win32process.CreateProcess` because `subprocess.Popen` cannot resume a suspended child (A18). Revision 8 recorded D13 and D14 and stated the Phase 0 boundary (section 11); Revision 7 made containment a precondition rather than a best effort (sections 4, 7 and 9).
**Date:** 26 December 2026
**Status:** design only. No implementation, no dependency added, no Phase 0 file changed. **Implementation is unauthorized.**

This document describes where the reused components sit inside the architecture that Revision 5 already defines. It does not replace `phase1-integration-architecture.md`; it amends three of its internal parts and leaves the rest alone.

---

## 1. The rule the integration obeys

**Reused code is a leaf, never a dispatcher.**

A library that we adopt or adapt may be called by our code. It may not decide what happens next, may not hold policy, may not approve anything, and may not be reachable by the model. Every reused component sits below `ToolExecutor` and inside the host worker or the guard, exactly where pywinauto already sits.

Two corollaries, both testable:

1. **One authority per decision.** `PolicyEngine` decides permission, `ApprovalService` decides approval, `OperationService` decides at-most-once, `RecoveryService` decides resolution, `EventLedger` records. No reused component is allowed to have an opinion about any of those, and none of the candidates we adapt does.
2. **Replacement is a one-file change.** Each adapted component sits behind a seam with a hand-written fallback, so withdrawing the reuse is a configuration change, not a refactor. If the OpenAdapt observer turns out to be wrong for this machine, `ST_HOST_PRESENCE_SOURCE=handwritten` restores the Revision 5 design with no change to the guard, the tools or the tests.

---

## 1.1 The three architectures, compared

The owner has selected **Architecture A** and **Python 3.12** (D13 and D14, 26 December 2026). The three options are still compared below, because the comparison is the evidence for that decision and because a future reopening should start from it rather than from memory. Read the table as the record of a decision, not as an open question.

- **Architecture A - Python 3.12 + bounded reuse.** Revision 6's recommendation: pywinauto as the provider, five pins, the OpenAdapt presence observer, pywin32 job objects, psutil supervision, everything else custom.
- **Architecture B - Python 3.14 + selective Windows-MCP reuse.** Migrate the interpreter, and adopt selected Windows-MCP modules where they are better than what we have, without adopting its server, its policy or its consent surface.
- **Architecture C - Python 3.14 + full Windows-MCP integration.** Windows-MCP becomes the Windows automation layer: its `uia` client, its `tree` service, its `desktop` action layer, its ownership coordinator and its consent dialog, under the Sovereign Twin runtime.

All figures below are **estimates** except where a source or a metadata value is cited.

| Dimension | A - 3.12 + bounded reuse | B - 3.14 + selective Windows-MCP | C - 3.14 + full Windows-MCP |
|---|---|---|---|
| **Functional capability** | Five tools, one lease, one owner grant, verifiers, receipts. Everything Phase 1 specifies | Same, plus (potentially) an IA2 read path for Chromium/Electron apps | Same, plus a richer tree, overlays, a consent UI and a takeover detector - most of which Phase 1 does not specify |
| **Reusable upstream code** | pywinauto, pywin32, psutil, ~400 lines of OpenAdapt observer | The above plus selected Windows-MCP modules (~545 lines of stdlib-only hook code, or the tree layer) | ~8,300 lines of `desktop/`, ~2,900 of `tree/`, ~14,300 of `uia/`, 15 tool modules |
| **Remaining custom code** (estimate) | ≈1,890 to 2,335 own lines + ≈400 vendored | ≈1,700 to 2,150, depending on what is vendored | ≈900 to 1,400, plus a large integration surface and an adapter to our policy, ledger and receipts |
| **Dependency count** | 5 additions (pywinauto, Pillow, pywin32, comtypes, psutil) | 5 plus whatever Windows-MCP modules drag in (its `uia` needs `comtypes`; its tree needs `Pillow`; telemetry needs `posthog` if the module imports it) | +17 Windows-MCP dependencies, including `posthog`, `dxcam`, `aiofile` |
| **Python compatibility** | 3.12: every dependency declares or clearly supports it; LangGraph declares 3.10-3.13 | 3.14: every pin installs, but **LangGraph declares no 3.14 support at any released version** | Same as B, with the same LangGraph gap |
| **Windows 10 compatibility** | Unproven, one provider to prove (T2) | Unproven, and Windows-MCP's own Windows claims are unproven on 22H2 too | Unproven for two stacks at once |
| **Runtime architecture** | Kernel + one contained worker | Kernel + one contained worker | Kernel + worker + MCP server + UIA worker thread + overlay surfaces |
| **UIA architecture** | One client: pywinauto's `uia` backend over comtypes | Two clients if the tree layer is adopted: pywinauto's and Windows-MCP's vendored `uia` | One client, Windows-MCP's - which replaces the approved provider (D1) |
| **Security and privacy** | One authority; one new exposure (a hook) restricted to presence by type | Same, plus a second UIA client whose hooks and consent code would also be in the process | Three additional authorities (policy, consent, tool surface), telemetry egress, overlays drawing on the desktop, and two hook systems |
| **Process lifecycle guarantees** | Job object containment, fail-closed (A14) | Same (Windows-MCP has no job objects of its own to borrow) | Same, plus a second lifecycle to supervise |
| **Approval and policy authority** | `PolicyEngine` + `ApprovalService`, unchanged | Same | Competing: Windows-MCP's consent dialog decides whether the AI may control the desktop |
| **Performance / resource footprint** | One worker process, tens of MB (estimate) | Same | +50 to 150 MB resident (estimate), plus overlay rendering on a 15 W laptop |
| **Testing burden** | Our suite; 13 invariants; 16 native tests; N1-N5 | Our suite plus tests for every vendored module | Our suite plus Windows-MCP's behaviour on his machine, plus the seam between two systems |
| **Licensing obligations** | MIT notice for ~400 vendored lines; BSD/PSF/MIT notices for packages | Same, plus MIT (and Apache-2.0 if `uia` is vendored) obligations for each vendored file | MIT for the repository, Apache-2.0 for `uia/` with its NOTICE, and an attribution trail across ~25,000 vendored lines |
| **Maintenance burden** | Ours, plus four stable pins | Ours, plus a fork of selected modules that upstream rewrites frequently (231 commits in `desktop/` alone) | Ours, plus a fork of a fast-moving project we would no longer be able to follow |
| **Implementation complexity** | Medium: one process boundary, one provider | Medium to high: an interpreter migration across the whole project | High: two systems, two lifecycles, two UIA clients, a migration, and a policy reconciliation |
| **Failure recovery** | Session state machine, quarantine, recovery with evidence | Same | Same, but a failure can now be in either system, and the ledger records only ours |
| **Long-term extensibility** | The provider seam allows a later swap without touching tools or tests | The same seam, with more vendored code to keep | Locked into Windows-MCP's model; leaving it later means rewriting the tools |

### Why C is rejected

C is not "more reuse"; it is a different system. It replaces the provider the owner approved (D1), introduces a second UIA client (D12), a second approval surface (D4), and a second lifecycle, and it does all of that to gain capabilities Phase 1 does not require: overlays, a consent dialog, a takeover detector and an IA2 tree. Its lower line count is bought with the property the owner has been most careful about - exactly one path to every side effect.

### Why B is rejected

B is the interesting one, and it fails on a single fact: **the Windows-MCP components that require 3.14 are exactly the ones Phase 1 must not use.** The hook and injected-input code is stdlib-only and vendorable at 3.12; the ownership subsystem is a policy D6 rejects and a consent surface D4 forbids; the `uia`/`tree` layers are a second UIA client replacing an approved provider. So a 3.14 migration buys nothing Phase 1 can use, while costing a whole-project interpreter move onto a framework (LangGraph) that does not declare 3.14 support.

### Why A was selected

A keeps every Revision 5 invariant and gate, takes the two hardest mechanisms from proven upstream code, adds no authority, and stays on an interpreter every dependency declares. It is also reversible: two settings withdraw the vendored adapter and the job object without touching the guard, the tools or the tests.

### What would change the decision

Nothing currently. The owner selected A on 26 December 2026 (D13). The one thing that would reopen it is a decision to make the IA2/Chromium tree path the primary read path. That reopens D1 and D12, and if the owner takes it, Architecture B becomes attractive for the first time - because Windows-MCP's `tree/` and `uia/` are then the best available implementation of the thing he chose, and the migration is justified by a capability rather than by a version number.

---

## 2. Component map, amended

Only the boxes marked **new** or **changed** differ from `phase1-integration-architecture.md` section 2.

```
owner (CLI / app chat / approval surface)
        |
        v
+---------------------------------------------------------------------------+
| Sovereign Twin runtime                              (src/sovereign_twin/) |
|                                                                           |
|  tasks.py  policy/  execution/  ledger.py  artifacts.py  workflow/        |
|                                    |                                      |
|                                    v                                      |
|                          ToolExecutor (unchanged)                         |
|                                    |                                      |
|                     +--------------+--------------+                       |
|                     v                             v                       |
|            native tools (existing)          host/ (new, Phase 1)          |
|                                             windows_tools.py  <-- ToolSpecs
|                                             windows_guard.py  <-- session, lease,
|                                                                   kill, job object   [changed]
|                                             windows_refs.py   <-- element refs
|                                             availability.py   <-- owner grant
|                                             activity.py       <-- ActivitySource seam
|                                             presence.py       <-- presence adapter  [new]
|                                             _vendor/          <-- attributed code   [new]
|                                             windows_backend.py<-- provider seam
|                                                   |                                   |
|                                                   | JSON lines over stdio             |
|                                                   v                                   |
|                                        host worker process (child)                 |
|                                        windows_worker.py + pywinauto                |
|                                                   |                                   |
|                                     win32 backend | uia backend                     |
+---------------------------------------------------------------------------+
                                                    |
                                                    v
                                    Windows applications / operating system
```

Three internal changes, and nothing else:

| # | Change | Where | Why |
|---|---|---|---|
| 1 | The guard holds a **job object** for the worker | `host/windows_guard.py` | A kill that takes the process tree, enforced by the kernel, instead of a `terminate()` that stops at the direct child |
| 2 | `host/activity.py` is composed from a **session probe** and a **presence adapter** | `host/activity.py`, `host/presence.py` | Lock and disconnect come from `win32ts`/`OpenInputDesktop`; physical input comes from an attributed observer that can tell injected input from the owner's |
| 3 | Vendored code lives in one directory with one entry point | `host/_vendor/` | Containment: the vendored module is imported by `presence.py` only, never by the guard, the tools or the kernel |

---

## 3. Module layout and import boundaries

```
src/sovereign_twin/host/
    __init__.py
    cli.py                  # python -m sovereign_twin.host  (unchanged by this audit)
    windows_tools.py        # five ToolSpecs + verifiers + classifier
    windows_guard.py        # session state machine, lease, deadline, job object, whole-job termination
    windows_worker.py       # child process entry point; owns the pywinauto session
    windows_backend.py      # WindowsBackend protocol, PywinautoBackend, NullBackend
    windows_refs.py         # ref hash, re-resolve, per-task namespacing
    availability.py         # the owner grant: grant, revoke, status, expiry
    activity.py             # ActivitySource protocol + Win32ActivitySource + fakes
    presence.py             # PresenceAdapter: vendored observer -> boolean + timestamp
    config.py               # HostSettings: the ST_HOST_* fields, from_env, redacted()
    errors.py               # HostUnavailable, StaleRef, DesktopSuspect, ...
    _vendor/
        openadapt_input/
            __init__.py     # the only exported name: PresenceObserver
            LICENSE         # MIT, MLDSAI Inc., Richard Abrich and contributors
            NOTICE.md       # origin, commit, what was cut, what was changed
            windows.py      # the adapted subset
```

**Import rules, asserted by a test:**

| Rule | Reason |
|---|---|
| `pywinauto` is imported only inside `host/windows_worker.py` and `host/windows_backend.py`, lazily | The kernel must import on Linux where pywinauto is not installed (T3 acceptance) |
| `pywin32` (`win32job`, `win32process`, `win32event`, `win32ts`, `win32api`, `win32gui`) is imported only inside `host/windows_guard.py`, `host/activity.py` and the worker, lazily | Same reason; the kernel stays importable off Windows |
| `psutil` is imported lazily inside `host/windows_guard.py` | It is a supervision tool, needed only when the guard exists |
| `host/_vendor/**` is imported only by `host/presence.py` | Containment: one door in, one door out |
| Nothing under `host/` imports `workflow/`, `execution/` or `policy/` except to use their public services | No second execution path |

A single test enforces the set: `test_host_import_boundaries` walks the AST of every module under `host/` and asserts that no import of a Windows-only or vendored module appears outside the allowed files. That is the mechanical form of "reuse must not create competing authorities".

### 3.1 The host settings

Every host setting is a `ST_HOST_*` field on the frozen `HostSettings` dataclass in `host/config.py`, with its own `from_env` and `redacted()`. `Settings`, `Settings.from_env` and `Settings.redacted()` are not edited, so Phase 0 configuration behaves exactly as before (A17).

| Variable | Default | What it controls |
|---|---|---|
| `ST_HOST_ENABLED` | off | Registers the five host tools and starts the worker. Unset is Phase 0 behaviour: no tool registered, no process started, no migration run |
| `ST_HOST_PRESENCE_SOURCE` | `observer` | `observer` uses the vendored presence adapter; `handwritten` is D8's withdrawal path and restores the hand-written detector |
| `ST_HOST_JOB_VERIFY_TIMEOUT_S` | 5 | The bounded window after `TerminateJobObject` in which `ActiveProcesses` must reach 0 and the wait handle must be signalled. Past it, the session quarantines |
| `ST_HOST_JOB_VERIFY_POLL_S` | 0.05 | The poll interval inside that window |

The action deadline and the lease and grant TTLs are values specified in T5, not environment settings. The two verification values are settings because a machine slower to reap processes than the default window would otherwise quarantine on every timeout, and the failure would look like a containment bug rather than a tuning problem.

---

---

## 4. The termination path (I2 and I8)

Revision 5's guard sent one request, waited with a deadline, then `terminate()`, `kill()`, `poll()`. That is a direct-child kill. Revision 6 added a job object but allowed a fallback when it could not be created. Revision 7 removed the fallback. **Revision 9 replaces the kill itself: the timeout path now terminates the whole job explicitly and verifies it, because terminating the direct worker does not terminate what the worker started.**

**The spawn sequence, in order, using the pywin32 calls that actually exist:**

```
hJob     = win32job.CreateJobObject(None, None)              # non-inheritable
win32job.SetInformationJobObject(hJob, JobObjectExtendedLimitInformation,
                                 {"LimitFlags": 0x2000})     # KILL_ON_JOB_CLOSE only
(hProcess, hThread, pid, tid) = win32process.CreateProcess(
             ..., creationFlags=win32process.CREATE_SUSPENDED)
win32job.AssignProcessToJobObject(hJob, hProcess)            # takes a process HANDLE
win32job.IsProcessInJob(hProcess, hJob)                      # must be True
win32process.ResumeThread(hThread)                           # only now may it run
```

`subprocess.Popen` is not usable here: it exposes no thread handle, so nothing in that API can resume a suspended child. The guard therefore owns `hJob`, `hProcess`, `hThread` and the pipe handles, and takes liveness from `WaitForSingleObject(hProcess, 0)` rather than `Popen.poll()`.

The guard reaches the job through one seam, `JobController` in `host/windows_worker.py`: `create`, `assign`, `verify_assignment`, `terminate`, `active_count`, `wait_dead`, `close`. E1 substitutes a fake that can return any `ActiveProcesses` series, signal or withhold the wait handle, and raise any `WinError` on any call, which is how the quarantine policy is tested without Windows. E2 and E3 swap in the real implementation.

**The termination sequence, on deadline:**

```
1  ledger: host.session.suspect {operation_id, deadline_ms}
2  win32job.TerminateJobObject(hJob, EXIT_CODE_TIMEOUT)      # every process currently assigned
3  bounded loop until ST_HOST_JOB_VERIFY_TIMEOUT_S (5 s), every ST_HOST_JOB_VERIFY_POLL_S (50 ms):
      active = win32job.QueryInformationJobObject(
                   hJob, win32job.JobObjectBasicAccountingInformation)["ActiveProcesses"]
      dead   = win32event.WaitForSingleObject(hProcess, 0) == win32event.WAIT_OBJECT_0
      if active == 0 and dead: verified
4  verified      -> ledger host.session.terminated {attempts, elapsed_ms, active=0, exit_code}
                    close hProcess, hThread, then hJob; state -> recovering
   not verified  -> ledger host.session.quarantine {attempts, elapsed_ms, last_active,
                    last_dead, winerror}; keep hJob open; state -> quarantined
```

**Why `ActiveProcesses` and not the pid list.** pywin32's `JobObjectBasicProcessIdList` allocates `PyTuple_New(NumberOfAssignedProcesses)` and fills only the first `NumberOfProcessIdsInList` entries, leaving the surplus slots unset. When a process has terminated but has not been reaped the two counts differ, so the tuple's length is not a liveness signal and the tuple must not be iterated. `ActiveProcesses` is a plain integer in a dict and is the safe primitive.

**Why the wait handle and not the exit code.** `GetExitCodeProcess` returns `STILL_ACTIVE` (259) for a running process, and a process that genuinely exited with 259 is indistinguishable from one still running. `WaitForSingleObject(hProcess, 0)` answers the question directly; the exit code is recorded as evidence afterwards, never as the liveness test.

**Handle lifetime, which is where the guarantee is won or lost.**

- The job handle stays open for the worker's whole life: `KILL_ON_JOB_CLOSE` fires on the **last** close, so closing early would terminate the worker and closing late would destroy the evidence.
- It is created **non-inheritable**. A child holding a copy would keep the job alive after the parent closed its own, and the backstop would never fire. Only the pipe handles are inherited.
- It is closed in exactly one place: after the verification record is written, in the verified branch. In the failed branch it is deliberately left open to the process lifetime, which keeps the backstop armed until the agent exits.
- The ledger records observations (counts, timings, exit code, WinError), never the handle. A handle is not durable evidence across a restart.

**What the API does not guarantee, stated rather than assumed.**

- `TerminateJobObject` terminates the processes **currently associated**. That the whole tree is associated comes from two other facts, not from this call: the worker is assigned before it executes one instruction, and `BREAKAWAY_OK` and `SILENT_BREAKAWAY_OK` are never set, so a descendant cannot leave the job and `CREATE_BREAKAWAY_FROM_JOB` fails.
- It does not guarantee the list is empty the moment it returns; entries can persist while the system reaps them. That is why verification is a bounded loop, and why a non-empty result after the window is a quarantine rather than a retry.
- It says nothing about whether the in-flight action took effect. That stays `effect_unknown`, resolved from the pre-action screenshot, and never retried (I3, A5).
- Nested jobs: on Windows 8 and later a process can be in a job and in a nested job, so assignment usually succeeds even under a launcher that already created one. When it does not, the result is a quarantine. E2 exercises this on a runner that may itself use a job.

**Why there is no safe fallback.** Terminating the direct child does not establish that its descendants are dead. Enumerating descendants with `psutil` and killing each is a race: a descendant can spawn between the enumeration and the kill. Neither mechanism proves complete tree termination, so neither may be treated as equivalent. The accepted mechanisms are the ones that make the tree die by construction - a job object, a container, a separate session. If the job object is unavailable, the honest answer is quarantine.

**What a session that starts without containment looks like.** It is `quarantined` from start-up. There is no `idle` state without a verified job, no dispatch of any kind, and the only exit is restarting the agent process. The session status reports `containment: job` or `containment: none`, and `none` is always paired with `quarantined`.

## 5. The activity path (I11, and the second half of I10 to I13)

Revision 5 defines four signals, all subtractive. The reuse changes *how three of them are observed*, not *what they do*.

```
                     +---------------------------+
                     |  ActivitySource (seam)    |
                     |  available() -> Signal    |
                     +------------+--------------+
                                  |
        +-------------------------+-------------------------+
        |                         |                         |
  session probe             presence adapter          foreground probe
  win32ts / OpenInputDesktop  host/_vendor/openadapt     win32gui.GetForegroundWindow
  (lock, disconnect)          (physical input)           (foreign foreground change)
        |                         |                         |
        +-------------------------+-------------------------+
                                  |
                        each signal calls revoke(reason)
                        nothing can grant, extend or resume
```

| Signal | Source | What changed from Revision 5 |
|---|---|---|
| Lock / secure desktop | `OpenInputDesktop` failure (unchanged in principle), session state through `win32ts` | The session facts come from pywin32 rather than hand-written ctypes |
| Disconnect | `WTSQuerySessionInformation` / session enumeration | Same, and it gives N4 a second, independent way to observe the condition |
| Physical input after the grace window | Vendored presence observer, which **discards input Windows marks as injected** (`LLKHF_INJECTED`, `LLMHF_INJECTED`, `LLMHF_LOWER_IL_INJECTED`) | **This is the substantive change.** Revision 5 excluded the agent's own injections with a time-based grace window; the observer excludes them by provenance. The grace window stays, because the grant command's own keystrokes are real physical input and must not revoke the grant they just created |
| Foreign foreground change | Unchanged | Unchanged |

**What the adapter exposes, and what it must never expose:**

```python
# host/presence.py  (illustrative, not implemented)
@dataclass(frozen=True)
class PresenceEvent:
    at: float          # monotonic timestamp
    kind: str          # "key" | "mouse" | "wheel"   -- a class, never an identity

class PresenceAdapter:
    def last_physical_input_at(self) -> float | None: ...
    def since(self) -> list[PresenceEvent]: ...      # drained by the watcher
```

No key code, no scan code, no text, no window title, no mouse coordinates beyond what a motion threshold needs. Nothing is logged, nothing is persisted, nothing reaches a ledger event. The ledger records `host.desktop.revoked` with a reason, never an input record.

**Why this matters more than the code it saves.** A low-level keyboard hook is a keylogger by construction. The only thing that makes it acceptable here is that the adapter's output type cannot carry a keystroke. That is a property of the type, not of the caller's good intentions, which is why the type is part of this design and not an implementation detail.

---

## 6. The owner grant and the lease (I10, I12, I13)

Unchanged. Both are rows in the database, both are read at every dispatch, both are written only by the owner command. Reuse touches neither, and this section exists to say so explicitly: **no reused component may write to `desktop_availability` or `desktop_lease`.** The test that enumerates every writer of the availability table (`test_only_the_owner_command_writes_availability`) now also covers the new modules, because it enumerates writers, not a fixed list.

The exempt set (I13) stays exactly `{host.windows_list_windows, host.windows_read_tree}`. The presence observer does not change it: a background read still takes no input and captures no pixels, and the observer's existence does not make a screenshot a background operation.

---

## 7. Invariant preservation

The thirteen invariants keep their identifiers and their acceptance tests. Revision 9 restates I2 and I8 in terms of the job's accounting count and the process wait handle (A14, A18): containment is a precondition, absence of containment is a quarantine, and a termination that cannot be verified is a quarantine rather than a retry or a weaker kill. What follows is where each is enforced, and what moved.

| Invariant | Enforced where (after reuse) | Changed by this audit? |
|---|---|---|
| I1 - one request in flight | `windows_guard` dispatch gate; no queue | No |
| I2 - confirmed dead before continuing | `TerminateJobObject` was issued, `ActiveProcesses` reads 0, and the worker's wait handle is signalled; containment was established before the worker ran | **Restated and strengthened**: the confirmation is the job accounting count plus the wait handle - not the pid list, not the exit code - and a session without containment never dispatches at all |
| I3 - unknown outcome never re-executed | `OperationService` + idempotency key | No |
| I4 - every abandonment recorded | handler `effect: "unknown"` + ledger + `RecoveryService.scan` | No |
| I5 - recovery needs evidence | `RecoveryService.resolve` rejects empty evidence | No |
| I6 - one lease holder | `desktop_lease` row and its constraint | No |
| I7 - no dispatch in unsafe states | guard state check | No |
| I8 - deadline ends in a verified-empty job or quarantine | guard timeout path, the bounded verification loop, and the quarantine path | **Restated**: there is no third outcome, no weaker containment mode, and no retry after an unverified termination |
| I9 - batch stops on desktop change | handler foreground comparison before each step | No |
| I10 - no physical action without a live grant | `desktop_availability` read at dispatch | No |
| I11 - activity is subtractive only | `ActivitySource` + watcher; observer has no write path | **Same rule, better signal**: provenance instead of a pure time window |
| I12 - grant expires; revocation durable | `expires_at`, `revoked_at`, read at startup | No |
| I13 - closed background exemption | explicit exempt set asserted at import | No |

No invariant is weakened, and the two that are touched are strengthened in a way their existing acceptance tests already measure (`proc.poll() is not None or state == "quarantined"` for I8; `test_each_signal_revokes` for I11).

---

## 8. What is deliberately not integrated

| Candidate | What it would have given us | Why it stays out |
|---|---|---|
| Windows-MCP as a library or server | A UIA layer, an ownership coordinator, an accessibility tree with IA2 | Python 3.14 only; the 3.12 pin predates the ownership subsystem; a server with its own consent prompt and telemetry |
| HCU as a provider or sidecar | A Go `AX`/`GUI` contract, job-object death, `effect_unknown` | No Windows binary published; a second runtime and a second contract; a build toolchain the target machine does not have |
| OpenAdapt's desktop engine | IPC, policy, approval, audit log | A second dispatcher, a second policy authority, a second approval model. D4 forbids all three |
| OpenAdapt's `policy.py` / `approval_mode.py` | A fail-closed policy cache and an approver model | Same, and its policy comes from a cloud endpoint |
| UFO's automator and prompter | Control inspection, annotation, user prompting | Coupled to its agents; its prompter is a second approval surface; it runs two UIA clients at once |
| `uiautomation` as a second UIA client | An independent UIA path | Two UIA clients in one process is a duplication and a COM-lifecycle hazard; D1 chooses one provider. Kept as the named fallback |
| FastMCP / `mcp` as a tool surface | An MCP server for the host tools | The runtime already has a gateway and `mcp==2.3.0`; a second protocol surface is scope, not reuse |

---

## 9. Failure containment

Every reuse point has a defined failure mode and a defined way back.

| If this fails | Detected by | Response |
|---|---|---|
| The vendored observer misreports physical input | N1 and N5 on his machine | `ST_HOST_PRESENCE_SOURCE=handwritten` restores the Revision 5 detector; the ADAPT is withdrawn and recorded |
| The job object cannot be created, or cannot be assigned, or the verification query does not show the worker | Guard start-up | **Fail closed (A14):** kill the still-suspended worker, close the handle, record the failing step and the WinError, quarantine the session, dispatch nothing. The only exit is restarting the agent |
| `TerminateJobObject` fails, or the job does not read empty inside `ST_HOST_JOB_VERIFY_TIMEOUT_S` | Guard timeout path, bounded loop | The session stays `suspect` and then moves to `quarantined`; it never returns to `idle` on an unverified termination, and the job handle stays open so the backstop remains armed |
| The job handle is inherited by the worker, or a breakaway flag is set | Tests on the spawn path | Both are asserted absent; if either were set the containment claim would be false, so the test is a gate, not a check |
| `psutil` disagrees with `poll()` | Guard | `poll()` wins. `psutil` is bookkeeping, never the authority for "dead" |
| `win32ts` cannot answer on his session | Activity source | The signal degrades to the `OpenInputDesktop` check alone; N4 records what was observable. This is exactly the NOT REPRODUCIBLE case, and it is never recorded as a PASS |
| pywinauto's UIA backend breaks on an application | T9 | `StaleRef` or `ApplicationUnresponsive`; the deferred visual provider reopens as its own decision |
| A vendored file is updated upstream | Nobody - there is no automatic update | The NOTICE records the commit; updating is a deliberate act with the diff reviewed |

---

## 10. Attribution

`host/_vendor/openadapt_input/NOTICE.md` must carry:

- the upstream project (`OpenAdaptAI/OpenAdapt`), the file (`packages/capture/openadapt_capture/input_observer/windows.py`), and the commit (`93b49f3759f0c7510e305a4a7b9c3f3f5688df87`);
- the licence (MIT, "Copyright (c) 2023 MLDSAI Inc., Richard Abrich, and contributors"), with the full text in `LICENSE`;
- what was removed (the keyboard translation layer, dead-key handling, text output) and what was changed (the event type reduced to presence);
- the date of the adaptation.

`docs/dependency-license-register.md` gains one row pointing at that directory, because the project's own rule says copied code must be recorded there at the moment it is copied.

---

## 11. What this integration deliberately does not do

- **No second runtime.** One `Runtime`, one composition root, one database.
- **No second policy or approval.** The classifier decides *risk*, never *permission*.
- **No second orchestration.** No planner, agent loop or model call is added, and no candidate's agent is imported.
- **No network at runtime.** Nothing adopted talks to a server. OpenAdapt's policy fetch, Windows-MCP's telemetry and HCU's MCP server are all excluded.
- **No key content, ever.** The presence adapter's type cannot carry one.
- **No change to Phase 0 files, under a precise boundary (A17).** **Superseded 1 January 2027:** `app.py` and `host/cli.py` were changed at `1c84bf5` so that `build_runtime` registers the host tools on Windows; the enumeration was retired on his instruction. The rest of this bullet describes the boundary as it stood when Phase 1 closed. `app.py`, `cli.py`, `config.py`, `policy/`, `execution/`, `workflow/`, `migrations.py` and every other existing file under `src/` are untouched, as is every existing test and the root `.env.example`; the host entry path registers after `build_runtime`. The only modified files are `pyproject.toml` and `requirements.txt` (additive only) plus rows in two documentation registers.
- **No weakening of the native evidence.** Everything above is policy and plumbing; whether it works on Windows 10 Pro 22H2 is decided by T2, T9 and N1 to N5, on his machine.
