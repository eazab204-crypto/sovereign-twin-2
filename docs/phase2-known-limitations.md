# Phase 2, known limitations

Everything here is a limit of the current branch, stated so that no reader has
to discover it later. A limitation is not a defect being hidden; it is a fact
about what the build can and cannot do today.

## Evidence gaps

**Native Windows evidence is missing for WP-2 through WP-13.** The Windows CI
jobs (`.github/workflows/phase2.yml`, matrix windows-2022 and windows-2025) were
created and pushed eight times over one evening. Every run queued and none was
assigned a runner, across both labels, on a public repository with GitHub
reporting Actions operational. The behaviours that therefore rest on unproven
code paths are:

- the Job Object as the containment owner for `software.command_run`, including
  its assign-then-verify order and the terminate-on-timeout path;
- `taskkill /T` as the fallback when no job can be created;
- junction and reparse-point refusal (the WP-1 escape cases);
- alternate data streams, drive-relative paths, 8.3 aliases, case variants and
  the 259-character limit;
- a file locked by another process, a read-only file, and deleting either;
- CRLF preservation through read, edit and commit;
- a repository path containing spaces and non-ASCII characters;
- PowerShell-backed `software.command_shell`.

What is proven instead: every one of those behaviours has a unit test against a
fake where a fake is meaningful (the Job Object wrapper's order and its
preference over taskkill, path rules against the platform's own path module,
CRLF handling through the file layer). The real kernel behaviour is what
remains unproven.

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

## Process limits

- **`git apply` applies to the working tree and the index**, not to an arbitrary
  commit, and refuses a patch that touches a file the owner has already changed.
  That is deliberate, and it is narrower than `git apply` on the command line.
- **No merge, no push, no branch deletion by any tool.** Those remain outside
  Phase 2 by the contract.
