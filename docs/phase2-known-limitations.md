# Phase 2, known limitations

Everything here is a limit of the current branch, stated so that no reader has
to discover it later. A limitation is not a defect being hidden; it is a fact
about what the build can and cannot do today.

## Evidence: what the first native Windows run changed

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

## Evidence gaps that remain

**The fixed Windows behaviours are still unproven natively.** The repairs above
are proven on Linux, against fakes where a fake is meaningful (the Job Object
wrapper's order and preference over taskkill, the bytes handed to git), but the
kernel calls themselves have not been re-run on Windows since `d2b08f2`. The
next full Windows run is what turns them into evidence.

Also unproven on Windows, beyond the 14:

- `taskkill /T` as the fallback when no job can be created;
- junction and reparse-point refusal, alternate data streams, drive-relative
  paths, 8.3 aliases, case variants and the 259-character limit (proven once, at
  `7fc7322`, on one volume);
- a file locked by another process, and deleting a read-only file;
- a repository path containing spaces and non-ASCII characters;
- PowerShell-backed `software.command_shell`.

## Capability gaps

- **WP-12, the repository map, is not implemented.** It is optional in the plan;
  the fallback (file tree plus search) is what Phase 2 ships.
- **WP-11 is proven at the boundary, not against the engine.** The bridge that
  turns an engine action into a kernel tool call, the run's own allowlist, the
  budget and the approval pause are all tested against a stub. The OpenHands SDK
  is an optional extra (`pip install -e ".[openhands]"`) that is not installed
  in this environment, so no real engine run has been made.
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
