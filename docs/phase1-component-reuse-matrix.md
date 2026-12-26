# Phase 1 - component reuse matrix

**Project:** Sovereign Twin 2.0
**Phase:** Phase 1 - Windows Host Agent
**Baseline:** `main` at `816f1f95e19303bbeb96d8f61e2d89b0275ecb3c`; Stage 0 Revision 5
**Revision:** 9, with the final targeted consistency correction applied inside the same revision identity (T0 is a measurement rather than a success gate; the containment and termination test inventory is unified) - records whole-job termination in T5 and the verification primitive in A18. Revision 8 recorded D13, D14 and the Phase 0 boundary in T1 (A17); Revision 7 added the Windows-MCP component mapping (section 6), the containment precondition in T5 (A14), and the owner's fixture decision in T9 (D10).
**Date:** 26 December 2026
**Status:** read-only research. Nothing here authorises implementation.

Companion documents: `phase1-final-opensource-audit.md` (the source-level evidence), `phase1-reuse-integration-architecture.md` (how the selected parts fit), `phase1-reuse-compatibility-license-report.md` (versions, licences, obligations), `phase1-revised-implementation-plan.md` (the plan itself).

**Every line count in this document is an estimate**, in the same sense as Revision 5's own "roughly 1,300 to 1,800 lines": a reasoned order of magnitude from the shape of the code, not a measurement of code that does not exist yet.

---

## 1. Summary

| Decision | Count | Components |
|---|---|---|
| **ADOPT** | 5 | T0 (existing Playwright integration, unchanged), T1 (pywinauto + Pillow + pywin32/comtypes pins), T7 (Phase 0 `ArtifactStore.verify`), T8 (Phase 0 `PolicyEngine` + `ApprovalService`), T10 (existing `windows.yml` + acceptance gate) |
| **ADAPT** | 4 | T3 (pywinauto behind the seam), T4 (pywinauto `runtime_id` as the identity source), T5 (OpenAdapt input observer, pywin32 job objects and WTS, psutil), T9 (pywinauto sample GUI and unittest patterns) |
| **COMBINE** | 1 | T5: pywinauto + pywin32 + psutil + a vendored observer subset, composed behind one guard |
| **REPLACE** | 0 | Nothing previously accepted is displaced. D1 to D6 stand |
| **DEFER** | 2 | T6's MCP surface (the runtime's gateway suffices; Windows-MCP and FastMCP are not needed), T2's unresponsive-window probe copy (replaced by the real worker once T5 lands) |
| **CUSTOM - JUSTIFIED** | 6 areas | the provider seam, element refs, the guard's state machine, the owner grant, the five tool contracts and verifiers, the sensitive-action classifier |

Note on T0 and T2: neither produces production code. T0 is a measurement; T2 is a gate that produces an evidence artifact. They are classified for completeness, not because reuse applies to them.

**Revision 7 additions to this table:** Windows-MCP is not adopted at either interpreter (A16, section 6); process containment is a precondition with no weaker fallback (A14, T5); and the pywinauto sample fixture is closed by the owner's decision (D10, T9).

---

## 2. Component-by-component matrix

### T0 - Playwright Windows 10 practical-compatibility measurement

| Field | Value |
|---|---|
| **Decision** | **ADOPT** (existing Phase 0 integration, unchanged) |
| **Upstream** | `playwright==1.66.1`, already pinned in `pyproject.toml`; `src/sovereign_twin/browser/playwright_engine.py` |
| **Reused** | The whole browser engine. T0 adds no code; it runs seven checks and records artifacts |
| **Remains custom** | The measurement script and the capability classification |
| **Why no more reuse** | There is nothing to reuse: the task is to find out whether the existing integration works on his machine. No third-party package can answer that |
| **Non-blocking** | T0 is a measurement, not a success gate. It runs before T1 and its result is recorded, and a failure is classified as a browser-provider limitation that blocks no host task |
| **Capability states** | `operational`, `limited` or `unavailable`, derived from the seven steps and recorded with the artifact |
| **Estimate** | 0 production lines |
| **Evidence** | `docs/phase1-decisions.md` D2; audit section 9 |

### T1 - Provider and configuration

| Field | Value |
|---|---|
| **Decision** | **ADOPT** pywinauto; **ADAPT** the dependency set |
| **Upstream** | `pywinauto==0.6.9` (BSD-3-Clause), `Pillow==13.0.0` (`MIT-CMU`), `pywin32==312` (PSF), `comtypes==1.5.1` (MIT) |
| **Reused** | The provider itself, and pywin32/comtypes which arrive through pywinauto's Windows extra |
| **Remains custom** | `HostSettings` in a new `host/config.py` with its own `from_env` and `redacted()`, plus `host/.env.example`. The Phase 0 `Settings` dataclass, `Settings.redacted()` and the root `.env.example` are **not** edited (A17) |
| **Why no more reuse** | Phase 0's configuration is a hand-rolled dataclass over `os.environ` with no dependency; introducing `pydantic-settings` to parse fifteen strings would add a dependency to save nothing |
| **Change from Revision 5** | **Two pins added.** `pywinauto==0.6.9` declares only `six`; `comtypes` and `pywin32` arrive unpinned through an environment-marked extra (`setup.py:108-121`). Without explicit pins a fresh install resolves any version of both, and the licence register cannot say what was verified. **And the file list changed:** the pins go into `pyproject.toml` and `requirements.txt` (additive only), not into `config.py` or `.env.example` (A17) |
| **Estimate** | ≈60 to 80 own lines: `HostSettings` with `from_env` and `redacted()`, `host/.env.example`, five pins across two manifests, and the register rows |
| **Evidence** | audit section 9; `pywinauto-0.6.9/setup.py:59,108-121` |

### T2 - Native pywinauto smoke test (gate)

| Field | Value |
|---|---|
| **Decision** | **CUSTOM - JUSTIFIED** (a gate artifact), with **ADAPT** of pywinauto's own unittest patterns |
| **Upstream** | `pywinauto/unittests/` (23 test modules) shows how window discovery, tree reads and controlled interaction are exercised reliably; `pywinauto/tests/` holds the test infrastructure |
| **Reused** | Patterns and helper calls, not code: `Desktop(backend=...).windows()`, `Application().connect(handle=...)`, `send_message_timeout` with `SMTO_ABORTIFHUNG` |
| **Remains custom** | The five-check script, the bounded child-process probe, and the record format |
| **Why no more reuse** | It is a verification artifact whose value is that it was written against his machine, not borrowed. A borrowed test would prove the upstream project's assumptions, not ours |
| **Change from Revision 5** | Check 5's 30-line copy of the terminate/kill/wait sequence is **DEFER**: run the probe through the real worker once T5-I lands, and record the copy as a temporary fallback only if T2 must run before T5 (it must not - T2 precedes T3) |
| **Estimate** | ≈150 to 200 lines, unchanged |
| **Evidence** | `pywinauto-0.6.9/unittests/`, `controls/hwndwrapper.py:644` |

### T3 - Windows Backend and provider abstraction

| Field | Value |
|---|---|
| **Decision** | **ADAPT** pywinauto behind a **CUSTOM** seam |
| **Upstream** | `pywinauto`: `Desktop` (`__init__.py:101-104`), `Application`, `uia` and `win32` backends, `UIAWrapper.invoke` (`controls/uiawrapper.py:508`), `set_edit_text` (`controls/uia_controls.py:424`), `window_text` (`base_wrapper.py:285`), `mouse.click` (`mouse.py:227`), `keyboard.send_keys` (`keyboard.py:700`), `timings.wait_until` (`timings.py:326`) |
| **Reused** | Every desktop primitive. The backend is a translation layer, not an implementation |
| **Remains custom** | The six-method `WindowsBackend` protocol, `NullBackend`, the error taxonomy, DPI declaration, tree caps |
| **Why no more reuse** | No upstream project publishes a provider-agnostic desktop protocol in Python. HCU has one in Go; UFO's is coupled to its own state objects |
| **Estimate** | ≈230 to 260 lines (unchanged shape, slightly less glue because `wait_until` and `send_message_timeout` replace hand-rolled retries and probes) |
| **Evidence** | `pywinauto-0.6.9` files cited above; audit section 7 |

### T4 - Element references and staleness

| Field | Value |
|---|---|
| **Decision** | **ADAPT** the identity source; **CUSTOM** the ref |
| **Upstream** | pywinauto `UIAElementInfo.runtime_id` (`uia_element_info.py:230`) and `handle` (`:253`); Windows-MCP's runtime-id tree identity (`tree/service.py:1293-1294`) and stale-subtree pruning (`cache_utils.py:288,300`); UFO's re-annotation (`controller.py:379-393`) |
| **Reused** | The identity fields. The hash covers `{window_handle, runtime_id, control_type, automation_id, name, class_name, rect}`, all of which pywinauto already exposes |
| **Remains custom** | The hash, the re-resolve-and-compare step, per-task namespacing, the ambiguity refusal |
| **Why no more reuse** | Windows-MCP's element ids are snapshot-scoped and not verifiable across reads, which is exactly what A4 forbids; UFO's labels are model-facing annotations, not a safety contract |
| **Estimate** | ≈110 to 130 lines, unchanged |
| **Evidence** | `pywinauto-0.6.9/uia_element_info.py:230,253`; `wmcp-test/src/windows_mcp/tree/service.py:1293-1294` |

### T5 - Worker process, deadlines, lease, availability grant, session safety

This is the component where reuse changes the most, and it is the largest and riskiest task in the phase.

| Field | Value |
|---|---|
| **Decision** | **COMBINE**: pywinauto (session), pywin32 (`win32job`, `win32ts`, `win32event`), psutil (supervision), OpenAdapt's observer subset (physical input) - behind a **CUSTOM** guard, grant and state machine |
| **Upstream A - termination** | `win32job`: `CreateJobObject`, `SetInformationJobObject`, `AssignProcessToJobObject`, `TerminateJobObject` (pywin32 docs). HCU demonstrates the same technique with `KILL_ON_JOB_CLOSE = 0x2000` (`windows_parent_death_windows.go`) |
| **Upstream B - session and input signals** | `win32ts`: `WTSEnumerateSessions`, `WTSQuerySessionInformation`, `WTSRegisterSessionNotification`; `win32api.GetLastInputInfo`; `OpenInputDesktop` (as in `wmcp-test/desktop/control_win32.py:263`) |
| **Upstream C - physical input provenance** | OpenAdapt `input_observer/windows.py` (1,027 lines, MIT, stdlib only): `WH_KEYBOARD_LL`/`WH_MOUSE_LL`, injected-input filtering at `:318` using the flags at `:63-64`, with 1,002 lines of Windows tests |
| **Upstream D - child supervision** | `psutil`: `Process.children(recursive=True)`, `wait_procs`, `pid_exists` |
| **Reused** | The kill guarantee, the session/lock signals, the injected-input discrimination, the supervision loop |
| **Remains custom** | The one-request-at-a-time protocol and the JSON-lines transport; the session state machine (`idle`/`busy`/`suspect`/`recovering`/`quarantined`); the desktop lease row and its single-holder constraint; the **owner grant** (TTL, revocation, durability); the watcher; the recovery procedure; the exempt set |
| **Why the rest cannot be reused** | Nothing upstream implements an owner-granted, expiring, revocable desktop loan. Windows-MCP's `ControlCoordinator` is the nearest artefact and it does the opposite: it infers availability from an idle timeout and asks for consent through its own overlay, which D6 rejects and D4 forbids (a second approval surface). A 5-state machine is 80 explicit lines with a ledger event per transition; adding a general FSM library would add more surface than it removes |
| **Change from Revision 5** | (1) `host/activity.py` no longer hand-writes the four detectors from ctypes: the physical-input half is a vendored subset of the OpenAdapt observer, cut down to a presence boolean with a timestamp, and the lock/disconnect half uses `win32ts`/`OpenInputDesktop`. (2) **Containment is a precondition, not a best effort (A14): the worker is spawned suspended through `win32process.CreateProcess`, assigned to a job object with `KILL_ON_JOB_CLOSE` and no breakaway flags, and confirmed by `IsProcessInJob`, all before it executes one instruction; any failure quarantines the session and dispatches nothing.** Revision 6 allowed a direct-child fallback, which does not establish tree death. (3) **Termination is whole-job and verified (A14, A18): `TerminateJobObject` on deadline, then a bounded loop on `ActiveProcesses` and the process wait handle, and a quarantine rather than a retry if it does not converge.** (4) `psutil` replaces the hand-written respawn bookkeeping |
| **Estimate** | own code ≈370 to 470 lines (from ≈480 to 560), **plus ≈350 to 450 vendored lines** |
| **Tests** | The canonical containment and termination inventory is the eighteen-test table in the plan's T5, and this component owns all of it: suspended spawn, `IsProcessInJob`, breakaway flags, handle inheritance, creation and assignment failure, whole-job termination, `ActiveProcesses` convergence, the wait handle, timeout behaviour, quarantine and `effect_unknown`. Names are used verbatim in every document |
| **Evidence** | audit sections 3, 6, 8; `pywin32` docs `win32job.html`, `win32ts.html`; `input_observer/windows.py:63-64,318,552,563` |

**The privacy constraint that comes with the observer.** A low-level keyboard hook sees every keystroke in the session. The adapter must therefore expose *presence only*: a boolean and a timestamp per observed event, no key identity, no text, nothing persisted or logged. If the vendored subset cannot be cut to that, the hand-written detector stays and the ADAPT is withdrawn. This is a hard condition, not a preference.

### T6 - The five tools and the separate entry path

| Field | Value |
|---|---|
| **Decision** | **CUSTOM - JUSTIFIED**, reusing the Phase 0 registry |
| **Upstream** | Phase 0 `policy.registry.ToolSpec` / `ToolRegistry.register`; `app.build_runtime`; the runtime's MCP gateway (`src/sovereign_twin/mcp_gateway/`) |
| **Reused** | Registration, schema validation (Draft 2020-12), risk classes, the executor path |
| **Remains custom** | Five schemas, five handlers, `register_windows_tools`, `host/cli.py` |
| **Why no more reuse** | The tool contract *is* the product surface. Windows-MCP's tool layer is a 3.14-only MCP server; FastMCP would add a second protocol surface next to the gateway the runtime already has; UFO's command layer is coupled to its agents. **DEFER** the MCP question entirely: Phase 1 registers native tools, and an MCP surface for them is a later, separate decision |
| **Estimate** | ≈360 to 400 lines, unchanged |
| **Evidence** | `src/sovereign_twin/policy/registry.py`, `app.py`; audit section 7 |

### T7 - Verifiers and the effect-unknown path

| Field | Value |
|---|---|
| **Decision** | **ADOPT** Phase 0 evidence machinery; **CUSTOM** the five verifiers |
| **Upstream** | `ArtifactStore.write`/`verify` (`src/sovereign_twin/artifacts.py:38-77`), `RecoveryService.resolve` (`execution/recovery.py:113`); the `effect_unknown` semantic as published by HCU (`contract/published_values.go:31`, `contract_describe.go:38`) |
| **Reused** | Hashing and verification of screenshots; the uncertain-operation record; the "maybe, observe before retrying" semantics, which match A5 exactly |
| **Remains custom** | Five verifiers, the `expect` post-condition evaluation, the pre-action screenshot discipline |
| **Why no more reuse** | A verifier must ask the desktop, not the provider ("Verification never asks the provider whether it succeeded"). No upstream library can verify our post-conditions |
| **Estimate** | ≈140 to 160 lines, unchanged |
| **Evidence** | `src/sovereign_twin/artifacts.py`, `execution/recovery.py`; HCU contract files |

### T8 - Risk classification and approvals

| Field | Value |
|---|---|
| **Decision** | **ADOPT** Phase 0 policy and approval, unchanged; **CUSTOM** the classifier |
| **Upstream** | `PolicyEngine.evaluate` (`policy/engine.py`), `ApprovalService` (`policy/approvals.py`), the risk ladder and digest binding |
| **Reused** | All of it. Phase 1 adds no approval mechanism |
| **Remains custom** | The sensitive-action classifier (close on a document window, typing into a path or command field, destructive accelerators) |
| **Why no more reuse** | OpenAdapt's `approval_mode.py` (1,038 lines) and UFO's `prompter` are second approval authorities. Adopting either would create exactly the parallel approval mechanism D4 prohibits |
| **Estimate** | ≈110 to 130 lines, unchanged |
| **Evidence** | `src/sovereign_twin/policy/*`; audit sections 3, 5 |

### T9 - Native Windows test suite, including N1 to N5

| Field | Value |
|---|---|
| **Decision** | **ADAPT** the fixture and the patterns; **CUSTOM** the suite |
| **Upstream** | pytest + `pytest-timeout` (already pinned); pywinauto `unittests/` (23 modules) as a pattern reference; OpenAdapt's Windows input-observer tests (21 functions) as a model for N1 and N5 |
| **Reused** | A controlled target application with a button, an edit field and a dialog that already exists; proven test patterns for hook lifecycle and injected-input filtering |
| **Remains custom** | The fourteen functional tests, N1 to N5, the markers, the E3 record format |
| **Why not full reuse of `apps/`** | Licence, and the owner's decision. The repository is BSD-3-Clause but the sample binaries are Microsoft SDK samples with their own terms. **D10 rejects the sample executable for now**; the purpose-built `host-test-app` (≈100 lines, fully ours) is the only fixture |
| **Change from Revision 5** | None. Revision 6 offered the sample as an option; D10 closes it until a per-binary licence check is recorded |
| **Estimate** | ≈320 to 470 lines of test code |
| **Evidence** | `pywinauto-0.6.9/unittests/`; `OpenAdaptAI-OpenAdapt/packages/capture/tests/test_input_observer_windows.py`; D10 |

### T5-A - Final acceptance (closure gate)

| Field | Value |
|---|---|
| **Decision** | **ADOPT** the existing acceptance machinery; no code |
| **Upstream** | `src/sovereign_twin/acceptance/{scenario,gate}.py`, `docs/acceptance-report.md` |
| **Reused** | The gate and the report format |
| **Remains custom** | The T5-A record itself: thirteen invariants at E1 plus N1 to N5 at E3, with the three-valued N4 vocabulary |
| **Estimate** | 0 production lines |
| **Evidence** | `docs/phase1-implementation-plan.md` T5-A; document 5, section 6 |

### T10 - CI and acceptance wiring

| Field | Value |
|---|---|
| **Decision** | **ADOPT** the existing workflows |
| **Upstream** | `.github/workflows/windows.yml` (already `windows-2022`, Python 3.12, `pytest tests -q`), `release-gate.yml`, `acceptance.yml` |
| **Reused** | The runner, the Python setup and the gate plumbing |
| **Remains custom** | `pytest -m windows` wiring, the `windows_host_agent` capability, one acceptance scenario step |
| **Why no more reuse** | Nothing upstream wires our gate |
| **Estimate** | ≈50 to 70 lines, unchanged |
| **Evidence** | `.github/workflows/windows.yml:10,25,38` |

---

## 3. Where the custom volume actually changes

**Estimate, and the honest shape of it.**

| Area | Revision 5 (own code) | Revised (own code) | Delta |
|---|---|---|---|
| T0, T1, T2 | ≈150 to 240 | ≈150 to 240 | ~0 |
| T3, T4 | ≈340 to 390 | ≈340 to 390 | ~0 |
| **T5** | **≈480 to 560** | **≈370 to 470** | **−10 to −190** |
| T6, T7, T8 | ≈610 to 690 | ≈610 to 690 | ~0 |
| **T9** | **≈380 to 450** | **≈320 to 470** | **−60 to +90** |
| T10 | ≈50 to 70 | ≈50 to 70 | ~0 |
| **Total** | **≈2,010 to 2,400** | **≈1,890 to 2,335** | **−65 to −120 (−3 to −6%)** |
| Vendored code added | 0 | ≈350 to 450 | +350 to 450 |

Two things follow, and both should be said plainly:

1. **Reuse does not transform this phase.** It removes roughly 3 to 6 percent of the own code, and the slice it removes is the part most likely to contain a subtle, dangerous bug (input provenance and process death). That is a good trade; it is not a rewrite.
2. **The rest is contract work, and it should stay custom.** Tool schemas, verifiers, the grant, the lease and the classifier are the parts that make the system *ours* and auditable. Every upstream alternative for them is a second authority, which D4 forbids. A "maximum reuse" reading that pushes those out to a framework would reduce line count and increase risk.

The one place where the numbers are genuinely uncertain is T9, and D10 has closed it for now: the purpose-built target application stays, so the T9 line count is unchanged rather than reduced. If the owner ever reopens the sample fixture, roughly 80 to 100 lines of target application disappear and the tests shorten because the control tree is known.

---

## 4. Components that stay CUSTOM, and why each is defensible

| Custom component | Estimated lines | Why no upstream fits | What would change it |
|---|---|---|---|
| `WindowsBackend` protocol + `NullBackend` + errors | ≈120 | No provider-agnostic Python desktop protocol exists; HCU's is Go | A Python project publishing one under a permissive licence |
| Element refs and staleness | ≈120 | Refs are a safety contract tied to our verifiers and per-task namespacing | Nothing plausible |
| Session state machine | ≈80 | Five states, each transition a ledger event; a library would hide the events | A general FSM that emits domain events natively |
| Desktop lease | ≈60 | A stored single-holder row plus a DB constraint; no upstream concept | Nothing plausible |
| Owner availability grant | ≈90 | D6's model exists nowhere upstream; Windows-MCP's is the inverse | Nothing plausible within D6 |
| Worker protocol | ≈180 | One request at a time, JSON lines, terminable; ours by construction | Nothing plausible |
| Five tool schemas + handlers | ≈380 | The product surface | Nothing plausible |
| Five verifiers + `expect` | ≈150 | Verification asks the desktop, not the provider | Nothing plausible |
| Sensitive-action classifier | ≈120 | A second classifier is a second policy authority | Nothing plausible |
| Host CLI (≈80) and migration (≈30) | ≈110 | Two entry points and one additive table, by D5 | Folding into `build_app` if the owner approves |

---

## 5. The ten required attributes, per component

The brief asks for ten attributes for every component. Items 1 to 4 (existing implementations, exact files, evidence, missing functionality) are in each component's section above; items 5 to 10 are collected here so no component is missing one. Everything in the Windows column is unproven until E3, as section 9 of the audit says.

| Component | Windows 10 22H2 | Python 3.12 | Licence / dependency implication | Integration complexity | Maintenance / maturity | Security implication |
|---|---|---|---|---|---|---|
| T0 | Playwright is officially Windows 11+; practical 22H2 behaviour unknown | yes (1.66.1) | none new | none - a measurement | Playwright is actively maintained; the Windows 10 gap is upstream's | Browser only; the desktop is untouched |
| T1 | n/a (configuration) | all five pins support 3.12 | +3 packages (pywin32 PSF, comtypes MIT, psutil BSD-3); +1 vendored MIT directory at T5 | trivial | pywin32 and psutil are current; pywinauto's stable line is 18 months old | None by itself; the pins make the native gate reproducible |
| T2 | the gate itself | 3.12 on his machine | none | low - one script, one artifact | ours | Runs real input once, in an idle session, on his instruction |
| T3 | pywinauto claims it; unproven | yes | pywinauto BSD-3, imported lazily | medium - one seam, one translation layer | upstream, active but the stable release is old | Read path only; no input |
| T4 | inherits T3 | yes | none new | low | ours | Prevents acting on a moved control (the main "wrong click" risk) |
| T5 | pywin32 job/ts calls are documented for 22H2, unproven; the observer is unproven on 22H2 | all four pins support 3.12 | +psutil; +~400 vendored MIT lines with LICENSE and NOTICE; +win32job/win32ts from an existing dependency | **high** - process lifecycle, kills, job objects, orphan recovery, a detector only his machine can establish | ours plus one vendored module; the upstream observer is actively maintained and heavily tested, which is why it was chosen | The highest-risk component: a keyboard hook, real input on a live desktop, and a kill path. Mitigated by presence-only output, the grant, the lease and the job object |
| T6 | inherits T3/T5 | yes | none | medium - schemas are where an unusable API is born | ours | Defines what the model may ask for; `launch` is allowlisted and always approved |
| T7 | inherits T3 | yes | none | medium | ours | Makes "it worked" a claim about the desktop, not about the provider |
| T8 | n/a | yes | none | low | ours (Phase 0 policy is reused unchanged) | The only place risk is classified; a bug here over- or under-approves |
| T9 | the point of the task | yes | optional: a pywinauto sample `.exe`, pending a per-binary licence check | medium to high | pytest plus our suite | Runs real clicks and keystrokes on his machine; serial, marked, never in a shared session |
| T5-A | records E3 evidence | n/a | none | none | ours | The record that prevents a NOT REPRODUCIBLE from being read as a PASS |
| T10 | `windows-2022` runner, already in use | yes | none | low | upstream runners | CI must not be able to claim Windows 10 evidence |


---

## 6. Revision 7: Windows-MCP mapped to every Phase 1 component

The brief asks for a component-by-component answer to "what could Windows-MCP actually replace". The audit's Part II, section 16 gives the summary; this is the working table, with the source path each verdict rests on.

Repository state: `CursorTouch/Windows-MCP` at `1a45a3e` (2026-12-26). Python requirement `>=3.14`; the last 3.12 release is 0.8.5 (2026-08-01), which has `uia/`, `tree/` (with `ia2.py`), `watchdog/`, `vdm/` and `desktop/service.py`, but **no `desktop/control*`** - that arrived 2026-10-03 in commit `d2379de`.

| Component | Windows-MCP source | What it would do for us | Verdict | Blocker or cost |
|---|---|---|---|---|
| **T1** provider and configuration | `pyproject.toml` dependency set | Supply the provider and its pins | **DEFER** | 17 dependencies including `posthog` telemetry; it configures a provider we already have and pins |
| **T2** native smoke test | `tests/` (198 files) | Show what a Windows smoke test checks | **DEFER** | D11 requires five PASS checks of *our* provider on *his* machine; borrowed tests prove the upstream's assumptions |
| **T3** Windows backend | `desktop/service.py` (3,105 lines), `uia/` (14,261 lines, 8 files) | Replace `PywinautoBackend` with a richer UIA client | **REPLACE candidate, rejected** | Replaces the provider approved by D1 and adds a second UIA client (D12); it is Architecture C, not reuse |
| **T4** element refs and staleness | `tree/service.py:1293-1294` (`GetRuntimeId`), `cache_utils.py:288,300` (stale pruning) | Runtime-id identity and stale-subtree handling | **ADAPT (pattern only)** | Their ids are snapshot-scoped and not verifiable across reads, which A4 forbids; the identity fields are the ones we already take from pywinauto |
| **T5** worker lifecycle, containment and whole-job termination | none - no `CreateJobObject` anywhere; only `process.kill()`/`terminate()` (`process/service.py:126-154`) | Nothing | **CUSTOM - JUSTIFIED** | A14 and A18 have no upstream implementation in this repository. The pieces are pywin32 calls, but the ordering, the handle lifetime and the verification loop are ours |
| **T5** desktop ownership and availability | `desktop/control.py` (819 lines), `control_consent.py` (165), `control_overlay.py` (742) | An ownership state machine with takeover detection | **REJECT as policy** | Its model is idle-timeout plus a consent dialog, which D6 rejects (inactivity is not evidence) and D4 forbids (a parallel approval surface) |
| **T5** activity observation | `control_win32.py` (382), `control_hooks.py` (163) - **stdlib and ctypes only** | Hook-based physical-input detection with injected-input filtering (`control_hooks.py:94`) | **ADAPT (fallback to D8's choice)** | Reusable at 3.12 by vendoring, but duplicates the OpenAdapt observer D8 approved; keep as the fallback if that adaptation fails its conditions |
| **T6** tools and execution surface | `tools/` (15 modules) | A ready tool contract | **REJECT** | A second tool contract and a second authority; Phase 1 registers five `ToolSpec`s in the existing registry |
| **T7** verification and uncertain effects | `desktop/screenshot.py`, overlays | Screenshot and visual feedback | **DEFER** | Our verifiers ask the desktop; theirs ask their own state. Nothing to take |
| **T8** risk classification and approval | `control_consent.py` | A user prompt before acting | **REJECT** | A parallel approval mechanism (D4). `PolicyEngine` and `ApprovalService` remain the only authority |
| **T9** native testing | `tests/` (198 files, 20+ for control) | Test ideas for hooks, consent, idle waits, deadline races | **DEFER** | A reference, not a fixture; D10 keeps the purpose-built test app |
| **T10** CI and acceptance | none | Nothing | **DEFER** | The project's own `windows.yml` and acceptance gate are already in use |

**What a Python 3.14 upgrade would actually unlock:** only the rows marked **REJECT** or **REPLACE candidate** - the ownership subsystem, the consent surface, and the `uia`/`tree` layers. Every row marked **ADAPT** is available at 3.12 by vendoring stdlib-only files from the MIT repository, without touching the interpreter.

**Therefore:** the 3.14 question and the Windows-MCP question are the same question, and the owner answered both on 26 December 2026: Python 3.12 retained (D14), Windows-MCP not adopted (A16). The one thing that would change it is a decision to replace the provider - reopening D1 and D12 - which is an owner decision, not an audit finding.
