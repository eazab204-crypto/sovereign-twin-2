# Phase 1 - Revision 9 final review

**Project:** Sovereign Twin 2.0
**Phase:** Phase 1 - Windows Host Agent
**Baseline:** `main` at `816f1f95e19303bbeb96d8f61e2d89b0275ecb3c`; Stage 0 Revision 5; reuse audit Revision 6; Revision 7 and Revision 8 reviewed, Revision 9 is the consolidation pass
**Target branch named in the brief:** `phase-0-reuse-first`
**Date:** 26 December 2026
**Status:** **design review only. Implementation is NOT authorized. Nothing has been started: T0 has not been run, T1 has not been written, T2 has not been attempted, and no Phase 1 task may start until the owner authorizes implementation in his own words. T0 is a measurement, not one of the gates.**
**Revision 9, with the final targeted consistency correction applied inside the same revision identity:** T0 is a measurement rather than a success gate, and the containment and termination test inventory is unified.
**Revision 9:** the consolidation pass the brief asked for. It replaces the direct-child kill on the timeout path with whole-job termination and states how the result is verified (A14, A18), corrects the Phase 0 wording, and settles the document count. The correction report below is the delta from Revision 8; the rest of the document carries the corrected text.

---

## 0. Revision 9 correction report

### Correction A - whole-job termination on the timeout path (critical)

**What Revision 8 said:** `terminate()` → grace → `kill()` → query the job → close the handle.

**Why it was wrong, twice over.**

1. `terminate()` and `kill()` act on the direct worker process. Killing the worker does not kill what it started, and the query afterwards only *observed* the job; nothing in that sequence was a mechanism for terminating the tree. The procedure was a direct-child kill with an observation attached.
2. The spawn step was also not implementable as written. Revision 8 said "spawn the worker suspended, assign it to the job, resume it", but the design's process handle was a `subprocess.Popen`, and `Popen` exposes no thread handle, so nothing in that API can resume a `CREATE_SUSPENDED` child.

**The pywin32 surface, read from source rather than assumed** (`pywin32` repository, `win32/src/win32job.i` and `win32/src/win32process.i`):

| API | Signature as pywin32 exposes it | What it gives |
|---|---|---|
| `win32job.CreateJobObject(jobAttributes, name)` | returns a job handle | the containment object |
| `win32job.SetInformationJobObject(h, JobObjectExtendedLimitInformation, dict)` | dict carries `LimitFlags` | `LimitFlags = 0x2000` (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) |
| `win32job.AssignProcessToJobObject(hJob, hProcess)` | **takes a process handle**, not a pid | the assignment |
| `win32job.IsProcessInJob(hProcess, hJob)` | returns a bool | assignment **verification** |
| `win32job.TerminateJobObject(hJob, exitCode)` | terminates all processes currently associated | the tree kill |
| `win32job.QueryInformationJobObject(h, JobObjectBasicAccountingInformation)` | returns a dict including **`ActiveProcesses`** | the liveness count |
| `win32job.QueryInformationJobObject(h, JobObjectBasicProcessIdList)` | returns a tuple of pids | **hazardous - see below** |
| `win32process.CreateProcess(..., creationFlags=win32process.CREATE_SUSPENDED)` | returns `(hProcess, hThread, pid, tid)` | a child that has executed nothing |
| `win32process.ResumeThread(hThread)` | resumes the primary thread | the start |
| `win32event.WaitForSingleObject(hProcess, 0)` | `WAIT_OBJECT_0` means signalled | the direct-worker death check |

**The hazard that decided the verification primitive.** pywin32's `JobObjectBasicProcessIdList` builds its result with `PyTuple_New(NumberOfAssignedProcesses)` and fills only the first `NumberOfProcessIdsInList` entries; the surplus slots are never set to `None`. When a process has terminated but not yet been reaped, the two counts differ, so the tuple's length is **not** a liveness signal and the tuple must not be iterated. The safe primitive is the scalar `ActiveProcesses` from `JobObjectBasicAccountingInformation`, which is a plain integer in a dict.

**The procedure, as specified now:**

```
deadline expires
  1  ledger: host.session.suspect {operation_id, deadline_ms}
  2  TerminateJobObject(hJob, EXIT_CODE_TIMEOUT)        # kills every process currently assigned
  3  bounded verification loop, until ST_HOST_JOB_VERIFY_TIMEOUT_S (default 5 s), every
     ST_HOST_JOB_VERIFY_POLL_S (default 50 ms):
        active = QueryInformationJobObject(hJob, JobObjectBasicAccountingInformation)["ActiveProcesses"]
        dead   = WaitForSingleObject(hProcess, 0) == WAIT_OBJECT_0
        if active == 0 and dead: verified
  4  verified:
        exit_code = GetExitCodeProcess(hProcess)
        ledger: host.session.terminated {attempts, elapsed_ms, active=0, exit_code}
        close hProcess and hThread
        close hJob            # nothing left to kill, so KILL_ON_JOB_CLOSE has no work to do
        state -> recovering
     not verified:
        ledger: host.session.quarantine {attempts, elapsed_ms, last_active, last_dead, winerror}
        DO NOT close hJob     # stays armed for the life of the agent process
        state -> quarantined
  5  no dispatch in either branch until the state leaves `suspect` through a recorded transition
```

**Handle lifetime, which is the part that is easy to get wrong.**

- The job handle must stay open for the whole life of the worker, because `KILL_ON_JOB_CLOSE` fires when the **last** handle closes. Closing it early would terminate the worker, and closing it after a failed verification would both destroy the evidence and mix two termination mechanisms.
- The job handle must be created **non-inheritable**. If the child inherited it, the child's copy would keep the job alive after the parent closed its own, and `KILL_ON_JOB_CLOSE` would never fire.
- The handle is closed in exactly one place: after the verification record is written, in the verified branch. In the failed branch it is deliberately leaked to the process lifetime, which is what keeps the backstop armed until the agent exits.
- The ledger record carries **observations** (counts, timings, exit code, WinError), not the handle. A handle is not durable evidence across a restart.

**What the API does not guarantee, stated plainly.**

- `TerminateJobObject` terminates the processes **currently associated** with the job. The guarantee that the whole tree is associated comes from two other facts: the worker is assigned before it executes one instruction, and the job does not set `JOB_OBJECT_LIMIT_BREAKAWAY_OK` or `JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK`, so a descendant cannot leave the job and `CREATE_BREAKAWAY_FROM_JOB` fails.
- It does not guarantee that the process list is empty the instant it returns. Entries can persist briefly while the system reaps them, which is why verification is a bounded loop and why a non-empty result after the window is a quarantine, not a retry.
- It says nothing about whether the action that was in flight took effect. That remains `effect_unknown`, resolved from the pre-action screenshot, and never retried (I3, A5).
- Nested jobs: on Windows 8 and later a process may be in a job and in a nested job, so assignment usually succeeds even under a launcher that already created a job. When it does not, the result is a quarantine. That is exactly what E2 will exercise, because the GitHub `windows-2022` runner may itself run the job in a job.

**Tests.** The brief named four cases; the design needs the rest. The full set is the canonical inventory in plan T5, reproduced here by name and evidence class so this delta is self-contained:

| # | Test | Evidence |
|---|---|---|
| 1 | `test_worker_spawned_suspended_and_assigned_before_first_instruction` | E1, E2 |
| 2 | `test_assignment_verified_by_is_process_in_job` | E1 |
| 3 | `test_breakaway_flags_are_not_set` | E1 |
| 4 | `test_job_handle_is_not_inherited` | E1 |
| 5 | `test_job_creation_failure_quarantines_without_dispatch` | E1 |
| 6 | `test_job_assignment_failure_quarantines` | E1 |
| 7 | `test_no_dispatch_while_containment_unverified` | E1 |
| 8 | `test_worker_spawns_child_and_hangs_then_job_is_terminated` | E2, E3 |
| 9 | `test_terminate_job_removes_worker_and_descendant` | E1, E2 |
| 10 | `test_child_that_ignores_terminate_is_killed` | E1 |
| 11 | `test_job_object_kills_the_process_tree` | E1 |
| 12 | `test_exit_code_259_is_not_treated_as_alive` | E1 |
| 13 | `test_timeout_always_ends_dead_or_quarantined` | E1 |
| 14 | `test_failed_termination_leaves_session_quarantined` | E1 |
| 15 | `test_no_dispatch_while_termination_unverified` | E1 |
| 16 | `test_quarantine_survives_restart_until_recovery` | E1 |
| 17 | `test_killed_action_leaves_recovery_record` | E1 |
| 18 | `test_unknown_effect_is_not_retried` | E1 |

**Evidence required, and where it comes from.**

- **E1:** the `JobController` seam with a fake that can report any `ActiveProcesses` sequence and fail any call. This proves the procedure and the quarantine policy, and nothing about Windows.
- **E2:** the two termination tests that need a real kernel - the child-and-hang case and the descendant-removal case - on the `windows-2022` runner, with the recorded `IsProcessInJob` result, the `ActiveProcesses` series, the worker and child pids, and the exit code. The other six run at E1 against the fake `JobController`, and their native re-run belongs to E3. This proves the calls behave on a supported Windows with a real desktop.
- **E3:** the same tests recorded on the owner's Windows 10 Pro 22H2 machine, with the OS build, session type and whether assignment succeeded under whatever job the machine's launcher may already have. This is the only evidence that counts for "works here".
- **Not claimed:** none of this is proven by the API documentation, and no document in this set says it is.

### Correction B - the Phase 0 statement

The final review said "No Phase 0 file was modified", which A17 contradicts. Every document now uses the same four-part wording:

| Class | What it covers | Rule |
|---|---|---|
| Existing Phase 0 source, tests, application configuration and workflows | every file under `src/sovereign_twin/`, every existing file under `tests/`, `.env.example`, `.github/workflows/*`, `config/` | **byte-identical**; no edit of any kind |
| The two root dependency manifests | `pyproject.toml`, `requirements.txt` | **additive only**: one new `host` optional-dependency group, one appended block; no existing line changes, and nothing added to `[project.dependencies]` |
| The two documentation registers | `docs/dependency-license-register.md`, `docs/integration-register.md` | new rows only |
| New Phase 1 paths | `src/sovereign_twin/host/**`, `migrations/0002_host_session.sql`, `tests/test_host_*.py`, `docs/phase1-windows-host.md` | new files only |

The distinction that matters: **Phase 0 implementation is byte-identical; Phase 0 dependency metadata and documentation registers are extended additively; nothing else existing is touched.**

### Correction C - document count

Three counts were in circulation. The set is now described the same way everywhere:

- **Seven core Phase 1 design documents:** `phase1-final-opensource-audit.md`, `phase1-component-reuse-matrix.md`, `phase1-reuse-integration-architecture.md`, `phase1-reuse-compatibility-license-report.md`, `phase1-revised-implementation-plan.md`, `phase1-decisions.md`, `phase1-revision7-final-review.md` (the reviewed document, revised in place; its name keeps `revision7` because that is the file the owner read).
- **One standalone correction report:** this file. It carries the delta and no requirement of its own.
- **Eight files in total.**

### Correction D - T0 is a measurement, not a success gate

**The contradiction, as found.** The final review's readiness section listed "T0 runs first and passes" among the conditions that must hold before any code is written. The plan's T0 section, the plan's criterion 13, the reuse matrix and the decisions register all said the opposite: a Playwright failure on Windows 10 is a browser-provider limitation that blocks no desktop task. Both statements cannot be true.

**The rule now, stated once and used everywhere.**

1. T0 runs first, before T1, and its result is documented.
2. T0 is a measurement and an evidence task, not a mandatory success gate for the Windows Host Agent.
3. If Chromium works on Windows 10, the result is recorded with its artifact as `operational`.
4. If it fails, the precise failure, the environment and the limitation are recorded, and the capability is classified `limited` (Chromium drives a page but at least one step fails) or `unavailable` (Chromium cannot drive a page at all).
5. A T0 failure does not prevent T1, T2 or any later host task.
6. Browser automation stays independently classified, and the classification is the only thing the result changes.
7. No Windows 10 compatibility claim is made without an E3 record.

**Why sequencing is not dependency.** T0 is first in the execution order by instruction, and it has no edge into T1. The sequencing decides when it runs; the absent edge is what makes its result non-blocking. Stating both is what removes the contradiction without weakening the measurement.

**Where it was applied:** the plan's T0 section (outcome, three capability states, sequencing rule, non-blocking rule), the plan's dependency graph note, plan criterion 13, the plan's acceptance criterion 3 wording, the final review's sections 11, 15 and 16 (including its Stage 0 status table), the reuse matrix's T0 row, the decisions register's Q1, and the licence report's Windows 10 table row.

**What did not change:** T0's seven steps, its E3-only evidence requirement, the artifact per step, the rule that `NOT REPRODUCIBLE` and `NOT RUN` are never counted as a pass, and the rule that no Windows 10 claim may rest on E1 or E2. T0 was not removed, and nothing about its measurement was softened.

### Correction E - one containment and termination test inventory

**What was inconsistent.** Four different things, all in the same area:

1. Two test names were referenced by invariant and acceptance rows but were absent from the detailed table: `test_timeout_always_ends_dead_or_quarantined` and `test_child_that_ignores_terminate_is_killed`.
2. `test_breakaway_flags_are_not_set` appeared in the plan and in this report, but not in the review's invariant-level lists, and the matrix carried no test list at all.
3. Two names looked like duplicates of each other with no stated difference: `test_job_object_kills_the_process_tree` and `test_worker_spawns_child_and_hangs_then_job_is_terminated`.
4. This report's own list carried eight of the set, not all of it.

**The fix: one canonical inventory, eighteen tests, in the plan's T5.** Every other list in the set now uses those names verbatim: the plan's invariant rows I2, I7 and I8; the plan's acceptance criteria 3, 14 and 17; the review's section 6 and section 10; the matrix's T5 row; and this report.

**The distinctions the inventory now makes explicit.**

| Pair | Distinction |
|---|---|
| Test 11 and test 8 | 11 proves the procedure against the fake controller at E1; 8 proves the kernel does it at E2 and E3. Neither substitutes for the other |
| Test 9 and test 8 | 8 proves a spawned child dies with the worker; 9 proves the count converges to zero and both pids are gone |
| Test 10 | A worker that ignores a graceful stop still dies, because `TerminateJobObject` does not ask for cooperation |
| Test 12 | Liveness is the wait handle; the exit code is evidence, not a test |

**The eleven required areas, each owned by a named test.** The plan's T5 carries the mapping table: suspended creation (1), assignment before execution (1, 2), breakaway flags (3), `IsProcessInJob` (2), a worker spawning a child (8, 11), `TerminateJobObject` (9, 11), `ActiveProcesses` convergence (9), the wait handle (12), timeout behaviour (13), fail-closed on unverifiable containment or termination (5, 6, 14), and quarantine with `effect_unknown` (16, 17, 18).

**What did not change:** no test was removed, no assertion was weakened, no new mechanism was introduced, and the native suite stays at sixteen tests. Two names that existed only in prose are now in the inventory, and a duplicate-looking pair is distinguished rather than merged.

### Consolidation pass - other defects found and fixed in this same revision

The brief asked for one integrated review rather than another incremental round. These were found by reading the design as a whole against the pywin32 surface:

| # | Defect | Fix |
|---|---|---|
| 1 | `subprocess.Popen` cannot resume a `CREATE_SUSPENDED` child, so the Revision 8 spawn sequence was unimplementable | The worker is spawned with `win32process.CreateProcess(..., CREATE_SUSPENDED)` and resumed with `ResumeThread`; the guard owns the process and thread handles and reads liveness from `WaitForSingleObject`, not `Popen.poll()` |
| 2 | `JobObjectBasicProcessIdList` can return a tuple longer than its filled entries, so `len(pids) == 0` is not a liveness test | Verification uses `ActiveProcesses` from `JobObjectBasicAccountingInformation`; the pid list is not read at all |
| 3 | Assignment was "verified" by reading the pid list | `IsProcessInJob(hProcess, hJob)` is the verification |
| 4 | `GetExitCodeProcess` alone cannot distinguish a live process from one that exited with 259 | Liveness is `WaitForSingleObject(hProcess, 0)`; the exit code is recorded as evidence only |
| 5 | An inheritable job handle would let the child keep the job alive and defeat `KILL_ON_JOB_CLOSE` | The job handle is created non-inheritable, and only the pipe handles are inherited |
| 6 | Nothing forbade a descendant from leaving the job | `BREAKAWAY_OK` and `SILENT_BREAKAWAY_OK` are explicitly not set, and a test asserts the flags |
| 7 | `ST_HOST_KILL_GRACE_S` described a two-step terminate/kill that no longer exists | Replaced by `ST_HOST_JOB_VERIFY_TIMEOUT_S` (5 s) and `ST_HOST_JOB_VERIFY_POLL_S` (50 ms) |
| 8 | I2 and I8 named `poll()` | Both now name the job accounting count and the wait handle |
| 9 | A grant that expires during an in-flight action had no stated behaviour | Recorded as an accepted limit: the in-flight action is not aborted; the next dispatch is refused |
| 10 | Three document counts in circulation (seven, eight, "seven core") | Correction C above |
| 11 | "No Phase 0 file was modified" contradicted A17 | Correction B above |
| 12 | T1 built `HostSettings` from "the `ST_HOST_*` fields in the integration architecture section 8", and that section is the list of what is deliberately not integrated; no settings list existed anywhere | Section 3.1 of the integration architecture now lists every `ST_HOST_*` variable with its default and purpose, and T1 points at it |
| 13 | The review's copy of this report still said "the four native tests" at E2 after the standalone copy had been corrected to two | Both copies now carry the same sentence |
| 14 | The matrix's T5 component row still gave the pre-correction estimate (330 to 410) while its own summary table gave the corrected one (370 to 470) | The component row now reads 370 to 470, and the totals in both documents agree |

### Every changed section

| Document | Section | Change |
|---|---|---|
| `phase1-correction-report.md` | all | rewritten as the Revision 9 delta: the termination procedure, the two wording corrections, the consolidation list |
| `phase1-revised-implementation-plan.md` | header | the final correction, inside the same revision identity |
| | 1 (graph) | T0 is first by instruction, not by an edge |
| | T0 | the sequencing rule, the three capability states, and the per-step outcome vocabulary |
| | 7 (acceptance) | criterion 3 names T5's sixteen-test suite and separates T9's functional suite; criterion 13 states the T0 rule |
| | T5 tests | the canonical eighteen-test inventory and the eleven-area coverage map |
| | T5 items 2 and 3 | containment spawn via `CreateProcess`; the whole-job termination procedure and handle lifetime |
| | T5 tests | eight new tests: whole-job termination, quarantine on an unverified kill, no dispatch while unverified, `IsProcessInJob`, handle inheritance, breakaway flags, exit code 259, and the child-and-hang case at E2 and E3 |
| | 5 (invariants) | I2 and I8 restated against the job accounting count and the wait handle |
| | 6 (vocabulary) | unchanged |
| | 7 (acceptance) | criterion 14 rewritten to the whole-job procedure; criterion 17 added for the job flags |
| | 8 (estimate) | +40 to 60 lines for the process wrapper |
| `phase1-reuse-integration-architecture.md` | 3 | the module layout names whole-job termination; the import rule names `win32process` and `win32event` |
| | 3.1 (new) | the host settings table, which the plan's T1 now points at |
| | 4 | the termination path rewritten; the `JobController` seam; handle lifetime; what the API does not guarantee |
| | 7 | I2 and I8 rows |
| | 9 | the failure-containment rows for termination and verification |
| `phase1-decisions.md` | 3 | A14 rewritten; A18 added (the verification primitive and why the pid list is not read) |
| | 6 | pywin32 row now names the specific APIs |
| `phase1-component-reuse-matrix.md` | T0 | non-blocking row and the three capability states |
| | T5 | the termination mechanism, the canonical test inventory, and the corrected estimate |
| `phase1-final-opensource-audit.md` | 8 (capability table) | the termination row names `TerminateJobObject` and `ActiveProcesses` |
| `phase1-reuse-compatibility-license-report.md` | 9.7 | the evidence requirement for the job APIs |
| `phase1-revision7-final-review.md` | 0 | this report as section 0, including corrections D and E |
| | 11 | T0 sits first by instruction, not by an edge |
| | 15 | a T0 failure is a browser limitation, not a Phase 1 blocker |
| | 16 | the Stage 0 status table; the T0 condition restated as sequencing |
| | 6 | the A14 section rewritten |
| | 10 | the I2 and I8 rows |
| | 13 | risk R1 and a new risk for termination verification |
| | 14 | the rollback row for containment |
| | 16 | the readiness answer, with conditions, blockers and accepted risks |
| | 17 | the document count, in the three-part form |

### What did not change

Architecture A and Python 3.12 (D13, D14), A17 and the four-class boundary, D7 to D12, all thirteen invariants in number and intent, N1 to N5 and the E1/E2/E3 rules, the T5-I/T5-A split, the acyclic graph and its topological order, the five tools, the five pins, the vendoring conditions, and every native evidence requirement. No acceptance criterion was weakened; criterion 14 was made stricter, and criterion 17 is new.

**Implementation remains unauthorized.** No code, dependency, lockfile, CI, Phase 0 implementation or Git change was made in producing this revision.

---

The Stage 0 closure status is in section 16 of this review. The cross-document consistency checklist is the appendix of the standalone correction report, which is the same text as this section.

---

## 1. Executive recommendation

**Architecture A, Python 3.12, bounded reuse - selected by the owner on 26 December 2026 (D13, D14).** Specifically:

1. **Python 3.12 is retained for Phase 1 (D14).** The 3.14 migration is feasible - every dependency installs - but it buys nothing Phase 1 can use, and it would move the orchestration layer (LangGraph) onto an interpreter its maintainers do not declare support for. The migration design is retained as an appendix for the record.
2. **Do not adopt Windows-MCP, at either interpreter.** Its two genuinely valuable components are a second UIA client (forbidden by D12, replacing the provider approved by D1) and a hook-based presence detector that duplicates the OpenAdapt observer the owner has already approved (D8).
3. **Keep the Revision 6 component set**, with three changes: containment is now a precondition with no weaker fallback (A14), the six owner decisions are recorded and applied (D7 to D12), and the three-valued result vocabulary is fixed everywhere.
4. **Preserve all thirteen invariants, the T5-I/T5-A split, the acyclic graph and every E3 requirement.** Nothing in this review weakens an acceptance criterion; two invariants are restated more strictly.

---

## 2. Python 3.12 versus 3.14

| Question | Answer |
|---|---|
| Does the project's dependency set install on 3.14? | **Yes.** Every pure-Python pin is `py3-none-any`; pydantic-core, greenlet, psutil, pywin32 and Pillow all publish `cp314` `win_amd64` wheels |
| Does every dependency declare 3.14 support? | **No.** LangGraph declares 3.10-3.13 at both the pinned 1.2.25 and the latest 1.3.6; `langgraph-checkpoint-sqlite` declares no Python classifiers at all |
| Does CPython 3.14 support Windows 10? | **Yes**, at the platform level (PEP 11 keeps Windows 10 and later on Microsoft's Modern Lifecycle Policy) |
| Would 3.14 make Phase 1 materially stronger? | **No.** The only 3.14-only components that could help are Windows-MCP's, and every one of them is rejected on architectural grounds (section 3) |
| What does 3.14 cost? | A whole-project interpreter migration, a full Phase 0 regression pass on a new interpreter, Playwright/LangGraph/MCP/OpenHands compatibility work, and an orchestration layer running outside its declared support |

**Decision: retain Python 3.12 (D14, 26 December 2026).** The plan's section 11 carries the migration design as an appendix, retained so a future reopening starts from a plan rather than a promise.

---

## 3. Windows-MCP adoption decision

**Not adopted, and confirmed as such by D14 (Python 3.12 retained) and A16.** The source-level audit (audit Part II, sections 15 and 16) found:

- `requires-python = ">=3.14"` since 2026-08-04 (commit `e597bbc`); 3.12 was supported for 27 days (2026-07-08 to 2026-08-04).
- The last 3.12 release, 0.8.5, contains `uia/`, `tree/` (with `ia2.py`), `watchdog/` and `vdm/`, but **no `desktop/control*`**: the ownership subsystem arrived 2026-10-03 in commit `d2379de`.
- The ownership subsystem is a policy this design rejects (idle timeout plus a consent dialog, where D6 says inactivity is never evidence of absence) and a second approval surface (D4).
- Its `uia/` layer is 14,261 lines of a vendored `uiautomation` (Apache-2.0 inside an MIT repository) and would be a second UIA client, which D12 defers.
- It has **no job objects** and no process-tree termination, so it would not have solved A14 either.
- Telemetry: a PostHog client with `us.i.posthog.com` as the default host, switchable off by `ANONYMIZED_TELEMETRY=false`.
- Its hook and injected-input code (`control_win32.py` 382 lines, `control_hooks.py` 163 lines) is stdlib-only and vendorable at 3.12 - but it duplicates the OpenAdapt observer D8 approved. It is recorded as the fallback if that adaptation fails its conditions.

---

## 4. Architecture comparison

The full seventeen-dimension comparison is in `phase1-reuse-integration-architecture.md`, section 1.1. In one line each:

- **A - 3.12 + bounded reuse:** one provider, one authority, one process boundary, five dependencies, ~1,890 to 2,335 own lines (estimate) plus ~400 vendored. **Selected by the owner (D13, D14).**
- **B - 3.14 + selective Windows-MCP:** the same system after a whole-project interpreter migration, for components that are either policy-rejected or duplicative. Rejected on the evidence that the 3.14-only delta is unusable.
- **C - 3.14 + full Windows-MCP:** ~900 to 1,400 own lines (estimate) bought with a second UIA client, a second approval surface, two process models, telemetry and a provider replacement that contradicts D1. Rejected.

---

## 5. Component-by-component reuse decisions

| Component | Decision | Reused | Remains custom |
|---|---|---|---|
| T0 | ADOPT (existing Playwright) | the whole browser engine | the measurement |
| T1 | ADOPT pywinauto + five pins | pywinauto, pywin32, comtypes, psutil, Pillow | `HostSettings`, the two additive manifests, `host/.env.example` |
| T2 | CUSTOM (a gate artifact) | pywinauto unittest patterns | five checks, five PASS (D11) |
| T3 | ADAPT pywinauto behind a CUSTOM seam | all desktop primitives | protocol, `NullBackend`, errors, caps |
| T4 | ADAPT identity, CUSTOM refs | `runtime_id`, `handle` | hash, re-resolve, namespacing |
| T5 | COMBINE pywinauto + pywin32 + psutil + a vendored observer | job objects, session state, presence detection, supervision | containment, state machine, lease, grant, watcher, recovery |
| T6 | CUSTOM | Phase 0 registry, executor | five schemas, handlers, host CLI |
| T7 | ADOPT Phase 0 evidence, CUSTOM verifiers | `ArtifactStore`, `RecoveryService`, `effect_unknown` semantics | five verifiers, `expect` |
| T8 | ADOPT Phase 0 policy and approval | `PolicyEngine`, `ApprovalService` | the classifier |
| T9 | CUSTOM suite, purpose-built fixture (D10) | pytest, patterns from OpenAdapt's Windows tests | 14 functional tests, N1-N5 |
| T5-A | ADOPT the acceptance machinery | gate and report format | the T5-A record |
| T10 | ADOPT the workflows | `windows.yml`, release gate | one capability, one scenario step |

**Custom development eliminated by this review cycle, against the Revision 5 plan (estimate):** roughly 180 to 330 own lines in T5 (the four hand-written detectors and the kill bookkeeping), replaced by roughly 350 to 450 vendored, attributed lines and calls into pywin32 and psutil. Nothing in T6, T7, T8, T10 moves, and T3/T4 move only slightly, because those are contract and authority work with no upstream equivalent.

---

## 5.1 The Phase 0 file boundary (A17)

Revision 7 contradicted itself: it promised that no Phase 0 file would be edited while T1 listed edits to `pyproject.toml`, `requirements.txt`, `src/sovereign_twin/config.py`, `.env.example` and `Settings.redacted()`.

**The repository at `816f1f9`, inspected:** all five exist. `pyproject.toml` carries the dependency list, the `dev` and `openhands` extras, and the `integration` and `windows` pytest markers already. `requirements.txt` mirrors the ten pinned dependencies and `requirements-dev.txt` chains it - that chain is the install path in `README.md` and `docs/windows-install.md`. `config.py` holds a frozen `Settings` with 35 fields and `redacted()` at line 132. `migrations.py` **globs `migrations/*.sql`**, so a new migration needs no registration edit at all.

**The boundary, chosen and now uniform across all eight documents:**

| Class | Files |
|---|---|
| Modified, additive only | `pyproject.toml` (one `host` optional-dependency group), `requirements.txt` (one appended block) |
| Modified, documentation rows | `docs/dependency-license-register.md`, `docs/integration-register.md` |
| Byte-identical, never touched | every existing file under `src/sovereign_twin/` and `tests/`, `.env.example`, the workflows, `config/` |
| New | `src/sovereign_twin/host/**`, `migrations/0002_host_session.sql`, `tests/test_host_*.py`, `docs/phase1-windows-host.md` |

**The design consequence:** `HostSettings` in a new `host/config.py` (its own `from_env` and `redacted()`), host variables in a new `host/.env.example`, new tests in `tests/test_host_config.py`. `Settings`, `Settings.redacted()`, `config.py` and the root `.env.example` are untouched.

**The rejected option:** a third manifest (`requirements-host.txt`) to keep a strict new-files-only rule. Rejected because the documented install path would not read it, and its failure mode is a silent missing dependency at import time on a fresh machine. Recorded with its reason in A17 and in the correction report.

**How it is tested:** `test_phase0_boundary_diff`, `test_manifest_changes_are_additive`, `test_phase0_sources_are_byte_identical` (acceptance criterion 11).

---

## 6. The containment and whole-job termination correction (A14, A18)

**What Revision 6 said, and why it was unsafe:** on failure to create the job object, the guard recorded `job_unavailable`, fell back to `terminate()`/`kill()` on the direct child, and continued. Terminating the direct child does not establish that its descendants are dead, and enumerating descendants before a kill is a race.

**What Revision 7 fixed, and what it left broken.** Revision 7 made containment a precondition: spawn suspended, assign to a job with `KILL_ON_JOB_CLOSE`, verify, then resume; any failure quarantines. That part stands. But the timeout path still ended with `terminate()` and `kill()` on the direct worker. Killing the worker does not kill what it started, and the job query afterwards only observed the job; nothing in the sequence terminated the tree. The spawn step was also unimplementable as written, because the design held a `subprocess.Popen` and `Popen` exposes no thread handle, so nothing in that API can resume a suspended child.

**What Revision 9 requires:**

1. **Containment before execution.** `win32job.CreateJobObject`, `SetInformationJobObject` with `LimitFlags 0x2000` (`KILL_ON_JOB_CLOSE`) and no breakaway flags, `win32process.CreateProcess(..., CREATE_SUSPENDED)`, `AssignProcessToJobObject(hJob, hProcess)`, `IsProcessInJob(hProcess, hJob)` must return true, then `ResumeThread(hThread)`. The worker executes nothing before that sequence completes.
2. **Fail closed.** Any failure kills the still-suspended child, closes the handles, records the failing step and its WinError, and **quarantines the session**. No dispatch occurs, because the worker never ran.
3. **Whole-job termination on deadline.** `TerminateJobObject(hJob, EXIT_CODE_TIMEOUT)`, then a bounded loop until `ST_HOST_JOB_VERIFY_TIMEOUT_S` (5 s) every `ST_HOST_JOB_VERIFY_POLL_S` (50 ms) reading `ActiveProcesses` from `JobObjectBasicAccountingInformation` and `WaitForSingleObject(hProcess, 0)`.
4. **Verified or quarantined, never assumed.** Verified: record the exit code, close `hProcess` and `hThread`, then close `hJob`, and move to `recovering`. Not verified: record `host.session.quarantine` with the last observed counts, **leave `hJob` open** so the backstop stays armed for the life of the agent, and move to `quarantined`.
5. **The verification primitive is chosen against a known hazard (A18).** `JobObjectBasicProcessIdList` is not a liveness signal: pywin32 allocates `PyTuple_New(NumberOfAssignedProcesses)` and fills only `NumberOfProcessIdsInList` slots, so after a process exits but before it is reaped the tuple's length says nothing. The scalar `ActiveProcesses` is the primitive, and `GetExitCodeProcess` is never the liveness test because 259 is both `STILL_ACTIVE` and a legal exit code.
6. **Handle lifetime.** The job handle stays open for the worker's life (`KILL_ON_JOB_CLOSE` fires on the last close), is created non-inheritable (an inherited copy keeps the job alive and the backstop never fires), and is closed in exactly one place. The ledger records observations, never handles.
7. **Effect-unknown is untouched.** The job changes how a process dies, not what it did; an interrupted action stays `effect_unknown` and is resolved from the pre-action screenshot.
8. **No guarantee beyond what the API gives.** `TerminateJobObject` terminates the processes *currently associated*; the whole-tree claim rests on assignment-before-execution and the absent breakaway flags. Emptiness is not instantaneous, which is why verification is bounded and a miss is a quarantine.

**Where it was applied:** I2 and I8 restated (plan section 5), the worker lifecycle and termination procedure (plan T5 items 2 and 3), acceptance criteria 14 and 17 (plan section 7), the termination path and invariant table (integration architecture sections 4 and 7), the failure-containment table (section 9), the tests `test_worker_spawns_child_and_hangs_then_job_is_terminated`, `test_terminate_job_removes_worker_and_descendant`, `test_failed_termination_leaves_session_quarantined`, `test_no_dispatch_while_termination_unverified`, `test_assignment_verified_by_is_process_in_job`, `test_job_handle_is_not_inherited`, `test_breakaway_flags_are_not_set`, `test_exit_code_259_is_not_treated_as_alive`, the decisions register (A14 rewritten, A18 added), and the capability row in the audit.

**The Windows facts this rests on:** read from the pywin32 source, `win32/src/win32job.i` and `win32/src/win32process.i`, not from its documentation: the signatures in the correction report table, the `ActiveProcesses` field, the pid-list construction, and `CREATE_SUSPENDED` returning a thread handle. Microsoft's Hybrid Computer Use uses the same job technique in Go (`windows_parent_death_windows.go`, `jobObjectLimitKillOnJobClose = 0x00002000`). Whether any of it behaves this way on his machine is E2/E3 evidence that does not exist yet.

---

## 7. The owner decisions, as recorded

| # | Decision | Recorded as | Where it is applied |
|---|---|---|---|
| Q-R1 | N4 may be satisfied by a genuine NOT REPRODUCIBLE | **D7** | plan section 6; acceptance criterion 8; T5-A |
| Q-R2 | Vendor the OpenAdapt observer, conditionally | **D8** | plan T5 item 10; integration architecture section 10; licence report section 2 |
| Q-R3 | A keyboard hook only as presence detection, with six required tests | **D9** | plan T5 item 9 and the test table; integration architecture section 5 |
| Q-R4 | No pywinauto sample executable for now | **D10** | plan T9; matrix T9 |
| Q-R5 | T2 requires five PASS results | **D11** | plan T2 and the gate rules; acceptance criterion 2 |
| Q-R6 | No second UIA provider | **D12** | plan T1 and acceptance criterion 16; decisions register section 7 |
| O3 | Architecture A | **D13** | section 4; integration architecture 1.1; plan header |
| O4 | Python 3.12 retained | **D14** | section 2; plan header and section 11 (appendix) |

**Provenance:** the six Revision 7 decisions arrived in the owner's own app-chat message of 26 December 2026 at 17:03 (message `ingressevent-01MASE1GWP6ZXBF7MTQDH75GD9`, 16,558 characters), and the two Revision 8 decisions in his message at 17:34 (message `ingressevent-01MASFTT4Y2XGERJZ8AVD4JWBS`, 2,259 characters). Both were checked against the messages rather than against a brief's summary, and are recorded as his decisions in `docs/phase1-decisions.md`.

---

## 8. The target branch

The brief names `phase-0-reuse-first` as the target branch.

**Finding:** the branch exists on the remote at `7e924d7`, and **its tree is identical to `main`** at `816f1f9` - the only difference is the merge commit `816f1f9` itself ("Merge Phase 0 reuse-first foundation into main"), which changes no files. There is also `phase-0-foundation` at `4f56a39`.

**What was done about it:** nothing. No branch was created, switched to, merged or pushed. The seven documents are untracked working-tree files in the existing clone, on `main`, which is the baseline every document names. If the owner wants them on `phase-0-reuse-first`, that is a one-command operation for him or for whoever commits them, and it changes no content.

---

## 9. Dependency and licence implications

| Item | Consequence |
|---|---|
| Five runtime additions (pywinauto BSD-3, Pillow `MIT-CMU`, pywin32 PSF, comtypes MIT, psutil BSD-3) | Permissive; no conflict with the project's "Proprietary - personal use" declaration; each recorded with the source of its licence value |
| ~400 vendored MIT lines from OpenAdapt (commit `93b49f3`) | MIT text and a NOTICE naming origin, commit, removals and changes; one adapter; a reversible setting; a row in `docs/dependency-license-register.md` |
| `uiautomation` (Apache-2.0) | **Not a dependency** (D12); recorded as a named option only |
| pywinauto `apps/` binaries | **Not used** (D10); the licence question about them is closed rather than left open |
| Windows-MCP | **Not a dependency** at either interpreter; if it ever were, its `uia/` carries Apache-2.0 obligations on top of the repository's MIT |
| No GPL, LGPL or AGPL anywhere | No copyleft obligation attaches to the repository |

---

## 10. All thirteen invariants, checked

| Invariant | State after Revision 7 | Test that measures it |
|---|---|---|
| I1 - one request in flight | intact | `test_no_second_action_while_busy` |
| I2 - confirmed termination before continuing | **restated, stricter**: `TerminateJobObject` issued, `ActiveProcesses` reads 0, the wait handle signalled; no containment means no dispatch | `test_terminate_job_removes_worker_and_descendant`, `test_worker_spawns_child_and_hangs_then_job_is_terminated`, the containment tests, `test_child_that_ignores_terminate_is_killed` |
| I3 - unknown outcome never re-executed | intact | `test_unknown_effect_is_not_retried` |
| I4 - every abandonment recorded | intact | `test_killed_action_leaves_recovery_record` |
| I5 - recovery requires evidence | intact | `test_session_requires_resolution_before_idle` |
| I6 - one desktop lease holder | intact | `test_two_tasks_cannot_hold_lease`, `test_orphaned_lease_released` |
| I7 - no dispatch in unsafe states | intact, extended to `containment: none` | `test_no_dispatch_in_unsafe_states`, `test_no_dispatch_while_containment_unverified` |
| I8 - deadline ends in a verified-empty job or quarantine | **restated**: no third outcome, no weaker mode, no retry after an unverified termination | `test_timeout_always_ends_dead_or_quarantined`, `test_failed_termination_leaves_session_quarantined`, `test_no_dispatch_while_termination_unverified` |
| I9 - batch stops on desktop change | intact | `test_batch_stops_on_desktop_change` |
| I10 - no physical action without a live grant | intact | `test_no_action_without_grant`, `test_inactivity_never_creates_a_grant`, `test_only_the_owner_command_writes_availability` |
| I11 - activity signals are subtractive only | intact, with a provenance-based signal and D9's privacy tests | `test_each_signal_revokes`, `test_activity_never_grants`, `test_presence_adapter_carries_no_key_identity`, `test_injected_input_is_not_owner_activity` |
| I12 - grant expiry and durable revocation | intact | `test_grant_expires`, `test_revocation_survives_restart` |
| I13 - exactly two background exemptions | intact | `test_exempt_set_is_exactly_the_two_read_tools`, `test_every_host_tool_is_classified` |

No invariant was weakened. Two were restated more strictly in two successive revisions (containment, then whole-job termination with a verified primitive) and one (I11) gained a privacy test that did not exist before.

---

## 11. The dependency graph, and the T5-I / T5-A separation

```
T0   (no code, independent)

T1 -> T2 -> T3 --+--> T4 ------+
                 |              +--> T6 --+--> T7 -> T9 -> T5-A -> T10
                 +--> T5-I -----+         +--> T8
```

Topological order: `T0, T1, T2, T3, T4, T5-I, T6, T7, T8, T9, T5-A, T10`. Acyclic by construction: every edge points forward.

**T0 sits first by instruction, not by an edge.** It runs before T1 and its result is recorded, and nothing downstream depends on it passing. That is what makes it a measurement rather than a gate.

- **T5-I** (implementation gate) unblocks T6, T7 and T8: the code exists and all thirteen invariants pass at E1, with I1, I2, I8 and I9 also at E2.
- **T5-A** (final acceptance) closes T5: all thirteen at E1 **and** N1 to N5 at E3, with N4 permitted to be NOT REPRODUCIBLE (D7).
- Neither substitutes for the other, and T10 cannot claim acceptance before T5-A.

---

## 12. The native evidence requirement (N1 to N5)

| # | Test | Evidence class | Rule |
|---|---|---|---|
| N1 | `test_win32_detects_injected_input` | E3 only | must be PASS |
| N2 | `test_win32_detects_foreground_change` | E3 only | must be PASS |
| N3 | `test_win32_detects_lock_and_unlock` | E3 only | must be PASS |
| N4 | `test_win32_detects_disconnected_session` | E3 only | PASS or NOT REPRODUCIBLE (D7), never counted as PASS |
| N5 | `test_win32_does_not_treat_video_or_reading_as_input` | E3 only | must be PASS |

No CI run produces any of them. E2 may attempt N1 and N2 as a smoke check, and that result carries no acceptance weight.

---

## 13. Remaining technical risks

| # | Risk | Likelihood | Impact | Mitigation in this plan |
|---|---|---|---|---|
| R1 | Containment is unavailable on his session (job creation denied, or assignment refused) | low | Phase 1 cannot run on that machine | Fail closed, quarantine, and report as a blocker rather than working around it |
| R11 | A termination cannot be verified inside the 5 s window: `ActiveProcesses` stays above 0 because a process is wedged, or the system is slow to reap | low | The session quarantines, and the task in flight is abandoned to the owner | The window is a default, tunable in `HostSettings`; the job handle stays open so the backstop remains armed; the record carries the last counts so the cause is diagnosable. A retry would be a weaker guarantee, so there is none |
| R2 | The vendored observer misreports input, or cannot be cut to presence-only | medium | The adaptation is withdrawn and T5 grows by ~250 to 300 lines | `ST_HOST_PRESENCE_SOURCE=handwritten`; D9's conditions checked before vendoring |
| R3 | A keyboard hook is present at all on a machine he also uses | certain | Privacy exposure, mitigated but not eliminated | Presence-only type, six tests, and the hook exists only while a grant is live |
| R4 | pywinauto 0.6.9 is 18 months old; a 3.12 defect forces the 1.0.0b1 beta | low to medium | A port, not a bump (the beta restructured the package layout) | T2/T3 prove the pin before anything is built on it |
| R5 | An application he needs exposes no usable UIA tree | medium | That application cannot be automated in Phase 1 | Deferred visual provider reopens as its own decision; Q4 records it |
| R6 | Windows 10 differs from the `windows-2022` runner in a way that matters | medium | Native tests pass in CI and fail on his machine | E3 requirements; T9's recorded Windows 10 run |
| R7 | The controlled test application behaves differently on the two Windows versions | low | Two fixtures, or tests move to his machine | Q6 |
| R8 | `effect_unknown` actions accumulate and stall tasks | medium | Owner workload | Recovery with evidence is the existing procedure; the pre-action screenshot is the evidence |
| R9 | A second entry point drifts from the stock CLI | medium | A Phase 0 command missing from the host path | A test asserts the host registry equals the Phase 0 registry plus exactly five names |
| R10 | LangGraph or another dependency drops 3.12 support before Phase 1 ends | low | A forced migration under time pressure | The migration design in the plan, section 11, is ready |

---

## 14. Rollback strategy

| Change | How it is undone | Cost |
|---|---|---|
| The vendored observer | `ST_HOST_PRESENCE_SOURCE=handwritten`; the hand-written detector is written and the vendored directory deleted | ~250 to 300 lines, one task's worth of work |
| The job object, and whole-job termination | Not reversible, by design: without containment the session quarantines, and without `TerminateJobObject` there is no tree kill. If a future Windows change makes jobs unavailable, the fallback is a container or a separate session, not a weaker kill | A design decision, not a setting |
| The five pins | Remove from `pyproject.toml`/`requirements.txt`; Phase 0 does not import them | Minutes |
| The whole host capability | `ST_HOST_ENABLED` unset: no tools registered, no process started, no migration run. Phase 0 behaviour is preserved by test | Minutes |
| A 3.14 migration, if one were attempted | Delete `.venv314`; `.venv` on 3.12 was never touched | Minutes |

---

## 15. What remains unproven

Everything below is a claim this review does **not** make, and no document in this set makes it:

1. That pywinauto 0.6.9 installs, imports and automates on Windows 10 Pro 22H2 (T2).
2. That pywin32's job objects, session queries and last-input call behave as documented on his machine (T5 native, N1-N5).
3. That the vendored observer installs its hooks in his session and filters injected input (N1, N5).
4. That `OpenInputDesktop` fails in a disconnected session on his machine, or that the condition can be created there at all (N4).
5. That Playwright 1.66.1 drives Chromium on Windows 10 (T0). If it does not, that is a browser-provider limitation recorded as `limited` or `unavailable`, not a Phase 1 blocker and not a reason to delay any host task.
6. That the controlled test application behaves the same on Windows 10 and Windows Server 2022 (Q6).
7. That his real applications expose usable UIA trees (Q4).
8. That the five tools, as specified, are sufficient for the tasks he actually wants done.
9. Any latency, memory or performance figure quoted in these documents: they are estimates, labelled as such.
10. That Windows-MCP or HCU would work on his machine: neither was installed or run, and neither is proposed.

**Evidence classes, restated:** E1 is Linux CI and proves policy; E2 is the `windows-2022` runner and proves the code paths run on a supported Windows; E3 is his machine and is the only evidence that counts for "works here". No document may upgrade an E1 or E2 result into a Windows 10 claim.

---

## 16. Is the design ready for implementation?

**The plain answer: yes to a staged start, no to a blanket go-ahead.**

The design is complete and internally consistent, and no design question stands between it and the first task. What is not established is whether three of its load-bearing assumptions hold on his machine: that pywinauto 0.6.9 installs and drives a real desktop under Python 3.12 on Windows 10 Pro 22H2, that a job object can be created and assigned under whatever launcher his session already runs, and that the vendored presence observer installs its hooks and filters injected input there. One of those - the job object - can turn Phase 1 off entirely on that machine rather than merely slow it down. So the honest statement is: **ready to authorize T1 and T2, with T0 run first as a measurement, and ready to authorize T5 only behind the native evidence T5 itself has to produce. Not ready to authorize the remaining tasks as one commitment.**

What is settled: the architecture (A, Python 3.12, D13 and D14), the component decisions, the Phase 0 boundary (A17), the thirteen invariants with their tests, the acceptance criteria, the acyclic task graph, the licence obligations, and the failure and rollback behaviour of every reuse point. Fourteen owner decisions are recorded and settled; two owner questions remain open (the vault key location and the default cloud model), and neither blocks the tasks this answer covers.

### Stage 0 status, in the three parts the brief asks to keep separate

| Part | Status |
|---|---|
| **Design readiness** | **Closed.** The architecture and the documentation are closed as of this revision: no design question is open, no document contradicts another, and every requirement has a test or an evidence record that measures it |
| **Implementation authorization** | **Unauthorized.** It remains unauthorized until the owner grants it explicitly, in his own words. Nothing in this set is authorization |
| **Native evidence** | **Still required.** T2, the two native termination tests, N1 to N5, T9 and T0 produce it on his Windows 10 Pro 22H2 machine, and nothing else can |

### Conditions that must hold before any code is written

1. **The owner authorizes it in his own words.** Nothing in this set is authorization, and no agent may treat it as such.
2. **T1 comes before any host code**, so the pins and the boundary land in the two additive manifests before anything imports them.
3. **T2 produces E3 evidence for pywinauto 0.6.9 on 3.12 on his machine** before T3 to T10 are built on it.
**Sequencing, which is not a condition:** T0 is run first, before T1, and its result is documented. It is deliberately absent from the list above, because T0 is a measurement and an evidence task rather than a success gate, and a Playwright failure on Windows 10 blocks nothing. It is sequenced first because the browser provider is the one adopted component with a stated Windows 11 floor, and the documentation should record what it actually does on his machine rather than assume it. A `limited` or `unavailable` result is recorded as a browser-provider limitation with the failing steps and their errors, browser automation is classified accordingly, and T1, T2 and every later host task proceed.

### Blockers, and exactly what closes each

| # | Blocker | What closes it |
|---|---|---|
| B1 | Implementation is unauthorized | The owner's explicit go-ahead, in his words, in the app chat |
| B2 | pywinauto 0.6.9 on Python 3.12 on Windows 10 Pro 22H2 is unproven: no install, import or automation has been run anywhere | T2's probe, run on his machine, recorded as E3 with the interpreter version, the package version and the OS build. Documentation cannot close this: the package's classifiers are not evidence that it works here |
| B3 | The job object's behaviour on his session is unproven: assignment under whatever job his launcher may already create, `ActiveProcesses` transitions, child termination | The two termination tests that need a real kernel, run on his machine, recorded as E3 with `IsProcessInJob`, the `ActiveProcesses` series, the pids and the exit code. If assignment is refused, the design has **no fallback** and Phase 1 needs a new decision (container or separate session), which is a design change, not a setting |
| B4 | The vendored presence observer is unproven on his session: hook installation, injected-input filtering, lock and disconnect signals | N1, N4 and N5 recorded at E3. If they fail, `ST_HOST_PRESENCE_SOURCE=handwritten` withdraws the adaptation and T5 grows by an estimated 250 to 300 lines, which is a scope change the owner should approve before authorizing T5 |
| B5 | The vault key location (O1) is undecided | His answer. It blocks T7 only |
| B6 | The default cloud model (O2) is undecided | His answer. It blocks T8 only |

B5 and B6 do not block anything else and neither is a reason to delay T0 to T5.

### Accepted risks, and why each is acceptable

| # | Accepted risk | Why it is acceptable |
|---|---|---|
| 1 | A grant that expires during an in-flight action does not abort that action | The action is bounded by the deadline, the next dispatch is refused, and aborting mid-action would create the `effect_unknown` states the design exists to avoid |
| 2 | Some `effect_unknown` resolutions will need the owner: the screenshot comparison cannot always decide | The alternative is a retry, which risks a duplicate action on his real desktop. An unresolved task that waits for him is the safer failure |
| 3 | A low-level input hook exists while a grant is live | The event type carries presence only, six tests assert it, and the hook exists only while a grant is live. The alternative is no activity signal at all, which is worse for D6 |
| 4 | A launcher that refuses assignment quarantines the session | Quarantine is the correct outcome when containment cannot be established; the alternative is a claim the design cannot support |
| 5 | The `windows-2022` runner is not Windows 10, so E2 cannot settle the machine question | This is why E3 exists and why no document upgrades E2 to a Windows 10 claim. The risk is real and is named rather than hidden |
| 6 | Every line and duration figure in this set is an estimate | They are labelled as estimates throughout, they are ranges rather than points, and the plan's gates do not depend on them |

### The evidence that closes what documentation cannot

Nothing further can be settled by writing. What remains needs a Windows 10 Pro 22H2 machine and a recorded result: T0 for the browser provider, T2 for pywinauto, the two native termination tests and N1 to N5 for the host's two riskiest assumptions, T9 for the UIA backend against a real application, and Q4 and Q6 for the applications and the fixture. Each of those produces an E3 record; none of them can be produced by reasoning about source code, and none may be inferred from E1 or E2.

### Statement of authorization

**Implementation is unauthorized.** This review is a design deliverable, and Revision 9 changes documentation only. Specifically:

- No production source code was written or modified.
- No dependency was installed, upgraded or removed; no pin, lockfile or workflow was changed.
- **No Phase 0 implementation file was modified.** No file under `src/sovereign_twin/` or `tests/` was touched, `.env.example` was not touched, and no workflow was touched. Phase 0 dependency metadata (`pyproject.toml`, `requirements.txt`) and the two documentation registers are the only existing files this plan allows to change, additively, and that change belongs to T1, which has not been written.
- No Git operation of any kind was performed: no commit, push, merge, rebase, branch creation or branch switch. The eight documents are untracked working-tree files.
- No native desktop automation was run; no keyboard or mouse hook was installed; Windows-MCP and HCU were not run or installed.
- Python 3.14 was not installed and no environment was changed.

**No implementation work has started.** T0 has not been run, T1 has not been written, T2 has not been attempted, and nothing from T3 to T10 or T5-A exists. The cross-document consistency checklist behind this closure is the appendix of the standalone correction report. Work may begin only after the owner approves this document and the revised plan, and even then in the order the graph states.

---

## 17. The documents

**Eight files: seven core Phase 1 design documents and one standalone correction report.** The correction report carries the delta and no requirement of its own; the seven core documents carry every requirement. The final review is the seventh core document and keeps the file name `revision7` because that is the file the owner read and this is that file, revised in place.

| # | Document | Lines | What it holds |
|---|---|---|---|
| 1 | `docs/phase1-final-opensource-audit.md` | 493 | Source-level audit of four named repositories and thirteen discovered ones; fourteen capabilities; Windows 10 and Python 3.12; Part II on Python 3.14, Windows-MCP at source level, and the ecosystem |
| 2 | `docs/phase1-component-reuse-matrix.md` | 280 | Every component T0-T10 and T5-A; the ten attributes the brief asks for; the Windows-MCP mapping |
| 3 | `docs/phase1-reuse-integration-architecture.md` | 372 | Where reused code sits; the three architectures compared across seventeen dimensions; import boundaries; the termination path and its limits; invariant preservation; attribution; failure containment |
| 4 | `docs/phase1-reuse-compatibility-license-report.md` | 247 | Versions, licences with their source, where the pins live, Python 3.12 decision and 3.14 evidence, Windows 10 status, obligations, the ship gate |
| 5 | `docs/phase1-revised-implementation-plan.md` | 508 | The plan, Revision 9: the boundary, containment and whole-job termination, five PASS, the three-valued vocabulary, the migration appendix |
| 6 | `docs/phase1-decisions.md` | 220 | D1 to D14, the technical decisions A1 to A18, the open questions, the licence verification |
| 7 | `docs/phase1-revision7-final-review.md` | 590 | The Revision 9 consolidation: the correction report, the readiness answer, the decisions, the comparison, the boundary, the invariants, risks, rollback, what is unproven |
| 8 | `docs/phase1-correction-report.md` | 276 | The Revision 9 delta on its own: the three corrections, the consolidation table, every changed section, what did not change |

**How the count is stated, in one form only:** seven core design documents, plus one standalone correction report, equals eight files. Any earlier count of seven, or of "seven plus a report" used as if the report were a ninth, is superseded by this line.

**Reading order for the owner:** the correction report first (eight minutes, it is the delta), then section 16 of this review (the readiness answer), then the plan's section 7 (acceptance criteria). Everything else is reference.
