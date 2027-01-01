# Capability completion: design (approved)

Status: approved by the owner, with the three correction rounds recorded below
folded in. This document is the design the implementation follows; the
implementation record is `docs/capability-completion-report.md`.

Scope, stated first because it governs how a failure is read. Phase 1 is closed
on the evidence it was closed on: the 29 automated native scenarios at
`b2eb30b`, the four owner scenarios at `4f37150`, E2 in CI, and the release gate
that accepted `bf3b56e`. Nothing below reclassifies, re-runs or reinterprets any
of that. The capabilities here are ones the accepted Phase 1 scope never
claimed, and they get their own acceptance.

Three corrections shaped the final design:

1. termination is snapshot-validate-then-execute, deepest-first, with the
   launched process last, and each node revalidated immediately before its own
   signal;
2. form submission correlation is request-specific: a per-submission nonce in the
   form post, or a route bound to the exact endpoint, with no page-wide header
   anywhere;
3. session cleanup is claimed atomically by one worker, decided by an OS lock and
   process identity, never by elapsed time.

## Registered surface

The implementation registers these tool names. The host entry point
(`python -m sovereign_twin.host`) registers the host tools plus the browser
tools, so the Phase 0 registry keeps exactly the tools it had.

| Tool | What it is |
|---|---|
| `host.windows_process` | `inspect` / `terminate` one launched process by reference; the schema accepts no pid, name or path |
| `host.windows_act` | the eight original actions plus `minimize`, `maximize`, `restore`, each verified by reading the window state back |
| `browser.session` | `open` / `close` / `list` / `sweep` the bounded handles |
| `browser.act` | `click`, `fill`, `select`, `press`, `scroll` |
| `browser.forms_submit` | submit a form and return the correlation receipt |
| `browser.tabs` | `open` / `list` / `switch` / `close` |
| `browser.download` | download a file and verify it before it becomes evidence |
| `browser.screenshot` | capture the page a session is driving as an artifact with its digest (added at `8fe4926`, after the design) |

## What the corrections changed

1. **Per-signal identity revalidation, with three distinct outcomes.** Every signal is now preceded by a full revalidation of the recorded node: pid, exact `create_time`, `os.path.normcase(exe())` against the recorded executable path, and live ancestry against the approved snapshot. The result and the receipt now separate three states that revision 3 merged: `exited_naturally` (our process is gone, either the pid is absent or the pid now carries a different creation time), `identity_changed` (same pid and same creation time, but the executable path no longer matches, so the process is not the one we launched), and `ancestry_changed` (same identity, but the live parent no longer matches the snapshot, so its place in the tree is no longer established). Only `exited_naturally` counts as satisfied. `identity_changed`, `ancestry_changed` and `identity_unverified` are never signalled. Descendant-first order, the 32 node cap and fail-closed behaviour are unchanged.

2. **Request-specific nonce delivery, page-level headers removed.** `page.set_extra_http_headers` is deleted from the design. It is page-wide, so it would have stamped the nonce on background polling and on every other request the page made, and a poll response could then have satisfied the predicate. The nonce is now delivered per submission path and never globally: for an HTML form post it is a hidden input inside the submitted form element, so only that form's serialisation carries it; for a fetch/XHR post it is added by a `page.route` handler scoped to the resolved submission endpoint and method, so no other request is matched and no other request is touched. Each path also has an explicit ambiguity rule: zero matching requests, or more than one, is reported `unverified`, never a pass. Submission paths that cannot establish request-specific correlation are enumerated and reported `unverified`. The MutationObserver is now armed before the submit on both paths, with the boundary marked inside the page rather than read after a round trip, so a DOM change caused immediately by the correlated response is captured.

3. **Atomic per-session cleanup claim.** Each session now has a claim file created with `os.open(..., O_CREAT | O_EXCL)`, which is atomic create-if-absent on Linux and Windows. Exactly one worker holds the claim for a session, and only the claim holder may terminate or unlink it. A competitor that finds a live claim records `deferred` and moves on, so sessions are still cleaned in parallel and different workers never fight over the same one. A claim whose claimant is dead, or whose TTL has passed, is recovered by an atomic `os.rename` election in which exactly one competitor wins. Before terminating, the claim holder re-reads the session record and refuses to touch a session whose owner is still alive and whose task is still active. Process identity is revalidated immediately before each termination. Idempotency is preserved, and there is no service, no daemon and no new dependency.

Everything not named above is unchanged from revision 3.

---

**1. Process identity revalidation before each signal**

The snapshot phase from revision 3 is unchanged: one validated snapshot of the whole eligible tree, taken before any signal, with the root validated first, the 32 node cap, ancestry established by walking `parents()` to the recorded root and by creation-time ordering, and any node that fails marked `unverifiable` together with its subtree.

*What changes is Phase B.* Each node is revalidated immediately before its own signal, in this order, and the first failure decides the outcome.

**B2.1 Existence and creation time.** `psutil.Process(pid)`.
- `NoSuchProcess` means our process exited naturally. Status `exited_naturally`. No signal. Treated as satisfied.
- A pid that exists with a different `create_time` (exact float comparison) means our process exited naturally and the number was reused by an unrelated process. Status `exited_naturally`, with the reuse recorded separately as `pid_reused`. No signal, and nothing is sent to the new holder of the number.
- Same `create_time` proceeds to the next check.

**B2.2 Executable identity.** `os.path.normcase(exe_now) != os.path.normcase(exe_recorded)` means the process is not the image we launched, for example because it re-executed itself. Status `identity_changed`, naming both paths. No signal. `AccessDenied` reading `exe()` means identity cannot be established: status `identity_unverified`, no signal. This check is new in revision 4; revision 3 compared the executable only at snapshot time.

**B2.3 Live ancestry.** Read `ppid()` and compare it with the snapshot `ppid`, then verify the parent still carries the snapshot's `(pid, create_time)`.
- Parent alive and matching: ancestry established live. Status `ancestry_live`.
- Parent alive but its `create_time` no longer matches the snapshot: the parent's pid was reused, so this node's place in the tree is no longer established. Status `ancestry_changed`. No signal, and the node's remaining snapshot descendants are marked `skipped`.
- Parent already gone, and the parent's own recorded status is `exited_naturally`: live revalidation is no longer possible. Because descendant-first order means a parent is only signalled after all its children, a parent that is gone at this point exited on its own. The node's own identity is unchanged, so the snapshot ancestry stands and the signal is permitted, recorded as `ancestry_snapshot_only` with the parent's recorded outcome. This is the "where still applicable" case: ancestry is revalidated live whenever the parent is still alive.
- The root has no parent, so its ancestry check is its own identity check and is recorded as `ancestry_not_applicable`.

**B2.4 Signal and verify.** Unchanged from revision 3: `terminate()`, `wait(timeout=5)`, re-read, then at most one `kill()` with the same re-read. The two accepted facts of success are a pid that no longer exists, or a pid that now carries a different creation time. Per node statuses are `terminated_graceful`, `terminated_killed`, `exited_naturally`, `identity_changed`, `identity_unverified`, `ancestry_changed`, `skipped`, `still_running`.

**B2.5 Receipt.** The snapshot order, every node with its status, the parent outcome for `ancestry_snapshot_only`, the two observed facts for each termination, exit codes where available, and counts by status. The result is `ok` only when every node ends `terminated_graceful`, `terminated_killed` or `exited_naturally`; any other status makes it `partial`. The three-way distinction the correction asks for is visible in the receipt as three separate status values, not as one "gone" bucket.

Order, cap, approval binding to `process_ref`, task ownership and the absence of any pid, name or path field in the schema are unchanged.

**2. Request-specific form submission correlation**

**2.1 Why the previous mechanism is removed.** `page.set_extra_http_headers` applies to every request the page issues. A page that polls every 200 ms would have sent the nonce on every poll, and a poll response carrying the nonce would have satisfied the predicate. The header is deleted from the design and no page-wide or context-wide header is used for correlation anywhere.

**2.2 HTML form post path.** The nonce is a hidden input, `__instinct_submit_nonce`, added to the form element itself through `page.evaluate(...)` immediately before the submit. Only a serialisation of that form element can carry it, and only one form is submitted. The submit runs inside `page.expect_navigation()` and the accepted navigation response must satisfy all of: `request.is_navigation_request()`, `request.frame == page.main_frame`, `request.method == "POST"`, `request.resource_type == "document"`, `request.post_data` containing the nonce field with the expected value, and `request.url` equal to the form's resolved action URL, or the document URL when the action is empty. The hidden input is removed in the `finally` block when the submission window closes. No route is installed on this path.

**2.3 Fetch and XHR path.** Immediately before the submit, `page.route(endpoint, handler)` is installed on the resolved submission endpoint. The handler checks that the request URL and method match, and for the single matching request it marks the response boundary inside the page (section 2.5), performs the request itself with `route.fetch(headers={..., "x-instinct-submit": nonce})`, records the status, and returns it to the page with `route.fulfill(response=...)`. Every other request the page makes is never matched by the route, so it continues untouched and never carries the nonce.

The implementation uses `route.fetch` rather than `route.continue_(headers=...)` for two reasons found while building it: the nonce is then attached to a request this code performs, so the correlation does not depend on Playwright reflecting continued headers back on the original `Request` object, and the status that decides the verdict is the status of the correlated request rather than of a response matched afterwards. The route is removed with `page.unroute` in the `finally` block.

*Ambiguity rule.* The handler counts its matches. Exactly one match is required for a pass. Zero matches means the submission produced no request we can see, so the result is `unverified`. Two or more matches means correlation is ambiguous, because something else is posting to the same endpoint, so the result is `unverified` with each matching request named in the receipt. This is what makes a same-endpoint heartbeat incapable of standing in for the submission: it turns the case into an explicit refusal rather than a guess. The predicate also requires the header actually present on the request, `request.headers` normalised to lowercase, so a response to an unmarked request cannot be accepted.

**2.4 Paths reported `unverified` rather than passing.** These are stated in the design and in the tool's documentation, and none of them can produce a pass:
- a submit that issues no network request at all, such as a pure client-side handler that shows a message;
- a submit whose request goes somewhere other than the resolved form endpoint and method, for example to a URL computed at runtime, to a different origin, or through a WebSocket or `navigator.sendBeacon` to an unrelated URL;
- a cross-origin fetch or XHR endpoint, because adding a header there triggers a CORS preflight the site may reject, and the design will not alter a site's CORS behaviour to make a test pass;
- a submission that produces more than one matching request, per the ambiguity rule;
- a form that uses `target` to submit into an iframe or a new window, because the correlated document is not the page under test.

**2.5 MutationObserver timing.** The observer is armed before the submit, never after the response, and the boundary is marked inside the page rather than read back after a round trip.

- On the navigation path, `page.add_init_script` installs the observer at document start, before any page script runs, so it is active in the document the correlated navigation loads. Every mutation in that document is after the navigation by construction, and the boundary is the document start.
- On the fetch/XHR path, the observer is installed on the current document before the submit, buffering records with an incrementing ordinal. The boundary ordinal is written inside the page by the route handler as its first action, before the request is continued and therefore before the page can observe any response. Any mutation caused by the response necessarily has a higher ordinal, including a mutation made in the same task as the response handling.
- Revision 3 read the boundary after `expect_response` resolved, through a separate `page.evaluate`. A mutation landing in that round trip would have been excluded. The new ordering closes that hole.
- A residual ambiguity remains only for mutations that occur after the boundary but are unrelated to the response, and it cannot produce a false pass: a correlated response below 400 is mandatory before any DOM evidence is read at all, so DOM evidence is corroboration, and a submission whose correlated response fails stays failed regardless of what the DOM shows.

**2.6 Receipt.** Which evidence item fired, the nonce, the path taken (form post or fetch/XHR), the number of route matches, the correlated request's method, URL, resource type and start time, the response status, the before and after URL and body hash, and the boundary value. A reviewer can check the claim without re-running it.

---

**3. Atomic per-session cleanup claim (revision 5)**


The state machine, ownership model, `try/finally` cleanup, `atexit` net, per-handle record file, orphan criteria, descendant-first termination and per-signal identity revalidation from sections 1 and 2 are unchanged. Section 3 replaces only the claim protocol.

**3.1 What a claim is.** `<state_dir>/browser_sessions/<handle_id>.claim` is the exclusive cleanup ticket for one session. It is per session, so different workers clean different sessions in parallel. A claim is a small JSON record, `{claimant_pid, claimant_create_time, claimed_at, ttl_seconds, token}`, plus an OS-level exclusive lock held on its file descriptor for the entire life of the claim. There is no service, no daemon and no new dependency: `fcntl.flock` with `LOCK_EX | LOCK_NB` on POSIX and `msvcrt.locking` with `LK_NBLCK` on Windows, both standard library, selected per platform.

**3.2 Publication, so a partial claim cannot exist.** The order is fixed and each step is a single syscall:

1. create `<handle_id>.claim.tmp.<uuid4>` with `O_CREAT | O_EXCL | O_WRONLY`, mode 0600;
2. take the exclusive non-blocking lock on that descriptor, which succeeds because the file is ours;
3. write the JSON, `fsync`, and keep the descriptor open;
4. `os.link(tmp, claim_path)` publishes the claim atomically: the hard link either creates the name pointing at an inode whose contents are already complete and fsynced, or fails with `FileExistsError` because someone else owns it;
5. keep holding the lock on the published inode. The temp name is removed when the claim is released, not immediately: Windows cannot delete a file that still has an open handle, so unlinking it while the descriptor is held fails with `WinError 32`. The temp name is inert in the meantime, and the sweep removes any temp older than the grace window whose claim is gone. Release therefore runs in the order unlock, close, unlink.

Because the lock is taken before the name exists, there is no window in which a claim name is visible without a live holder, and because publication is a link of an already-written inode, there is no window in which the contents are incomplete. If `os.link` is unsupported on the state directory's filesystem, the design does not fall back to a create-then-write sequence: it reports `claim_unsupported` and the sweep defers, because a degraded claim protocol that can hand the same session to two workers is worse than an uncleaned session that is reported.

**3.3 Deciding ownership, and why TTL decides nothing.** A worker that reaches a session opens the claim file and attempts the exclusive non-blocking lock.

- **Lock refused**, so some live process holds it: the claim is owned. The worker records `deferred`, does not read the contents as authority, does not rename, does not delete, and moves to the next session. Age plays no part: a claim held for an hour by a live claimant with a matching pid and exact creation time is still owned. If the claim is past its `ttl_seconds`, the worker records `claim_overdue` for diagnostics and still defers. There is no lease expiry that transfers ownership, because nothing in this design can fence an old claimant out of a browser process it can still signal, so a time-based takeover would be an ownership transfer without exclusion.
- **Lock acquired**, so no live process holds it: the claimant is gone. This is the only route to recovery, and acquiring the lock is simultaneously the election, since the OS permits exactly one holder at a time. The worker then reads the contents.
  - Contents parse and name a claimant: revalidate that claimant by pid and exact `create_time`. Alive and matching, which can only happen if a pid was reused by an unrelated live process or a foreign claim was written by hand, means defer, release the lock, and record `claim_live_unlocked`. Dead, either the pid is absent or its creation time differs, means recovery.
  - Contents are empty, truncated, unparsable, missing a field or otherwise malformed: `claim_indeterminate`. The worker releases the lock, defers, and records the file's size, `st_mtime` and content hash so successive observations can be correlated. It does not rename, delete or overwrite on the strength of malformed contents.
  - Recovery, for either of the last two cases, is the same single step: with the lock held, truncate the claim file, write this worker's own record, `fsync`, keep the lock, and proceed to cleanup. No rename election is needed, because the lock already is the election.

**3.4 How a dead claimant is established for an indeterminate claim.** Content cannot establish it, so the OS does. The claim's lock is released automatically when the holding process exits, for any reason including `SIGKILL`. Therefore: a claim whose lock a worker can acquire has no live claimant, whatever the file says or fails to say. An indeterminate claim is recovered exactly when a worker acquires its lock, which is precisely the moment the original writer is demonstrably dead. Until that moment the lock refuses, the worker defers, and nothing is touched.

**3.5 Race safety between competing workers.** The lock is held on the inode that the claim name resolves to, so every competitor contends for the same object. Two workers recovering the same dead claim: one acquires the lock and recovers, the other is refused and records `deferred`. A worker that wins the lock and then dies before finishing releases it on exit, and the next sweep repeats the same deterministic procedure. The claimant holds its descriptor, and therefore its lock, until after the session record is unlinked, so it cannot be mid-cleanup without the lock. A claimant that is alive and holding the lock keeps exclusive ownership against every competitor, which is the requirement that a live original owner is never displaced.

**3.6 Bounded deferral, no infinite loop.** Each sweep makes one attempt per session and keeps no counter that could ever authorize a takeover. A session deferred as `claim_indeterminate` is retried on the next sweep and recovers on the first sweep after the claimant's death, because the death is what frees the lock. Nothing accumulates: a deferred session costs one `open` and one failed lock per sweep, and the deferral itself is the record of what happened. A claim held by a live claimant is reported as `claim_overdue` once its TTL has passed, which is visibility without ownership transfer.

**3.7 What still governs before any signal.** Holding the claim authorizes cleanup, not termination. Before each termination the worker re-reads the session record and refuses a session whose owner is alive with a matching identity and whose task is still active, recording `still_owned` and releasing the claim. Each recorded browser and driver process is then revalidated by pid, exact creation time and executable path under the section 1 rules immediately before its signal, and a reused pid yields `identity_changed`, never a termination. Idempotency is unchanged: a dead pid yields `exited_naturally`, a missing record or claim file is a no-op, and a claim whose session record is gone is unlinked as an orphan claim.

**3.8 Stated limitations.** A live but permanently wedged claimant keeps its claim and blocks that session's cleanup until it exits; the alternative is a fencing authority this design does not have. The lock is reliable on local filesystems and not on network filesystems, so the state directory is required to be local, and an unsupported filesystem yields `claim_unsupported` and deferral rather than an unsafe fallback.

**Focused test matrix for section 3**


| Case | Setup | Expected |
|---|---|---|
| Live claimant, TTL expired (required) | Claimant alive, pid and exact creation time matching, `ttl_seconds` long past; second worker sweeps | `deferred` plus `claim_overdue`; no takeover, no rename, no delete, exactly one termination for the session across both workers |
| Claimant genuinely exits (required) | Claimant killed with `SIGKILL` while holding the claim and mid-cleanup | next sweep acquires the lock, sees a matching claimant that is gone, overwrites the claim, completes cleanup, unlinks the record and the claim |
| Partially written claim (required) | Claim file with truncated JSON, lock held by a live claimant | `claim_indeterminate`, deferred; no rename, delete or steal; the session is untouched |
| Malformed claim, owner demonstrably dead (required) | Claim file containing garbage, no lock holder | recovery on the first sweep: lock acquired, contents treated as indeterminate, claim overwritten with the recoverer's record, cleanup completed; the next sweep sees a well-formed claim, so there is no repeat loop |
| Two workers race to recover a dead claim (required) | Two processes sweep the same dead-claim session simultaneously | exactly one acquires the lock and recovers; the other records `deferred`; one termination total |
| Original claimant alive during a competing recovery attempt (required) | Claimant alive and holding the lock while a competitor attempts recovery | competitor's lock attempt is refused, `deferred`; the original owner keeps exclusive ownership and completes the cleanup |
| Publication crash before the link | Process dies between temp creation and `os.link` | no claim file exists; only an orphan temp file, removed by the sweep when older than the grace window; no session is treated as claimed |
| Claim holder dies mid-termination | Claimant dies after signalling one node of a multi-node tree | next sweep recovers the claim, revalidates every recorded process by pid, creation time and executable path, and does not signal a reused pid (`identity_changed`) |
