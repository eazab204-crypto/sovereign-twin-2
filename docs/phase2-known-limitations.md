# Phase 2, known limitations

Everything here is a limit of the current branch, stated so that no reader has
to discover it later. A limitation is not a defect being hidden; it is a fact
about what the build can and cannot do today.

Product code and tests last changed at `fb1b67b`, `bb559d3` and `8286bdc` - the
command-duration clock, the host responsiveness probe, and verification bound to a
task's diff with one receipt per run - merged into main at `1cdb9c0`, `ef95e5e` and
`70b1bb4`; the browser surface and the Windows host tools moved into the runtime at `8fe4926` and `1c84bf5`, with the CI corrections at `ea1e963` and `19a0ed5`; every commit after `19a0ed5` changes documentation only, so this document
does not go stale when one lands (`documentation-conventions.md`).

## Evidence: what the native Windows runs changed

The full suite was run on the owner's machine (Windows 10 Pro 22H2, Python
3.12.10) at `d2b08f2`: **14 failed, 793 passed, 39 skipped, 345s**. Every one of
the 14 is now diagnosed, and each was one of three things:

1. **A real defect: the Job Object was never created.** `_job_for` created the
   controller and then called `assign(pid)`, but the controller refused a
   pid-only assignment because `AssignProcessToJobObject` takes a handle and
   never a pid. The refusal was swallowed by the wrapper's `except Exception`,
   so `command_run` fell back to `taskkill /T` on every Windows run while
   reporting containment it did not have. The controller now opens its own
   handle from the pid (`open_process_handle`, with the set-quota and terminate
   rights the assignment needs) and the suspended-spawn path keeps handing over
   the handle `CreateProcess` returned. Popen's own handle is deliberately not
   passed in: the controller closes what it holds, and closing Popen's handle
   underneath Popen would leave it with a dead handle. A controller whose
   assignment fails is now closed rather than left open, and `pywin32` is a base
   dependency instead of an optional extra.

2. **A real defect: text handed to git was translated on the way in.** Python's
   text mode rewrites `\n` as `\r\n` when it writes to a pipe on Windows. The
   patch sent to `git apply` therefore carried a carriage return on every
   context line and git refused it ("patch does not apply") on an untouched
   file; the path list sent to `git check-ignore --stdin` arrived as `build\r`,
   matched no pattern, and every entry came back unignored. Both now go in as
   UTF-8 bytes with no translation, and both are asserted as bytes by a test
   that runs on every platform.

3. **The platform cannot express it: POSIX file modes.** `chmod(0o755)` on NTFS
   only clears the read-only attribute, and `stat` reports `0o666` for any
   writable file. The runtime reports the mode the platform gives it; the test
   that set `0o755` and demanded it back is now POSIX-only, and the invariant
   that does hold everywhere - a write does not change the mode the file already
   had - is asserted on every platform.

The remaining CRLF failures in that run were the tests, not the product: the
fixtures wrote their files through `write_text`, which turned `hello\n` into
`hello\r\n` on disk, so the suite was asserting LF content against a file that
really held CRLF. The fixtures now write bytes, which is what a test about the
file's bytes has to do. The behaviour the contract asks for - a file keeps its
own line endings - is unchanged and is now asserted directly: read reports them,
`file_write` and `file_edit` keep them, and `file_patch` applies to a CRLF file
and leaves it CRLF.

## What the native run settled, and what it did not

At `2caacf1` the owner ran the whole suite on his machine: **821 passed, 40
skipped, 0 failed, 343s** (Windows 10 Pro 22H2, Python 3.12.10). That run is the
E3 evidence for WP-2 through WP-14, and it settles the Job Object question: the
job is created, the child is assigned, the assignment verifies, and a deadline
expiry terminates the tree through `TerminateJobObject` rather than `taskkill`.
The containment promise is now measured on the platform it was written for.

It also surfaced one defect that showed up as a warning rather than a failure:
child output was being decoded with the Windows ANSI code page, so a UTF-8 hit,
diff or path outside that code page killed subprocess's reader thread and took
the output with it. Every place the runtime captures a child's output now asks
for UTF-8 with replacement, and tests pin that choice rather than trusting the
platform default.

Closed after that run, with the evidence named:

- **`taskkill /T` as the fallback**: a Windows-only test forces it by making the
  job unavailable and asserts the real taskkill swept a real grandchild. It ran
  in the full suite on both CI pools (windows-2022 and windows-2025) at
  `9541263`, `2071b6f`, `69fc297` and `3fb41ca`: 841, 841, 858 and 881 passes
  with no failures, on both pools. E2.
- **the integrity boundary against an elevated target**: the native test that
  needs an elevated window passed on the owner's machine at `2071b6f`
  (`1 passed, 37 deselected, 1.71s`), run from a medium-integrity PowerShell with
  an elevated Notepad open. E3.
- **the native suite's own isolation**: the launch-job test that failed in a full
  run and passed alone now identifies its child by a per-run token and asserts
  that no live member of its job is a process it did not start. It passed on his
  machine at `2071b6f` in 1.09s. E3.

Closed after that, with the evidence named:

- **the native UI suite**: green on the owner's machine at `b39997c` - 35
  passed, 4 skipped, 0 failed. The three failures in his earlier runs were real
  defects in how the product read a window, not desktop noise: a launch loop
  that only matched the launched pid, a read-back that read the label instead of
  the value, and a select-all that reported a selection it never made. All three
  are repaired (`8244e05`, `1fd0597`, `b39997c`) and the suite that failed on
  them now passes.
- **the four tests that need a person at the keyboard**: all four passed on his
  machine - `test_win32_reports_real_input`, `test_win32_detects_lock_and_unlock`
  and `test_win32_does_not_treat_video_or_reading_as_input` at `c4b981e`, and
  `test_an_elevated_target_is_refused_natively` at `2071b6f` - and all four passed
  again at `cda8fa2`, the last commit of that round, one target at a time with
  `--run-native-manual`. E3.

Still unproven, and named rather than assumed:

- junction and reparse-point refusal, alternate data streams, drive-relative
  paths, 8.3 aliases, case variants and the 259-character limit, which were
  proven once at `7fc7322` on one volume and have not been re-run since;
- one machine, one Python, one volume: Windows 10 Pro 22H2 with Python 3.12.10.
  Nothing here speaks for Windows 11 or for another interpreter;
- a desktop that is provably idle. The native UI suite is green on his machine
  as it stands, and no run has been made with the desktop deliberately loaded;
- **a long engine run.** Every engine conversation measured here is seconds long
  (7.9 s on Gemini, 10.5 s on Groq, 11.8 s on OpenRouter). Nothing says how a run
  behaves over an hour, as context grows and compaction rewrites the messages;
- **a provider switch in the middle of a live engine conversation.** The chain
  switches per request, and an engine run that loses its provider stops and is
  restarted on the next one. Restarting a *conversation* on another vendor
  mid-flight is not implemented (`phase2-provider-chain.md` says why: the
  tool-call state is vendor-specific);
- **a language the map has no extractor for.** Python uses `ast` and
  JavaScript/TypeScript a regex tagger; anything else gets a tree, not a map. No
  tree-sitter grammar was added, so this is a deviation from the plan's reuse of
  grep-ast, recorded in `phase2-wp-12-repomap.md`;
- **OpenRouter's configured default under the engine.** `nvidia/nemotron-3.5-super-vl:free`
  did not finish inside the probe's window; a smaller free model was measured
  instead, and the default is untested with the engine.

## From the final remediation

The three findings of the external review were closed at `cda8fa2`
(`phase2-final-remediation-report.md`). Four limits that remediation left in place
belong on this list, and they are stated there in full: git `-C` remains allowed
for read-only subcommands; `git log --name-only` is still line-split, for display
only; `software.command_shell`, when the owner enables it, is outside the argv
classifier and keeps its existing gate; and `python -c` remains an
approval-gated route to arbitrary code. A descendant that leaves its process
group is outside the survivor sweep on POSIX, and long-run behaviour of that
sweep is unmeasured.

Two further remediations landed after that one (`phase2-final-remediation-report.md`
section E): the command-duration clock and the host responsiveness probe. The
second leaves a limitation worth naming here. The probe refuses a window Windows
calls hung, a window that never answers within the 2 s budget plus a 5 s
follow-up, and a platform that cannot answer at all. It therefore still has a time
boundary: a window that is merely busy for longer than about seven seconds is
refused as unresponsive. That is deliberate - an act must not be sent into a
window that has said nothing for that long - but it is a boundary, not a proof
that the window was dead.

## Capability gaps

- ~~WP-12, the repository map, is not implemented.~~ It is built:
  `software.repo_map` ranks files by how much the rest of the code refers to
  them and cuts the map to a token budget. `phase2-wp-12-repomap.md` records what
  it does, the one plan expectation that did not hold (`policy/engine.py` ranks
  80th because nothing refers to `PolicyEngine` by name), and its limits: no
  grammar for languages it has no extractor for, no cache, and a token count that
  is an estimate.
- ~~WP-11 is proven at the boundary, not against the engine.~~ It is proven
  against a real engine now: `openhands-sdk` 1.73.1 installed from the extra, a
  real conversation loop, the engine's actions landing on kernel tools, an
  ungranted tool refused by name, an approval pause returned as an observation
  and a budget stop. A real model then drove it too: Gemini, Groq and OpenRouter
  each completed a conversation that called a kernel tool and answered with the
  file's content. See `phase2-wp-11-engine-evidence.md` and
  `phase2-provider-chain.md`. What is still not proven: a long run, a mid-run
  switch, and remote mode against an agent-server container.
- **`network_used` is always `unknown`.** Nothing in this branch can observe the
  connection table, and the honest answer is the one reported. No network
  isolation is claimed anywhere.
- **Verification is local.** The verifier reads the filesystem, the index and the
  artifact store on this machine. It does not attest anything to a third party.

## Design limits, accepted

- **This is not a sandbox.** The workspace boundary binds the runtime's own
  tools. It is not a security boundary against code that is already running.
- **The check-to-open window (TOCTOU) remains.** A path is validated, then
  opened; a directory that becomes a junction in between is not re-checked. It
  was accepted in the security review because the attacker would already be
  running code on the machine.
- **An approval prompt depends on the owner reading it.** A steered model can
  propose a plausible-looking file to write; the digest and the exact path are
  on the approval, and that is the control.
- **One Windows volume was tested** in the WP-1 evidence: a volume with 8.3 name
  generation enabled. A volume with short names disabled skips that case rather
  than failing it.
- **Containment is assigned after the child starts.** `software.command_run`
  spawns through `subprocess.Popen` and then assigns the child to the Job
  Object, so a child that spawns a grandchild in the microseconds before the
  assignment has that grandchild outside the job. The suspended-spawn launcher
  that closes this window (`PywinautoProcessLauncher`, spawn, assign, verify,
  resume) exists in `host/` and is used by the guard, not by this tool. The
  window is small and it is real; it is recorded here rather than claimed away.
- **A POSIX file mode is not preserved on Windows** because NTFS has no such
  bits: the read-only attribute is, the permission bits are not.

## Process limits

- **`git apply` applies to the working tree and the index**, not to an arbitrary
  commit, and refuses a patch that touches a file the owner has already changed.
  That is deliberate, and it is narrower than `git apply` on the command line.
- **No merge, no push, no branch deletion by any tool.** Those remain outside
  Phase 2 by the contract.
