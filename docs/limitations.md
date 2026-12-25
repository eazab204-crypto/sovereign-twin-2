# Known limitations and unresolved risks

Nothing here is hidden in the code; each item says what is missing and what it
would take.

## Not demonstrated in this build

1. **OpenHands in this build environment.** The SDK requires Python >= 3.12 and
   this build ran 3.10, so the bounded task could not execute here. It **did**
   execute in CI: `.github/workflows/openhands.yml` on `windows-2022` with Python
   3.12.10 installed `openhands-sdk` 1.73.1, ran one bounded task in direct mode,
   and created `NOTES.md` (SHA-256 `6c938a9c…`) in 8.3 s over 6 agent events.
   Artifact: `openhands-task` on run 51777889122. The adapter itself is therefore
   demonstrated; what remains unproven is the isolated container mode.
2. **Isolated OpenHands mode.** No agent-server container was started in this
   environment. The adapter refuses to run without a reachable endpoint instead
   of falling back to direct mode, which is the safe failure but not a
   demonstration.
3. **Ollama on Windows.** The local provider is proven end to end on Linux CI
   (`.github/workflows/acceptance.yml`: Ollama installed, `qwen2.5:0.5b` pulled,
   acceptance scenario run through it, `ollama_local` PASS). It is **not** proven
   on a Windows runner, and that is a platform fact rather than an untried step.
   Three attempts on `windows-2022`, in order:
   - `winget install Ollama.Ollama --silent` hung for 14 minutes with no output
     and was cancelled.
   - The vendor installer (`OllamaSetup.exe` with `/VERYSILENT`) timed out after
     8 minutes; the download produced no byte count, so the runner could not
     fetch the binary.
   - The official container failed immediately with
     `docker: no matching manifest for windows(10.0.20348)/amd64 in the manifest
     list entries`: the Windows runner only runs Windows containers and the
     Ollama image is Linux-only.

   The combination therefore has to be confirmed on a real machine. The Windows
   guide carries the local steps for exactly that, as an optional confirmation
   rather than a blocker, and `python -m sovereign_twin providers` reports
   whether the server and the model are actually there.
4. **Windows.** All local evidence in this report is from Linux. Windows
   compatibility is verified by the `windows-2022` workflow, not by this run.

## Design limitations

5. **Direct-mode OpenHands is not sandboxed.** The agent runs as the OS user. The
   approval gate is the control. If isolation is required, use the container mode.
6. **The process boundary is architectural, not an OS boundary.** Code running in
   the same interpreter could import internals. Untrusted code belongs in a
   container.
7. **Loopback is reachable from the browser tool.** Deliberate for the controlled
   acceptance page; an egress allowlist is Phase 1 work.
8. **Secrets are not encrypted at rest.** They come from the environment and are
   redacted from logs; there is no vault in this phase.
9. **Free-tier quotas are a real failure mode.** The gateway handles them by
   falling back, but a run can still fail when every provider is exhausted.
10. **Model names retire.** `gemini-2.5-flash` already answers 404 for this key.
    Names are configuration and health-checked, but a provider can still change
    under a run.
11. **The plan can come from the model.** In `run` without a plan file the model
    plans; an unusable plan falls back to a built-in one and the ledger records
    `plan_source`, so the difference is always visible.
12. **Approval UI.** Approvals are recorded and enforced, but the CLI is the only
    surface. A Telegram or app-chat approver is Phase 1.
13. **MCP over HTTP is implemented but untested.** Only the stdio transport ran
    here; the HTTP branch is exercised by no test yet.
14. **Single writer.** SQLite with one immediate-write transaction at a time. Fine
    for one owner and one machine; not a multi-tenant server.
