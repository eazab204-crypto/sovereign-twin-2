# Per-launch job objects: design note

Status: design only, separate increment. It is not part of the approved
capability-completion work, and it does not change anything the specialist
approved there. Its own branch, its own tests, its own evidence.

The gap it closes, stated exactly: `processes.snapshot_tree` finds a launched
tree by walking live parent links, so a grandchild whose parent exits re-parents
and drops out of the tree. It is then reported as excluded and left running. The
job object makes the tree a property of the OS rather than of the parent links.

## What changes in the launch path

Today: `PywinautoBackend.launch` runs `subprocess.Popen(command, close_fds=True)`
in the host process and then polls for a window owned by that pid. The launched
process is a child of the host process and is contained by nothing.

After: the same function, with one extra step, and a different spawn primitive on
Windows only.

1. Create an unnamed, non-inheritable job object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`
   and no breakaway flag. This is the same limit set `host/windows_jobs.py`
   already uses for the worker's own job, and it is reused rather than
   re-derived.
2. Create the process **suspended**: `win32process.CreateProcess` with
   `CREATE_SUSPENDED` and `bInheritHandles=False`. pywin32 is already a host
   dependency; this replaces `subprocess.Popen` on Windows only, because `Popen`
   does not expose the thread handle `ResumeThread` needs.
3. `AssignProcessToJobObject(job, hProcess)` while the process is still
   suspended. Nothing of the application has run yet, so it cannot have spawned
   anything.
4. Record the process identity at this point, then `ResumeThread(hThread)`.
5. The existing window poll continues unchanged; exit detection moves from
   `Popen.poll()` to `WaitForSingleObject(hProcess, 0)` and `GetExitCodeProcess`.

On a platform without pywin32 the function keeps today's `subprocess.Popen` path
and no job exists, which is what the Linux suite exercises.

## How the tree stays enumerable after a re-parent

The job is the record of membership. `QueryInformationJobObject` with
`JobObjectBasicProcessIdList` returns the pids the OS still considers members,
and neither kind of parent loss removes a process from a job: the parent link is a
scheduling fact, job membership is a containment fact.

The two platforms lose the parent differently, and the job covers both. On POSIX
the child is re-parented to init. On Windows there is no re-parenting at all: the
child keeps the dead parent's pid as its parent id, so the parent chain now points
at a pid that does not exist, and the walk in `snapshot_tree` cannot reach the
root. Either way the node is excluded today, and either way the job still lists
it.

Termination keeps its current shape and gains a backstop:

1. the validated snapshot and deepest-first walk stay exactly as approved,
   including per-node identity and ancestry revalidation;
2. then the job is terminated with `TerminateJobObject` and closed. That ends any
   member the parent-chain walk could not justify, including a re-parented
   grandchild, and `KILL_ON_JOB_CLOSE` covers the case where the close happens
   without an explicit terminate.

A pid from the job list is not an identity. It is used only to *report* what the
job still contains; every signal still goes through the identity revalidation,
and the bulk job termination is a containment operation on our own job, not a
signal to a pid we guessed at.

## Breakaway, and why a child cannot leave

Neither `JOB_OBJECT_LIMIT_BREAKAWAY_OK` nor `JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK`
is set. Without them a child that asks for `CREATE_BREAKAWAY_FROM_JOB` is refused
by the OS with `ERROR_ACCESS_DENIED`, and a process cannot remove itself from a
job it is already in. The two flags are named constants in `windows_jobs.py`
today, and the new module asserts they are absent from its limit set.

## Interaction with the host worker's own containment

The worker has its own job (`windows_jobs.PywinautoJobController`), created at
guard start, assigned from the `CreateProcess` handle, closed after a verified
termination. A launched application is started by the host process, not by the
worker, so today it is in no job at all.

If the host process is itself inside a job (CI runners are, and so is anything
started by a service wrapper), the child is automatically a member of that outer
job as well, and assignment to the per-launch job makes it a member of both.
Nested jobs are supported from Windows 8 onward, so on Windows 10 and on the
`windows-2022` runner this is a nested assignment, not a second containment
scheme. The outer job's limits still apply; the new job adds none of its own
beyond `KILL_ON_JOB_CLOSE`.

## Failure modes, and what happens when assignment fails after the process exists

| Failure | What happens |
|---|---|
| `CreateJobObject` fails | the launch is refused before any process exists; the tool returns a typed refusal naming the Win32 error |
| `CreateProcess` fails | unchanged: the existing launch refusal path |
| `AssignProcessToJobObject` fails (nested jobs unsupported, access denied, handle problem) | the process is still suspended. It is terminated with `TerminateProcess`, waited on, and the job is closed. The launch is reported as failed, naming the Win32 error and the pid, and no window is returned. Nothing half-contained is ever left running |
| `ResumeThread` fails | the same: terminate, wait, close, report failure |
| the job handle is lost or leaked | the job lives as long as its handle. It is closed in the terminate path and in an `atexit` net, and `KILL_ON_JOB_CLOSE` means a leaked handle keeps the tree alive, which is the safe direction for a leak but the reason the close path is explicit |
| a member exits before termination | `TerminateJobObject` is a no-op for it; the receipt already records `exited_naturally` per node |
| a member is a pid that was reused | it cannot be: the pid list is read from our own job, and every signal is still identity-validated |
| the launched process exits and leaves a child | the child is still a job member, so `job.terminate()` ends it; this is the exact case the parent-chain walk misses, on both platforms |

The one honest cost: with `CREATE_SUSPENDED` plus assignment, launch latency grows
by two syscalls, and the process's first instruction runs slightly later than it
does today. Nothing observable changes for the window poll, which starts after
resume.

## What this does not do

No change to the approved capability-completion design, no change to the policy
ladder, no new dependency (pywin32 is already the host extra), no new tool, no
change to the Phase 1 acceptance evidence. The Phase 1 record keeps its 29
automated native scenarios at `b2eb30b`; the native suite on this branch gains one
scenario for the re-parent case, and that scenario is this increment's evidence
with its own commit.

## Why this can be done inside the current launch path

It does not need a new tool, a new process, or a second containment authority. It
replaces one spawn call on one platform, adds one assignment step, and reuses the
job-object pattern the host already trusts for its worker. The Linux path and the
existing launch contract (return the window owned by the pid, refuse on timeout)
are unchanged.

## Implementation and evidence

Branch `launch-job-objects`, off the capability-completion tip. The
capability-completion branch and its evidence are untouched.

| Commit | What it did |
|---|---|
| `d0a91f9` | the increment: `host/launch_job.py`, the contained branch in `PywinautoBackend.launch`, the job on the process record, `terminate` ending the job after the validated walk |
| `4d638d9` | the three window-poll tests opt out of containment with `contain_launches=False`, because a contained launch starts a real process by design; the availability check asserts the platform's truth |
| `c21834e` | the timeout test opts out as well (it stands in a different class for `subprocess.Popen`) |
| `10ce8d4` | `QueryInformationJobObject` returns a tuple for `JobObjectBasicProcessIdList`, not a dict; the pid reader handles the dict, `(count, pids)` and flat shapes and drops the leading count |

Branch-head runs at the tip `c7de7bf`: Windows Host Agent `52243932374` and Phase
0 on Windows `52243934735`, both **success**.

CI on `10ce8d4`:

- Windows Host Agent `52236092852`: **success**, every step.
  - Host unit and adapter tests: `563 passed, 3 skipped, 35 deselected in 62.01s`
  - Native suite: `31 passed, 4 skipped in 24.50s`, including
    `PASSED test_a_launch_job_still_lists_a_child_whose_parent_exited` and
    `PASSED test_the_backend_records_a_job_for_a_launched_app`
  - Host capability: `31 native tests executed and passed, 4 skipped`
- Phase 0 on Windows `52236095131`: **success**.

What the two native tests establish on a real Windows machine: a launched process
that spawns a child and exits leaves that child listed in the job and reachable by
`job.terminate()`, which ends it; and the backend's own launch path returns a job
whose pid list contains the launched pid, with no breakaway bits in its limits.

On the owner's machine, 28 December: both native tests above ran there as part of
the 32-test native suite at `9360e9c55efb820b1a68ac971376e99141fb4ac5` (`32 passed,
4 skipped`), and `tests/test_launch_job.py` was `9 passed` on the same laptop. So
the containment, the surviving child and the termination are measured on his
Windows 10 build, not only on the runner.

What they do not establish, stated the same way: that a child cannot escape by
other means. The limit set has no breakaway flag and the OS refuses
`CREATE_BREAKAWAY_FROM_JOB` without one, but no test makes a descendant attempt
the escape, so that remains an assertion about the limit bits rather than a
measured attempt on any machine. The cleanup path when an assignment fails is
proven against a fake controller in `tests/test_launch_job.py`: our own ordering,
not a Windows behaviour.

There is still no single-command Windows 10 check for job objects of its own, the
way `scripts/verify_windows_session_claims.py` exists for the claim protocol. The
coverage is the native suite's two tests plus the unit file, both run on his
machine.
