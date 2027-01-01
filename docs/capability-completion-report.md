# Capability completion: implementation record

**This is the entry point.** If only one document is read, read this one: it
states what was built, what was measured, and what is not proven. The rest, in
reading order:

1. `docs/capability-completion-audit.md` - the audit the work came from, at
   `bf3b56e`, read-only.
2. `docs/architecture/00b-capability-completion-design.md` - the approved design,
   with the correction rounds folded in.
3. `docs/architecture/00c-launch-job-objects.md` - the separate job-object
   increment.
4. `docs/architecture/00d-orphan-sweep-task-state.md` - the separate orphan-sweep
   increment.

Updated 1 January with the browser surface in the runtime: the six browser
tools are registered by `build_runtime`, so every entry point gets them, and
`browser.screenshot` was added because the screenshot an end-to-end browser run
needs is of the page a session holds, which `browser.extract` cannot reach. The
capability-coverage test is now the exit criterion for a phase: a capability that
is built but not registered, not in the planner catalogue, or not policy-evaluable
fails the suite. Because the host entry point no longer registers the browser
tools, the host workflow's tool check now asserts its own six tools and that the
six browser tools come from the runtime instead; that one line changed with the
code it follows.

Updated 1 January again with the Windows host tools in the runtime: `build_runtime`
registers them on Windows when the owner has enabled the host, and on any other
platform they are absent. The Phase 1 boundary the earlier documents drew, where the
host entry point was the only place they were wired, has moved deliberately: same
registry, same policy engine, same approvals, same ledger, and the classifier is
installed by `build_runtime` with the tools rather than after them. The coverage test
asserts both directions, and the host entry point now reuses what the runtime
registered.

Updated 28 December with the owner-machine acceptance run at the tip of the stack,
`9360e9c55efb820b1a68ac971376e99141fb4ac5`: see "The owner-machine acceptance
run" and "The form site bound a port the browser refuses" below.

Design: `docs/architecture/00b-capability-completion-design.md` (approved).
Code commit: `2a8ab06c26f1cedac0dfe41320acf009758ed6b9` on branch `capability-completion`.

Phase 1's documents, evidence tables and acceptance records were not modified when
this work landed, and no Phase 1 scenario was re-run. **Corrected 1 January:** the
host tests `tests/test_host_cli.py`, `tests/test_host_native.py` and
`tests/test_host_policy.py` were changed later, at `ea1e963`, because the runtime
began registering the host tools and those tests registered them a second time. No
Phase 1 scenario was re-run for that either. The four owner scenarios
stay attributed to `4f37150` and the 29 automated native scenarios to `b2eb30b`.

## What was built

| Area | Files | What it does |
|---|---|---|
| Validated process trees | `src/sovereign_twin/processes.py` (558) | identity (pid, exact creation time, image), one validated snapshot of the eligible tree, deepest-first termination with the launched process last, per-signal revalidation, receipts |
| Process tool | `src/sovereign_twin/host/process_registry.py` (165), `host/windows_tools.py` | `host.windows_process` `inspect`/`terminate` by reference, task binding, launch recording |
| Window state | `host/windows_backend.py`, `host/windows_tools.py` | `minimize`, `maximize`, `restore`, each verified by reading the state back from the window |
| Browser sessions and claims | `src/sovereign_twin/browser/sessions.py` (698) | state machine, bounds, ownership, atomic claim publication by hard link, OS lock as the election, orphan sweep |
| Form submission | `src/sovereign_twin/browser/submission.py` (452) | per-submission nonce, route-bound fetch path, MutationObserver armed before the submit, evidence rules, receipt |
| Page actions, tabs, downloads | `browser/actions.py` (115), `browser/downloads.py` (113) | actions with read-back, tabs, download integrity |
| Tool surface | `browser/tools.py` (487) | `browser.session`, `browser.act`, `browser.forms_submit`, `browser.tabs`, `browser.download`, `browser.screenshot` |
| Test site | `src/sovereign_twin/acceptance/form_site.py` (235) | a loopback site whose pages misbehave on purpose: background polling, a timer mutation, a pre-fired request, a second request to the submission endpoint |
| Native verification | `scripts/verify_windows_session_claims.py` (241) | one command that checks the lock and hard-link behaviour on the owner's machine |

Registration: `build_runtime` registers everything, including the browser surface
and, on Windows with the host enabled, the host tools. The host entry point
(`python -m sovereign_twin.host`) is a command surface over that runtime: it reuses
what the runtime registered and registers the host tools itself only for a runtime
that did not. The Phase 0 tool surface keeps its own five tools as tools, but the
registry is no longer pinned to them, and that is deliberate: see the dated note at
the top.

Two pinned invariants changed deliberately, as the design said they would:
`HOST_TOOLS` grows from five to six (with `tests/test_host_invariants.py` asserting
six) while `EXEMPT_TOOLS` stays exactly the two read tools, and the backend's
action vocabulary grows from eight to eleven.

## Tests

New test files and what each one actually exercises:

| File | Tests | Basis |
|---|---|---|
| `tests/test_process_tree.py` | 12 | real child processes, real psutil identities; identity, ancestry and exclusion cases are produced by editing the record the way the OS would |
| `tests/test_host_process_tool.py` | 10 | the tool surface: references, task binding, receipts, approval classification |
| `tests/test_browser_sessions.py` | 24 | real files, real locks, real child processes; concurrency is two processes, not two threads |
| `tests/test_browser_submission.py` | 18 | 10 evidence-rule tests without a browser, 8 against a real Chromium and the loopback site |
| `tests/test_browser_tools.py` | 8 | real Chromium: session lifecycle, act, tabs, download, submit through the tool |
| `tests/test_browser_downloads.py` | 11 | sanitisation, containment, completion, size and hash checks |
| `tests/test_form_site_ports.py` | 5 | a stand-in server for the port sequence and one real bind; a port on Chromium's restricted list is refused and rebound |

Full suite in this environment at the time of writing (Linux, Python 3.10.12,
Chromium installed locally for the browser tests): **555 passed, 33 skipped, 2
failed**. The CI counts later in this record are the current ones; this line
records the authoring environment and is kept because it names the two failures. The two
failures are `tests/test_mcp_gateway.py`, and they fail identically on `bf3b56e`
with the changes stashed: they need the `mcp` server to report ready, which this
sandbox does not provide. They are not related to this work.

What the negative cases prove, and how:

- **A background poll cannot make a failing submission pass.** A page polls every
  200 ms and displays the poll's `"Saved"` message while its own form post returns
  500. The submission is reported unverified with the 500 named. The positive
  control on the same page shape passes.
- **The nonce never reaches another request.** After a run with polling active,
  every `/api/poll` request reached the server with no `x-instinct-submit` header
  and the submission's request carried the nonce. This is the failure the fourth
  design revision had, asserted directly.
- **A second request to the same endpoint is a refusal.** The page fires an extra
  request to the submission endpoint from a capture-phase submit listener; the
  result is unverified with the match count, never a pass.
- **A DOM change caused immediately by the response is captured.** The page
  inserts the success node synchronously in the task that receives the response;
  the observer record is above the boundary and the submission passes.
- **A reused pid is not signalled.** A recorded process whose pid now carries a
  different creation time is reported `exited_naturally` and the holder of the
  number is left alone. A changed image is `identity_changed` and a changed
  parent is `ancestry_changed`; neither is signalled.
- **A TTL never takes a claim from a live claimant.** A holder with `ttl_seconds=0`
  is reported `claim_overdue` and the competitor defers.
- **A partially written claim is deferred while its writer lives** and recovered
  once the writer is dead, in both the test suite and the native script.

## The first Windows run, and what it found

The first CI run on the branch (`52187986236` Phase 0 on Windows, `52187988106`
Windows Host Agent) failed on nine tests, all in `tests/test_browser_sessions.py`,
with `PermissionError: [WinError 32] The process cannot access the file because it
is being used by another process` against a `*.claim.tmp.*` name.

The cause was real and Windows-specific: `acquire` published the claim by hard
link and then unlinked the temp name while still holding the descriptor, and the
descriptor is what holds the lock. POSIX allows unlinking an open file; Windows
does not. The fix is ordering and lifetime: the temp name stays until the claim
is released, and release runs unlock, close, unlink, so the claim name is removed
after the handle is gone. The sweep's stale-temp pass now skips temps whose claim
still exists, so a live claim's temp is never treated as abandoned.

This is the failure a Linux-only run cannot produce, and it is why the Windows job
matters more than a local green suite. The nine tests are the nine that use the
claim protocol; the other 545 tests passed on that runner, including the browser
integration tests against a real Chromium.

The second run on `132202e` (`52189678299`, `52189680284`) left one failure, and
the third on `075eed4` (`52191189894`, `52191191546`) left the same one, because
the first fix was incomplete:
`test_a_partially_written_claim_is_deferred_while_its_writer_lives` raised
`PermissionError: [Errno 13] Permission denied` writing garbage into a claim that
another process had locked. That is the test being wrong, not the product: on
Windows the byte-range lock refuses the write, so the record cannot be corrupted
while its writer lives, which is a stronger guarantee than the test assumed. The
test now records the refusal and asserts the same thing either way, that the claim
is deferred while the writer lives and recoverable once it is dead.

That third run also exposed a second product-side hole behind the same test: the
corrupting write truncated the claim to zero bytes before the locked range refused
the write, and an empty claim cannot be locked on Windows (a byte range beyond the
end of the file does not exist). `recover` now takes the lock before touching the
file at all, treats a claim it cannot even open as `deferred`, and appends one byte
only after it holds the lock, so a truncated claim is lockable and therefore
recoverable instead of stuck. A worker that cannot open a claim also defers rather
than raising.

## The fourth run: Phase 0 on Windows is green

`52192912316` (Phase 0 on Windows, `2a95bde`): **success, 554 passed, 36 skipped**.
That is the whole suite on `windows-2022`, including every new browser test against
a real Chromium and every process-tree and claim test against real processes and
real Windows locks. https://github.com/eazab204-crypto/sovereign-twin-2/actions/runs/52192912316

`52192914413` (Windows Host Agent, `2a95bde`) reported failure at the time, and
not because of a test. **Superseded:** the assertion below was replaced in
`c722ff0` and that job is now green; see "The Windows Host Agent job is green"
further down. The paragraph is kept because it records what the runner found and
why the check was wrong, not because it describes the current state. Its unit step passed, and the job then fails on its own
hard-coded check in `.github/workflows/windows-host.yml:62`:

```
python -c "import json;d=json.load(open('host-tools.json'));assert len(d['registered'])==5, d;print(d['registered'])"
```

`registered` was then 11: the six host tools (the approved addition of
`host.windows_process`) plus the five browser tools the host entry point
registered. The assertion encoded the pre-capability count, so it was out of date
by the owner's own approval, and the job could not go green until it was updated.
**Superseded at `066a2c7` and `1c84bf5`:** the check now asserts the six host tools
exactly, and the six browser tools come from the runtime instead of from the host
entry point, so the number the workflow expects is six. The paragraph above is kept
as the record of why the assertion was out of date at the time.

Linux acceptance on the final commit `71e23a1` (`52194586178`): **success, 557
passed, 33 skipped**.
https://github.com/eazab204-crypto/sovereign-twin-2/actions/runs/52194586178

## The Windows Host Agent job is green

With the workflow's tool check naming the eleven registered tools (`c722ff0`,
`.github/workflows/windows-host.yml` only; the list is six host tools since
`066a2c7`), run `52226626885` on `c722ff0`
completed **success**, every step:

| Step | Result |
|---|---|
| Host unit and adapter tests on Windows | `554 passed, 3 skipped, 33 deselected in 65.59s` |
| The host tools register on Windows | the eleven names, in order |
| Native suite (real UIA, real input, real kills) | `29 passed, 4 skipped in 24.48s` |
| Host capability | success, receipt `29 native tests executed and passed, 4 skipped`, 0 failures, 0 errors |

https://github.com/eazab204-crypto/sovereign-twin-2/actions/runs/52226626885

That native suite is `tests/test_host_native.py` on the runner. It is not the
Phase 1 owner evidence: the four owner scenarios stay at `4f37150` and the 29
automated native scenarios of Phase 1 stay at `b2eb30b`.

## What is not proven here

Stated plainly, because the difference matters:

1. **The Windows lock and hard-link behaviour was, when this record was first
   written, measured on `windows-2022` only.** It has since been measured on the
   owner's Windows 10 build as well; see "The owner's Windows 10 run" below. What
   that run does not cover is a filesystem other than his own, and a Windows build
   other than 10.
2. **The "task is no longer active" half of the orphan test was not wired at the
   time of writing.** It is wired by the separate `orphan-sweep-task-state`
   increment (commit `88fd747`): the sweep now asks the runtime's task store, and
   an unknown task or an unanswerable store counts as active rather than ended.
   The residual limit is that the store and the state directory are both local.
   Wiring it means reading the runtime's task state, which this change did not do.
3. **The concurrency tests use real processes for the claim protocol** but the
   two-worker race is started by the test, not by two independent sweeps of a live
   system. What that proves is the election, not the scheduling around it.
4. **The form-post path's nonce check depends on Playwright exposing the post
   body.** Where `post_data` is unavailable the correlation rests on the accepted
   event being a main-frame document navigation to the form's own action URL, and
   the receipt says so. The fetch path does not have that dependency.
5. **Known limits carried from the design:** reparented descendants are out of
   reach without a per-launch job object; `atexit` cannot run on `SIGKILL`; a
   cross-origin fetch endpoint and a form that targets an iframe or a new window
   are reported unverified rather than submitted.
6. **The four Phase 1 owner scenarios were not re-run.** They need a person at the
   keyboard, they are skipped by their own gate, and they stay attributed to
   `4f37150`. The owner-machine run below reports them as skipped, not passed.
7. **No descendant has been made to attempt a breakaway from its job.** The limits
   carry no breakaway flag and a real launch's job reports `breakaway_bits == 0`,
   and the OS refuses `CREATE_BREAKAWAY_FROM_JOB` without that flag, but no test
   attempts the escape. The cleanup path when an assignment fails is proven
   against a fake controller in `tests/test_launch_job.py`: that is our own
   ordering, not a Windows behaviour.
8. **The keypress failure seen once on the owner's machine is not explained with
   certainty.** It is recorded below with its evidence. The cause offered is a
   hypothesis about focus between two steps, and no test hook was added to prove
   it.

## The owner's Windows 10 run

On 28 December, on his own laptop, on branch `orphan-sweep-task-state` at
`ce4221f`, with system Python 3.12.10 and psutil present, he ran
`python scripts/verify_windows_session_claims.py` and reported:

- all eight checks `[PASS]`, final JSON `"ok": true`;
- `lock_mechanism: msvcrt.locking`, so the Windows lock is the one the protocol
  actually uses there;
- the dead-holder recovery worked: the lock was released by the OS when the
  holder was killed, and the next attempt recovered the claim;
- the corrupting write to a locked claim was refused with `PermissionError`,
  which is Windows protecting the record more strongly than POSIX does;
- the two-worker race produced exactly one winner;
- the TTL check deferred the competitor, so a live claimant kept its claim.

That closes the gap this record opened: the claim protocol is measured on his
Windows 10 build, not only on the runner. It is his run, recorded as he reported
it; the output itself lives in his terminal, not in this repository.

## Native verification on the owner's machine

One command, in a checkout of this branch:

```
python scripts/verify_windows_session_claims.py
```

It prints one `[PASS]` or `[FAIL]` line per check with the observation beside it,
then a JSON summary, and exits 0 only when every check passed (2 if it is not run
on Windows, 1 on failure). It works in a temporary directory and touches no real
browser session.

What it checks, and what the output proves:

1. `hard-link publication is atomic and exclusive`: the published name holds the
   complete record, and a second link to the same name fails with
   `FileExistsError`. This is the atomicity the claim protocol depends on.
2. `an exclusive lock is exclusive across processes`: a child process holds a
   claim, the parent's attempt is `deferred`. This is `msvcrt.locking` behaving
   as the election on this Windows build.
3. `the lock is released when its holder dies`: after the holder is terminated,
   the next attempt is `recovered`. This is the OS releasing the lock, which is
   what makes "demonstrably dead" a fact rather than an inference.
4. `a garbage claim with no holder is recovered as indeterminate`, and
   `a garbage claim is deferred while its writer lives`: malformed content never
   authorizes anything, and never blocks recovery after death.
5. `two workers racing for one dead claim produce exactly one winner`: the status
   list shows one `recovered` and one `deferred`.
6. `a TTL never takes a claim from a live claimant`: the competitor is
   `claim_overdue`, not a winner.

The script also accepts `--allow-non-windows` so the same logic can be exercised
elsewhere; on Linux it reports every check passing with `fcntl.flock`. That run
is evidence about the logic, not about Windows.

## The form site bound a port the browser refuses

Found by the owner-machine browser run, fixed in `9360e9c`.

At `0d19503` the run reported `10 failed, 17 passed, 37 errors`. The 37 errors
were a stale pytest basetemp with inherited ACLs (`PermissionError` on
`AppData\Local\Temp\pytest-of-tech plaza`), resolved by `--basetemp` and not a
code issue. The 10 failures were all in `tests/test_browser_submission.py` and all
`playwright._impl._errors.Error: Page.goto: net::ERR_UNSAFE_PORT at
http://127.0.0.1:1723/`.

The cause was the environment, and it could only appear on a machine whose port
range allows it:

- `src/sovereign_twin/acceptance/form_site.py` bound port `0`, so the port was the
  operating system's choice. Before the fix the string `1723` appeared nowhere in
  the repository.
- 1723 is PPTP and is on Chromium's restricted list, which Chromium enforces on
  every platform before any request is made.
- The Linux runner's ephemeral range is 32768 to 60999, and the Windows runner's
  default dynamic range is 49152 to 65535, so neither can produce 1723. His laptop
  handed it out for a free bind.
- The suite launches Chromium with no arguments (`browser/playwright_engine.py`),
  and `--explicitly-allowed-ports` appears nowhere in the repository, so the
  refusal applied as intended.

The tests were right to fail: they stopped at the first navigation instead of
reporting a submission that never happened on a page the browser would not open.

The fix is confined to the controlled site. `FormSite` now closes a port on
Chromium's restricted list and asks for another, stopping with a sentence after 32
attempts rather than hanging. **The browser launcher was not touched and no launch
argument was added**, so Chromium's refusal still applies to every session the
runtime opens.

`tests/test_form_site_ports.py` pins it with five tests, all passing on his
machine and on both CI jobs at `9360e9c`, where the count rose from 568 to 573:

- `test_a_restricted_port_is_closed_and_another_one_asked_for`
- `test_every_restricted_port_in_a_row_is_skipped`
- `test_a_machine_that_only_offers_restricted_ports_fails_with_a_sentence`
- `test_the_restricted_set_names_the_ports_chromium_refuses`
- `test_a_real_bind_never_lands_on_a_restricted_port`

## The owner-machine acceptance run

Run on his Windows 10 Pro 22H2 laptop, system Python 3.12.10, in a normal
(non-elevated) PowerShell window, on branch `orphan-sweep-task-state` at
`9360e9c55efb820b1a68ac971376e99141fb4ac5`. These are his results, recorded as he
reported them; the CI numbers elsewhere in this record were read from the job logs.

| Command | Result |
|---|---|
| `python -m pytest tests/test_host_native.py -q --run-native -rA --junitxml=native.xml --basetemp=...` | `32 passed, 4 skipped`, exit 0, 36 collected |
| `python -m sovereign_twin.host.acceptance --junit native.xml --out host-acceptance.json --commit 9360e9c... --claim-owner-machine` | `PASS`, `claim: owner_machine`, executed 32, skipped 4, failures 0, errors 0, tests 36, `host_integrity: medium`, `establishes_integrity_boundary: true` |
| `python -m pytest tests/test_launch_job.py -q` | `9 passed` |
| `python -m pytest tests/test_browser.py tests/test_browser_tools.py tests/test_browser_sessions.py tests/test_browser_submission.py tests/test_browser_downloads.py -q` | `64 passed` |

The four skipped native tests are the ones that need a person at the keyboard:
`test_win32_reports_real_input`, `test_win32_detects_lock_and_unlock`,
`test_win32_does_not_treat_video_or_reading_as_input` and
`test_an_elevated_target_is_refused_natively`. They were not enabled and are not
claimed.

What this closes: the native suite now has owner-machine results on Windows 10 for
the whole stack, including the two job-object tests
(`test_a_launch_job_still_lists_a_child_whose_parent_exited` and
`test_the_backend_records_a_job_for_a_launched_app`) and the orphan sweep's
task-state test (`test_the_sweep_cleans_a_session_whose_task_has_ended_while_its_owner_lives`),
and the browser capability workflows have run on his machine as well as the runner.

What it does not close: the four scenarios above, a measured breakaway attempt,
the assignment-failure cleanup path, any Windows build other than 10 Pro 22H2 and
`windows-2022`, any filesystem other than his own, and anything about third-party
sites.

## The keypress failure, recorded

The first full native run on his machine, at `0d19503`, was `1 failed, 31 passed,
4 skipped`. The failure was `test_keypress_sends_a_shortcut_the_application_obeys`:
the application reported `pressed:abcX` where the test expects `pressed:X`, so the
character reached the field and the Ctrl+A selected nothing.

The evidence gathered afterwards:

- alone, with `-k keypress`, it passed in 4.26 s;
- it passed in the full suite on the two subsequent runs, including the final one
  at `9360e9c` (`32 passed, 4 skipped`);
- it has 29 prior green CI executions. The `native.xml` artifact of every
  `windows-host` run that produced one was read, 36 runs. The only other non-pass
  was a setup **error** at `fcff708` (`52028101031`), "the test application did not
  open a window within 20 s", an app-start defect fixed in `7846260`. One run
  (`52192914413`) never executed the native step and five produced no artifact.

The cause is a hypothesis and is labelled as one: the test sends `^a` and then `X`
as two steps, and the backend sends each with pywinauto's `type_keys`, which sets
the foreground window first. If another window takes the foreground between the
two steps, the edit loses and regains activation and the selection collapses to
the caret at the end, so the character appends. That fits every observation,
including why it passes on a quiet runner and alone. It is not proven; proving it
needs a failing run captured with focus diagnostics.

The test itself is sound: a shortcut that never arrives leaves the old text in
place, so it separates "the keys arrived" from "the call returned success". Its
fragility is that it depends on a selection surviving between two calls that each
re-assert focus.

## Owner-machine evidence, 1 January 2027

On his own Windows 10 laptop, at `788053b`, one host tool was exercised through the
runtime path. `build_runtime` registered the six host tools (`host tools: 6`), then
`host.windows_list_windows` ran through the registry, the policy engine, the
executor and the ledger: the operation came back `committed` with `verified: True`,
the tool returned `count: 16` windows (PowerShell, WhatsApp, Edge on a lecture,
Chrome on this repository, Photos and Settings among them), and `ledger.verify()`
returned ok.

The call is read-only: it lists windows, sends no input, clicks nothing, types
nothing and launches nothing, and the run wrote only under `%TEMP%`.

What this is, exactly: **one host tool, executed once, on one machine, through the
runtime path.** It is owner-machine evidence (E3) for the registration and for the
call path that reaches it. It is not evidence that all six host tools work on his
machine, and it does not replace the native suite's evidence for the four owner
scenarios or for the integrity boundary.
