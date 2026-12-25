# Known limitations and unresolved risks

Nothing here is hidden in the code; each item says what is missing and what it
would take.

## Not demonstrated in CI

1. **A cloud model answering.** No cloud credential exists in CI, so
   `cloud_provider` is SKIPPED and optional. The gateway's real request and
   response path is verified instead through a controlled provider that speaks
   the same protocol over real HTTP (`providers/localtest.py`), which is not a
   cloud model and is never reported as one.
2. **Isolated OpenHands mode.** No agent-server container was started anywhere.
   `isolated_openhands_mode` is SKIPPED and optional; direct mode is what ran.
3. **Ollama on a Windows runner.** The local provider is proven on the Linux job
   (`ollama_inference` PASS: a real inference request answered by
   `qwen2.5:0.5b`). It cannot be proven on `windows-2022`: the hosted image runs
   Windows containers only (`docker: no matching manifest for
   windows(10.0.20348)/amd64`), the vendor installer download stalls there, and
   winget hung for 14 minutes. The Windows job therefore uses the controlled
   provider, and the local Ollama steps in `docs/windows-install.md` are an
   optional confirmation on a real machine.
4. **The owner's laptop.** Nothing in this report was run on his machine, and no
   claim says otherwise.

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
