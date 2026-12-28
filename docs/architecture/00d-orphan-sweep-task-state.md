# The orphan sweep's task-state half: design note

Separate increment, off the job-object tip. It changes nothing the specialist
approved in the capability-completion design and nothing in the job-object work.

## The gap

The sweep decides whether a session is an orphan from two facts: is its owner
process still running, and is its task still active. The second fact was never
wired. `SessionRegistry` accepted a `task_active` callable and the tool surface
passed `None`, so the sweep treated every live owner as legitimate and a session
whose task had ended stayed open until its process exited. A worker that finishes
a task and keeps running holds a browser nobody will ever use again, and the
sweep is blind to it.

## What "the task has ended" means here

The runtime already answers it: `TaskService.get(task_id)` returns a task whose
`terminal` property is true for `done`, `failed` and `cancelled`. The increment
wires that answer in and nothing else.

The direction of the fallback is the load-bearing decision. A task is treated as
active unless the store says it has ended:

- the task exists and is terminal: **ended**, so a live owner is an orphan;
- the task exists and is not terminal: **active**, so the session is left alone;
- the task is unknown, or the store raises: **active**, because an unanswerable
  store is not evidence that the task ended, and cleaning on that basis would end
  a browser that may still be in use.

So the sweep can only clean on a fact it can show. The cost is that a session
whose task record has been pruned is not swept; its owner's `finally` and the
`atexit` net still close it, and the owner's process exit still makes it an
orphan by the first criterion.

## Where it is wired

`task_state_checker(tasks)` in `browser/tools.py` turns the runtime's task store
into that predicate, `register_browser_tools(task_active=...)` hands it to the
`BrowserSurface`, and the surface hands it to the `SessionRegistry` it builds. The
host entry point passes `task_state_checker(runtime.tasks)`.

The sweep also now runs on its own, not only when someone asks for it: a browser
handler call triggers one at most every 30 seconds, and a failure inside the sweep
never fails the browser call. The first call always sweeps, which is why the
initial timestamp is negative infinity rather than zero: on a machine that booted
a moment ago `monotonic()` can be smaller than the interval, and a session would
have waited for the second call.

## Tests, and what they establish

Unit tests, which run anywhere:

- `test_a_session_whose_task_has_ended_is_cleaned_even_though_its_owner_lives`:
  a live owner, a real recorded browser process, `task_active` false, and the
  sweep ends the browser and removes the record.
- `test_a_session_whose_task_is_active_and_owner_alive_is_left_alone`: the same
  shape with `task_active` true, and nothing is touched.
- `test_an_unanswerable_task_store_is_not_evidence_that_the_task_ended`: a store
  that raises, and the session is left alone.
- `test_task_state_checker_treats_only_a_terminal_task_as_ended`: active,
  terminal and unknown, plus a store that raises.
- `test_a_handler_call_sweeps_before_it_acts`: a dead owner's record is removed by
  the first handler call, without anyone asking for a sweep.

One native test on Windows,
`test_the_sweep_cleans_a_session_whose_task_has_ended_while_its_owner_lives`,
drives the real `TaskService` through `build_runtime`: two tasks, one active and
one `done`, each with a session record owned by this live test process and a real
browser-shaped child process. One sweep, and the active task's browser is
untouched while the finished task's browser is ended.

What these establish: the sweep now cleans a session when the task is provably
over, leaves it alone when the task is active or unknown, and does so through the
runtime's own store rather than a stand-in.

What they do not establish: that a worker dying mid-task is detected any faster
than before. That case is still owner-process death, unchanged, and the task store
is not consulted for it. They also do not establish anything about a task store
shared across machines: the state directory and the store are both local here.

## Implementation and evidence

Branch `orphan-sweep-task-state`, commit `88fd747`, off the job-object tip. This
increment's code is `88fd747` and has not changed since. The branch tip is later:
the record was updated on it (the owner's Windows 10 run, and the statements that
run made out of date), the native suite's own header was corrected in `0d19503`,
and `9360e9c` adds the restricted-port fix in the controlled form site, which is
browser test support rather than this increment's code.

CI on `88fd747`, both green on the first run:

- Windows Host Agent `52238374559`: **success**, every step.
  - Host unit and adapter tests: `568 passed, 3 skipped, 36 deselected in 62.26s`
  - Native suite: `32 passed, 4 skipped in 23.31s`, including
    `PASSED test_the_sweep_cleans_a_session_whose_task_has_ended_while_its_owner_lives`
  - Host capability: `32 native tests executed and passed, 4 skipped`
- Phase 0 on Windows `52238376626`: **success**, `568 passed, 39 skipped in 71.41s`.

Later tips on this branch carry the record and the form-site fix rather than this
increment's code, and each was run: `e5367dd` (Windows Host Agent `52347778123`,
Phase 0 on Windows `52347781208`), `6f6f5ca` (`52348525990`, `52348529147`) and
`0d19503` (`52352860866`, `52352863821`), all **success**.

The current tip is `9360e9c55efb820b1a68ac971376e99141fb4ac5`, which adds the
restricted-port fix in the controlled form site and its five pinning tests (see
`docs/capability-completion-report.md`). Its runs are Windows Host Agent
`52357592693` (`573 passed, 3 skipped, 36 deselected`; native `32 passed, 4
skipped`) and Phase 0 on Windows `52357596196` (`573 passed, 39 skipped`), both
**success**.

On the owner's machine at `9360e9c`, the sweep's own test,
`test_the_sweep_cleans_a_session_whose_task_has_ended_while_its_owner_lives`, ran
in the 32-test native suite (`32 passed, 4 skipped`). That is the task-state half
measured on his Windows 10 build, not only on the runner.

One defect was caught by a unit test before CI: the sweep's "first call always
sweeps" rule used a zero timestamp, and on a machine that booted less than the
interval ago `monotonic()` is smaller than that, so the first call skipped. It is
now negative infinity.
