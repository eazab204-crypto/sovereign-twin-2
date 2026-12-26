# Revision 9 correction report

**Project:** Sovereign Twin 2.0
**Phase:** Phase 1 - Windows Host Agent
**Baseline:** `main` at `816f1f95e19303bbeb96d8f61e2d89b0275ecb3c`; Revision 8 is the reviewed baseline, Revision 9 is this correction
**Date:** 26 December 2026
**Status:** documentation only. **Implementation remains unauthorized, and no task has been started.** T0 is a measurement rather than a gate, and the gates that do exist stay closed.

This file is the delta, and it carries the same content as section 0 of the final review. It also records the final targeted consistency correction, which was applied inside the same Revision 9 identity rather than as a new revision: corrections D and E below, and the Stage 0 status at the end. **Document set:** seven core Phase 1 design documents (audit, reuse matrix, integration architecture, licence report, implementation plan, decisions register, final review) plus this one standalone correction report, which is not a core design document and carries no requirement of its own. Eight files in total.

---

## Correction A - whole-job termination on the timeout path (critical)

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

## Correction B - the Phase 0 statement

The final review said "No Phase 0 file was modified", which A17 contradicts. Every document now uses the same four-part wording:

| Class | What it covers | Rule |
|---|---|---|
| Existing Phase 0 source, tests, application configuration and workflows | every file under `src/sovereign_twin/`, every existing file under `tests/`, `.env.example`, `.github/workflows/*`, `config/` | **byte-identical**; no edit of any kind |
| The two root dependency manifests | `pyproject.toml`, `requirements.txt` | **additive only**: one new `host` optional-dependency group, one appended block; no existing line changes, and nothing added to `[project.dependencies]` |
| The two documentation registers | `docs/dependency-license-register.md`, `docs/integration-register.md` | new rows only |
| New Phase 1 paths | `src/sovereign_twin/host/**`, `migrations/0002_host_session.sql`, `tests/test_host_*.py`, `docs/phase1-windows-host.md` | new files only |

The distinction that matters: **Phase 0 implementation is byte-identical; Phase 0 dependency metadata and documentation registers are extended additively; nothing else existing is touched.**

## Correction C - document count

Three counts were in circulation. The set is now described the same way everywhere:

- **Seven core Phase 1 design documents:** `phase1-final-opensource-audit.md`, `phase1-component-reuse-matrix.md`, `phase1-reuse-integration-architecture.md`, `phase1-reuse-compatibility-license-report.md`, `phase1-revised-implementation-plan.md`, `phase1-decisions.md`, `phase1-revision7-final-review.md` (the reviewed document, revised in place; its name keeps `revision7` because that is the file the owner read).
- **One standalone correction report:** this file. It carries the delta and no requirement of its own.
- **Eight files in total.**

## Correction D - T0 is a measurement, not a success gate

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

## Correction E - one containment and termination test inventory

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

## Consolidation pass - other defects found and fixed in this same revision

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

## Every changed section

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

## What did not change

Architecture A and Python 3.12 (D13, D14), A17 and the four-class boundary, D7 to D12, all thirteen invariants in number and intent, N1 to N5 and the E1/E2/E3 rules, the T5-I/T5-A split, the acyclic graph and its topological order, the five tools, the five pins, the vendoring conditions, and every native evidence requirement. No acceptance criterion was weakened; criterion 14 was made stricter, and criterion 17 is new.

**Implementation remains unauthorized.** No code, dependency, lockfile, CI, Phase 0 implementation or Git change was made in producing this revision.

---

## Stage 0 design status

**Stage 0 design documentation is closed.** The closure criteria the brief sets, and where each is met:

| Criterion | Status | Where |
|---|---|---|
| T0 is explicitly measurement-only and cannot block host implementation | Met | Plan T0 (sequencing rule, non-blocking rule, three capability states), plan criterion 13, review section 16, matrix T0 row, decisions Q1, licence report |
| The process-termination test inventory is consistent across all documents | Met | Plan T5 canonical inventory of eighteen tests; every other list uses those names verbatim, checked mechanically across the eight files |
| No contradictory task dependencies or acceptance conditions remain | Met | Plan section 1 (T0 first by instruction, no edge), plan section 7 (criteria 3, 13, 14, 17), review sections 11 and 16 |
| All approved architectural decisions and scope boundaries are preserved | Met | Architecture A, Python 3.12, bounded reuse, pywinauto as provider, Playwright retained with its Windows 10 limits, the OpenAdapt observer under D8's conditions, pywin32 job objects with whole-job termination, the runtime as sole authority, A17, thirteen invariants, T5-I and T5-A |
| No unrelated new blocker was introduced | Met | Two unrelated leftovers of the Revision 9 pass were found and are recorded as rows 13 and 14 of the consolidation table. Neither is a new finding about the design, neither is implementation-blocking, and both are corrected |

**The three statuses, kept separate.**

| Part | Status |
|---|---|
| **Design readiness** | **Closed.** No design question is open and no document in the set contradicts another |
| **Implementation authorization** | **Unauthorized.** It remains unauthorized until the owner grants it explicitly, in his own words. Nothing in this set is authorization, and this pass does not constitute one |
| **Native evidence** | **Still required.** T2, the two native termination tests, N1 to N5 and T9 produce it on his Windows 10 Pro 22H2 machine, and T0 produces the browser measurement. No document in this set claims any of it |

## Appendix - cross-document consistency checklist

| # | Check | How it was verified | Result |
|---|---|---|---|
| 1 | T0 is described as a measurement, never as a success gate | Every T0 reference in all eight documents read; the one "runs first and passes" phrasing removed | Pass |
| 2 | T0 is sequenced before T1 | Plan section 1 graph note, plan T0 sequencing rule, review section 11 | Pass |
| 3 | A T0 failure blocks no host task | Plan T0 non-blocking rule, criterion 13, review sections 15 and 16, matrix T0 row, decisions Q1, licence report | Pass |
| 4 | Browser automation is classified `operational`, `limited` or `unavailable` | Plan T0 outcome table, matrix T0 row, review section 15 | Pass |
| 5 | No Windows 10 claim without E3 | Plan section 6 gate rule 5, review section 15, licence report section 7 | Pass |
| 6 | Every containment and termination test name in any document is in the canonical inventory | Mechanical comparison of all `test_*` names in the eight files against the eighteen names | Pass |
| 7 | Each of the eleven required areas is owned by a named test | Plan T5 coverage table | Pass |
| 8 | Acceptance criteria name inventory tests only | Criteria 3, 14 and 17 checked against the inventory | Pass |
| 9 | Invariant rows name inventory tests only | Plan rows I2, I7, I8 and review section 10 checked | Pass |
| 10 | No new mechanism, dependency, task or owner decision | Task list, pins and decision register unchanged in this pass | Pass |
| 11 | Architecture A, Python 3.12, A17, thirteen invariants, D7 to D14, N1 to N5, T5-I and T5-A preserved | Read against the previous revision | Pass |
| 12 | No code, dependency, test, CI, configuration or Git change | `git status` and `git rev-parse HEAD` | Pass |

**Implementation remains unauthorized.** No code, dependency, lockfile, CI, Phase 0 implementation or Git change was made in producing this correction.
