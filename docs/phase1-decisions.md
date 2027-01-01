# Phase 1 decisions register

**Project:** Sovereign Twin 2.0
**Baseline inspected:** `main` at `816f1f95e19303bbeb96d8f61e2d89b0275ecb3c`
**Target branch named in the Revision 7 brief:** `phase-0-reuse-first`, which exists on the remote at `7e924d7` and whose tree is identical to `main` (the only difference is the merge commit `816f1f9`). Nothing was created, switched or committed.
**Date:** 26 December 2026
**Revision:** 9, with the final targeted consistency correction applied inside the same revision identity (Q1 records T0 as a measurement rather than a gate) - rewrites A14 for whole-job termination and adds A18 (the verification primitive: `ActiveProcesses` and the process wait handle, never the pid list and never the exit code). Revision 8 closed O3 and O4 (D13, D14) and settled the Phase 0 file boundary (A17); Revision 7 recorded D7 to D12, the containment correction (A14) and the Python 3.14 evaluation (A15); Revision 4 recorded D1 to D6.
**Status:** read-only stage. This register records decisions; it does not implement any of them. **Implementation remains unauthorized and every implementation gate stays closed.**

Every entry says who decided it, when, and on what evidence. An owner decision quotes his own message. A decision made in this review says so and names its evidence.

---

## 1. Owner-confirmed decisions, 26 December 2026 (Stage 0, Revision 4)

These six are settled and were approved in the owner's final design review of 26 December 2026. Nothing in Revision 7 reopens them.

### D1 - pywinauto is the primary Windows desktop automation provider

**Decided by:** the owner, 26 December 2026 (design review, section 3: "pywinauto | ADAPT - primary Windows desktop provider").
**What is approved:** pywinauto as the primary provider for Windows desktop interaction - window discovery, UI Automation and Win32 trees, dialogs, keyboard and mouse - reused through a minimal adapter inside the existing kernel.
**What is still to be proven:** compatibility with his machine. Installing is not evidence and a Windows Server CI pass is not evidence about Windows 10. T2's five native checks must pass on Windows 10 Pro 22H2, Python 3.12.x, in an interactive session.
**Revision 7 status:** unchanged. D11 (below) confirms it again by deferring a second UIA provider.

### D2 - Playwright is retained as the browser automation integration

**Decided by:** the owner, 26 December 2026 (design review: "Playwright | ADOPT - retain existing browser integration"; section 2.C: "Preserve Playwright as the existing browser automation integration. Do NOT replace it.").
**Scope:** the existing Phase 0 integration stays exactly as it is. Phase 1 adds nothing to it and replaces nothing in it.
**Condition:** the documented Windows 10 limitation. Official support stops at Windows 11 and Windows Server 2019+; practical compatibility on his machine is unproven and is not claimed. A Playwright failure limits the browser and nothing else.

### D3 - WSL2 is not a required runtime dependency; native Windows 10 execution is the priority

**Decided by:** the owner. First stated 25 December 2026: «انتي عايزه تعزليه ليه ميشتغل مباشره عادي»; confirmed 26 December 2026.
**Precisely:** not required, not forbidden, absence must not degrade a capability, and the native path is the one that must work and be tested. There is no OS-level isolation anywhere in the system, and no document in this set claims otherwise.

### D4 - The existing architecture is preserved

**Decided by:** the owner, 26 December 2026 (design review, section 2.F and section 3).
**Preserved:** the Sovereign Twin Runtime as the single authority; LangGraph for orchestration; MCP as the tool protocol; the existing model gateway, policy engine, approval service, operation/attempt protocol, ledger, receipts, persistence and recovery.
**Prohibited:** a second runtime, a second orchestration authority, a second policy or permission engine, a parallel approval mechanism, or a replacement for persistence, audit or receipts.

### D5 - `app.py` is not modified; the Windows tools are registered from a separate entry path

**Decided by:** the owner, 26 December 2026: "do not modify it for now - register the Windows tools from a separate entry path if the design allows it". A necessary change to `app.py` comes back to him with the justification and the tests.
**Consequences:** `python -m sovereign_twin.host` provides `run`, `resume`, `tools` and `status`; the stock CLI does not see the host tools; a stock-CLI resume of a host task is refused with "tool not registered"; two entry points can drift, and a test asserts the host registry equals the Phase 0 registry plus exactly the five host names.

### D6 - The desktop is touched only inside an owner-granted availability window

**Decided by:** the owner, 26 December 2026: "the agent may touch the keyboard, the mouse or the screen only when he is not using the machine; the single exception class is background operations that use none of those three." Revised the same day: a 120-second inactivity threshold "is not sufficient evidence that the owner has stopped using the computer", and inactivity must never be read as absence.
**The model:** an explicit grant with a lifetime, revocation that is durable, activity detection that is subtractive only, and the rule that a grant is not an approval.
**Background exemption:** exactly `host.windows_list_windows` and `host.windows_read_tree`.
**Measurable:** I10 to I13.

---

## 2. Owner-confirmed decisions, 26 December 2026 (Revisions 7 and 8)

These six answer the questions the reuse audit put to him. They are recorded here in his own terms, from his app-chat message of 26 December 2026 at 17:03 (message `ingressevent-01MASE1GWP6ZXBF7MTQDH75GD9`), section 3 of the Revision 7 brief.

### D7 - N4 may be satisfied by a genuine NOT REPRODUCIBLE record

**Decided by:** the owner, 26 December 2026: "Q-R1 - N4 NOT REPRODUCIBLE. Decision: ACCEPT. N4 may satisfy its specific acceptance requirement when it is genuinely attempted but cannot be reproduced on the owner's machine."
**The vocabulary, as he set it:** `PASS` reproduced and passed; `NOT REPRODUCIBLE` attempted but could not be reproduced, with reason and environment recorded; `NOT RUN` not attempted. "NOT REPRODUCIBLE must never be represented or counted as PASS." "N1, N2, N3, and N5 must still PASS at E3."
**What it settles:** T5-A's N4 rule, exactly as the audit proposed (Q-R1), and the wording used in every document.
**What it does not settle:** nothing else. N4 remains E3-only, and a CI run can never produce it.

### D8 - The OpenAdapt observer subset may be vendored, conditionally

**Decided by:** the owner, 26 December 2026: "Q-R2 - OpenAdapt observer vendoring. Decision: ACCEPT CONDITIONALLY."
**His conditions, verbatim in substance:** the source-level review must confirm the functionality can be isolated without importing the larger dependency tree; preserve the MIT licence and attribution; record the exact upstream commit and source path; document every removed and modified section; keep it behind one adapter; provide a reversible fallback; test the adapted code through Sovereign Twin's adapter; do not import the full OpenAdapt engine.
**Evidence that the isolation is possible:** `input_observer/windows.py` imports only `ctypes`, `queue`, `sys`, `threading`, `time`, `dataclasses`, `typing` and its sibling `base.py`. No OpenAdapt engine import, no third-party import.
**What it changes:** T5 may vendor the subset; `host/presence.py` is the only importer; `ST_HOST_PRESENCE_SOURCE` is the reversible fallback.

### D9 - A low-level keyboard hook is allowed only as presence detection

**Decided by:** the owner, 26 December 2026: "Q-R3 - Low-Level Keyboard Hook. Decision: ACCEPT CONDITIONALLY, SUBJECT TO STRICT PRIVACY REQUIREMENTS."
**The rule:** the hook may observe physical keyboard and mouse activity "only to determine whether owner activity occurred". Its output "must be restricted to presence information and timestamps". It must never expose, return, store, log, transmit or persist key text, key codes, scan codes, typed commands, passwords, mouse coordinates beyond the minimum needed for presence, or window contents and titles. "The public event type must be incapable of carrying key identity or text."
**The six tests he requires:** presence-only data; no key identity in the ledger; none in application logs; none in artifacts; injected agent input does not count as owner activity; real owner activity revokes the active grant.
**The withdrawal clause:** "If these guarantees cannot be established, withdraw the OpenAdapt adaptation and retain the safer alternative. Do not weaken the privacy requirements to preserve code reuse."

### D10 - No pywinauto sample executable as a test fixture, for now

**Decided by:** the owner, 26 December 2026: "Q-R4 - pywinauto sample executable. Decision: REJECT FOR NOW. Keep the purpose-built host-test-app as the default test fixture."
**What it settles:** T9 uses `python -m sovereign_twin host-test-app`. A sample binary may be reconsidered only if its individual licensing and redistribution conditions are verified and documented.

### D11 - T2 requires five PASS results

**Decided by:** the owner, 26 December 2026: "Q-R5 - T2 acceptance. Decision: FIVE PASS RESULTS REQUIRED. T2 must not pass with a missing, skipped, NOT RUN, or NOT REPRODUCIBLE required check."
**What it settles:** the tightening the audit proposed is now the rule, and it is stricter than the audit's default (the audit left open whether a recorded NOT RUN could satisfy the gate; it cannot).

### D12 - A second UIA provider is deferred

**Decided by:** the owner, 26 December 2026: "Q-R6 - Second UIA provider. Decision: DEFER. Keep pywinauto as the single UIA provider. Do not add uiautomation as a second active UIA client unless a demonstrated pywinauto limitation justifies reconsideration."
**What it settles:** `uiautomation` 2.0.29 is not a dependency, not a fallback in code, and not an alternative read path. It stays a named option in the register only. This also constrains the Windows-MCP question: its `uia` layer is a second UIA client, so adopting it would require reopening D12 as well as D1.

### D13 - Architecture A is the selected architecture

**Decided by:** the owner, 26 December 2026, in his app-chat message at 17:34 (message `ingressevent-01MASFTT4Y2XGERJZ8AVD4JWBS`): **"O3: Architecture A - Python 3.12 + bounded reuse"**.
**What it settles:** the architecture question is closed. Architecture A - pywinauto as the provider, five pins, the OpenAdapt presence observer under D8's conditions, pywin32 job objects, psutil supervision, everything else custom - is the selected direction, not a recommendation. Architectures B and C are recorded as evaluated and rejected in the integration architecture, section 1.1, and are not options.
**What it does not authorise:** implementation. The owner's same message states that this decision is not implementation authorization.

### D14 - Python 3.12 is retained for Phase 1

**Decided by:** the owner, same message: **"O4: Retain Python 3.12 for Phase 1"**.
**What it settles:** the interpreter question is closed. Python 3.14 is not adopted, Windows-MCP is not adopted at either interpreter (A16), and the migration design in the plan's section 11 is retained as an appendix for the record rather than as a pending option.
**Why it was the right call, recorded:** the 3.14-only Windows-MCP delta is policy D6 rejects, a consent surface D4 forbids, or a provider replacement D1 and D12 forbid; and LangGraph declares no 3.14 support at any released version. That evidence is in the audit's Part II, section 17.

---

## 3. Decisions made in this review

Engineering calls within the brief, each reversible, each with its evidence.

| # | Decision | Reason | Reversible how |
|---|---|---|---|
| A1 | The adapter talks to a `WindowsBackend` protocol, not to pywinauto directly | Keeps the provider replaceable without touching tools, policy or tests | Replace one class |
| A2 | Five tools: list, read, screenshot, act, launch | Fewer hides the observation/action distinction; more is an API to maintain for no acceptance test | One `ToolSpec` per added tool |
| A3 | Read tools are tagged `untrusted_output` | Window titles and UI text are written by applications, not by the owner | Remove only with a different taint model |
| A4 | Element refs are hashes re-resolved before input | A click on a moved control is worse than a failed click | Loosen to a warning, never to silence |
| A5 | An unverifiable effect is `effect: "unknown"`; verification fails; nothing retries | Matches the existing rule that uncertain outcomes are reconciled, not repeated | Only with an explicit reconciliation tool |
| A6 | Actions run in a child process, and a timeout terminates that process | A blocked COM/UIA call cannot be stopped inside a thread | Replace the worker with another terminable boundary |
| A7 | A desktop lease is required for actions, not for reads | One agent moving the mouse at a time | A setting |
| A8 | No elevation, no registry, no service control, no scheduled tasks, no filesystem tools | The cheapest protections are the capabilities that do not exist | Each would be its own phase with its own approval design |
| A9 | `ST_HOST_ENABLED=false` by default until the native gates pass | A capability that is not proven should not be reachable | Flip the default at acceptance |
| A10 | The concurrency, timeout, lease and availability requirements are thirteen numbered invariants with pass/fail tests | An invariant without a test is not an invariant | Add or strengthen; never weaken without the owner |
| A11 | The host capability is registered from `python -m sovereign_twin.host` | D5 | Fold into `build_runtime` only with his approval. **Folded in at `1c84bf5` on 1 January 2027, with his approval**; this row is the record of the decision that replaced it |
| A12 | Availability is a stored grant with a lifetime, not a computed state | D6 | Never replace with an inference |
| A13 | The activity source is proven by native tests on his machine, not by the fake | `FakeActivitySource` proves policy, not the real desktop | Add native tests; never upgrade a fake result to a native claim |
| **A14** | **Process containment is a precondition, not a best effort, and it covers termination as well as creation. The worker is spawned suspended through `win32process.CreateProcess`, assigned to a job object with `KILL_ON_JOB_CLOSE` and no breakaway flags, and confirmed by `IsProcessInJob`, all before it executes one instruction. On deadline the whole job is terminated with `TerminateJobObject` and the result is verified. Any failure in creation, assignment, or termination verification quarantines the session and dispatches nothing.** | Revision 6 allowed a fallback that terminated only the direct child, which does not establish that the tree is dead. Revision 7 made containment a precondition but still ended the timeout path with `terminate()` and `kill()` on the direct worker, which leaves anything the worker started alive inside a job nobody terminated. Direct-child termination is not tree termination, and enumerating descendants before a kill is a race, not a proof | Only by another mechanism that independently proves complete tree termination, with test evidence - a container or a separate session. Not by a weaker kill, and not by a direct-child kill inside a job object |
| **A15** | **Retain Python 3.12 for Phase 1 (Option P12), with a documented 3.14 migration path. Accepted by the owner; now D14.** | The 3.14-only delta in Windows-MCP is policy this design rejects, a consent surface D4 forbids, or a provider replacement D1/D12 forbid; the parts that are useful are available at 3.12 by vendoring stdlib-only files; and the orchestration layer (LangGraph) does not declare 3.14 support at any released version | The owner may choose P14; the migration design is in the plan, section 11, and nothing else changes |
| **A16** | **Windows-MCP is not adopted at 3.12 or 3.14: not as a server, not as a library, not as a provider.** | Its useful, non-policy components are (a) hook/injected-input detection, which duplicates the OpenAdapt observer approved in D8, and (b) the tree/uia layer, which is a second UIA client (D12) replacing the approved provider (D1) | Reopening D1 and D12, with the evidence in the audit's Part II |
| **A17** | **The Phase 0 boundary is an enumeration: `pyproject.toml` and `requirements.txt` may be modified additively; `docs/dependency-license-register.md` and `docs/integration-register.md` may gain rows; every existing file under `src/sovereign_twin/` and `tests/`, `.env.example`, the workflows and `config/` stay byte-identical; everything else is a new path.** | It resolves the contradiction between "no Phase 0 file is edited" and T1's file list, and it implements D5's own scope ("no file under `src/sovereign_twin/` is edited"). The host configuration becomes `HostSettings` in `host/config.py`; the root `.env.example` is untouched; the migration needs no registration because `migrations.py` globs `migrations/*.sql` | The stricter reading, if the owner prefers it: move the pins to a new `requirements-host.txt` and accept a third manifest that the documented install path does not read. Recorded as rejected, with the reason in the correction report |
| **A18** | **Termination is verified with `ActiveProcesses` from `JobObjectBasicAccountingInformation` plus `WaitForSingleObject(hProcess, 0)`. `JobObjectBasicProcessIdList` is never read as a liveness signal, and `GetExitCodeProcess` is never the liveness test.** | pywin32 builds `JobObjectBasicProcessIdList` as `PyTuple_New(NumberOfAssignedProcesses)` and fills only the first `NumberOfProcessIdsInList` slots, so after a process exits but before it is reaped the tuple carries unset tail slots and its length says nothing about liveness. `GetExitCodeProcess` returns 259 for a running process and cannot distinguish one that exited with 259 | A pywin32 release that returns a consistent pid list, verified from its source, with a test that fails on the current behaviour. Until then the accounting count is the primitive |

---

## 4. Open questions, and whose they are

Three of the ten have since been answered by evidence; each closed row says by what and where
it is recorded, rather than being deleted from the register.

| # | Question | Why it is not mine | What it blocks | State |
|---|---|---|---|---|
| O1 | Where the vault master key lives | One secret must exist outside the database; only the owner can choose the place and accept the consequence | Nothing in Phase 1; it blocks any credential-bearing capability | Open |
| O2 | Which cloud provider and model is the default | Free tiers differ in rate limits, context size and tool-calling reliability | Nothing structural | Open |
| **O3** | Architecture A, B or C? | It is a project-wide direction | Phase 1 implementation start | **CLOSED 26 December 2026: Architecture A (D13).** |
| **O4** | Retain 3.12 or migrate to 3.14? | It changes the whole project's interpreter | Any 3.14 work | **CLOSED 26 December 2026: retain Python 3.12 (D14).** |
| Q1 | Does Playwright 1.66.1 drive Chromium on Windows 10 Pro 22H2 in practice? | T0's checks, with artifacts | Browser capability only. T0 is a measurement and not a gate: a failure classifies browser automation as `limited` or `unavailable` and blocks no host task | **CLOSED 26 December 2026: yes.** T0's ten steps all PASS on his Windows 10 Pro 22H2 machine. The run is recorded at `b6b0663` and in `docs/phase1-test-evidence.md` under T0 (E1 + E3). No part of the question remains open |
| Q2 | Does pywinauto 0.6.9 install, import and automate on that machine? | T2's five native checks | Everything after T2 | **CLOSED 26 December 2026: yes.** pywinauto 0.6.9 installs, imports and automates: win32 and uia enumeration, typing, `ProcessNotFoundError` in 2.0 s, and an unresponsive child killed and confirmed dead. Recorded at `1bfb21f` and in `docs/phase1-test-evidence.md` under T2 (E1 + E3) |
| Q3 | Is `0.6.9` enough, or does a Python 3.12 defect force the `1.0.0b1` beta? | The adapter integration test on both pins | The pin only | Open |
| Q4 | Do the owner's real applications expose usable trees? | A recorded read of each application he wants automated | Whether a visual provider is ever needed | Open |
| Q5 | Can HCU be built and run on this machine inside a reasonable session? | A build spike; nobody is blocked on it | Nothing in Phase 1 | Open, deferred |
| Q6 | Does the controlled test application behave the same on Windows 10 and Windows Server 2022? | The native suite on both | T9's portability | Open |
| Q7 | What is the launch allowlist's first content? | The owner names the applications he wants started | `host.windows_launch` usability | Open |
| Q8 | Is a phone or app-chat approver part of Phase 1 or its own stage? | His call when implementation is authorised | The CLI-only approval surface | Open |
| Q9 | Does the activity source detect real keyboard and mouse input, foreground changes, lock and disconnect on 22H2, and report no input during video playback? | N1 to N5 on his machine | T5-A | **CLOSED 27 December 2026, with two parts narrower than the question.** At E3 on his machine: a key pressed by hand is reported in 2.58 s, injected input is ignored, a workstation lock is noticed in 14.08 s, and two minutes of video with nobody touching the machine is not reported (120.15 s); the foreground-change and session tests pass as well. Recorded in `docs/phase1-native-windows-report.md` §1 and §4 and in `docs/phase1-test-evidence.md` (eleventh run). Still narrower: **mouse movement was never exercised separately**, only a key press, and the disconnect case records whichever of "the probe reports a non-interactive session" or "not reproducible on this machine" happens, which D7 allows rather than requiring one answer |
| Q10 | Can N4 be reproduced on his machine at all? | The attempt itself | Nothing: D7 allows NOT REPRODUCIBLE | Open, non-blocking by D7 |

**Closed by Revision 7:** the audit's Q-R1 to Q-R6, answered as D7 to D12.

---

## 5. Stale documentation, recorded rather than edited

`docs/architecture/00a-decisions-after-audit.md` section 5 still lists WSL2 as an open owner decision; D3 settled it. `docs/limitations.md` item 12 still says a non-CLI approver is "Phase 1"; Phase 1 as scoped does not build one, and Q8 keeps it open.

Phase 0 documents are not rewritten in this stage. The decision is recorded here with its date and source; when Phase 1 is accepted, a single line in `00a` pointing at this register is the correct fix, made deliberately rather than as a side effect of an implementation commit.

---

## 6. Accepted candidates

| Candidate | Decision | Version | Role | Evidence | Trade-off accepted |
|---|---|---|---|---|---|
| **pywinauto** | **ADAPT** (D1) | `0.6.9`; `1.0.0b1` the exception path | The primary Windows desktop provider | BSD-3-Clause; `setup.py` classifiers 3.7-3.14; both backends documented; 23 unittest modules; active commits to November 2026 | Its primitives are not an agent contract: refs, batching, staleness, the process boundary and evidence are ours |
| **Playwright** | **ADOPT** (D2) | `1.66.1` | The browser provider, and only that | Phase 0 `docs/integration-register.md`; `tests/test_browser.py` | Officially Windows 11+; no overlap with the desktop |
| **pywin32** | **ADOPT** | `312` | Job objects, process creation, session state, last-input time | `win32job` (`CreateJobObject`, `AssignProcessToJobObject`, `IsProcessInJob`, `TerminateJobObject`, `QueryInformationJobObject` with `JobObjectBasicAccountingInformation`), `win32process` (`CreateProcess` with `CREATE_SUSPENDED`, `ResumeThread`), `win32event` (`WaitForSingleObject`), `win32ts`, `win32api.GetLastInputInfo`; PSF; already required by pywinauto's win32 backend | A large C extension; pinned explicitly. `JobObjectBasicProcessIdList` is present but is **not** used as a liveness signal (A18) |
| **psutil** | **ADOPT** | `7.2.2` | Child supervision in the guard | BSD-3-Clause; `children(recursive=True)`, `wait_procs` | Bookkeeping only; the process wait handle and the job's `ActiveProcesses` remain the authority for "dead" |
| **comtypes** | **ADOPT** | `1.5.1` | COM/UIA binding under pywinauto's uia backend | MIT; `>=3.10` | Pulled by pywinauto, pinned explicitly |
| **OpenAdapt input observer (subset)** | **ADAPT, conditional** (D8) | commit `93b49f3` | Presence detection for the activity source | 1,027 lines, stdlib only, injected-input filtering at `:318`, 21 Windows tests | About 400 vendored lines under our maintenance; withdrawal path `ST_HOST_PRESENCE_SOURCE=handwritten` |

---

## 7. Rejected and deferred candidates

| Candidate | Decision | Reason | What would change it |
|---|---|---|---|
| **microsoft/Hybrid-Computer-Use** | **DEFER** | Its own docs put Windows first, but `v1.0.1` publishes one asset, `computer-use-1.0.1-linux-amd64.tar.gz`; building needs Go 1.22+ and the native toolchain; it is a complete agent with its own MCP server | A published Windows binary and a demonstrated gap in pywinauto's coverage |
| **CursorTouch/Windows-MCP** | **DEFER, not adopted** (A16) | `requires-python >=3.14`; the 3.12 pin (0.8.5) has the tree service but no ownership subsystem; the ownership subsystem is a policy D6 rejects; its uia layer is a second UIA client (D12) | Reopening D1 and D12 for a provider replacement, with native evidence |
| **microsoft/OmniParser** | **DEFER** | Vision-only grounding needing model weights and CPU inference; `CC-BY-4.0`, not a software licence | A target application that exposes no usable tree |
| **microsoft/UFO** | **REJECT** | A complete GUI agent with its own orchestrator, model loop and prompter | Nothing within this architecture |
| **simular-ai/Agent-S** | **REJECT** | Its own planner, memory and grounding models | Same |
| **yinkaisheng/Python-UIAutomation-for-Windows** | **DEFER** (D12) | A second UIA client in the same process; no Win32 backend | A demonstrated pywinauto UIA defect with no fix |
| **asweigart/pyautogui** | **REJECT** | Last push August 2024; no accessibility support; pywinauto ships equivalent input modules | Nothing plausible |
| **FlaUI/FlaUI** | **REJECT** | .NET; a second runtime | HCU being adopted, in which case it arrives as a binary |
| **microsoft/WinAppDriver** | **REJECT** | A separate WebDriver service, usually installed and run elevated | A requirement for WebDriver tooling |
| **appium/appium-windows-driver** | **REJECT** | Archived upstream | Nothing plausible |
| **pywinauto `apps/` sample binaries** | **REJECT FOR NOW** (D10) | Licence and redistribution not verified per binary | A per-binary licence check, recorded |

---

## 8. Dependency licence verification

| Item | Verified value | Source |
|---|---|---|
| pywinauto 0.6.9 | BSD-3-Clause | PyPI JSON `info.license`; repository `LICENSE` at tag 0.6.9 |
| pywin32 312 | PSF | PyPI JSON `info.license` |
| comtypes 1.5.1 | MIT | PyPI JSON `info.license` |
| psutil 7.2.2 | BSD-3-Clause | PyPI JSON `info.license_expression` |
| Pillow 13.0.0 | `MIT-CMU` (PEP 639 expression) | PyPI JSON `info.license_expression`; corrected in Revision 4 |
| OpenAdapt subset | MIT - "Copyright (c) 2023 MLDSAI Inc., Richard Abrich, and contributors" | Repository `LICENSE`; vendored with full text in `_vendor/openadapt_input/LICENSE` |
| Windows-MCP | MIT, containing a vendored Apache-2.0 `uia` package | `LICENSE.md`; `src/windows_mcp/uia/core.py:1-10` states the origin and licence |
| appium-windows-driver | Apache-2.0, archived | GitHub API `archived: true` |

**The obligation that follows from D8:** the vendored directory carries the MIT text and a NOTICE naming the upstream, the file, the commit (`93b49f3`), what was removed and what was changed. `docs/dependency-license-register.md` gains one row pointing at it, because that register's own rule requires it when code is copied rather than imported.

---

## 9. Decision summary for the reviewer

Fourteen owner decisions are settled and dated: six on architecture (D1 to D6), six on the reuse audit's questions (D7 to D12), and two closing the direction (D13: Architecture A; D14: Python 3.12). Two owner questions remain open and neither blocks Phase 1: the vault key location and the default model. No owner decision now stands between this plan and implementation except the authorization itself, which the owner has explicitly withheld.

The concurrency, timeout, lease and availability requirements remain thirteen invariants with pass/fail tests, and the last three revisions strengthen rather than weaken two of them: containment is now a precondition (A14), termination is whole-job and verified (A14, A18), and a containment or termination failure quarantines the session instead of degrading to a weaker kill.
