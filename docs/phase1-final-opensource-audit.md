# Phase 1 - final open-source reuse audit

**Project:** Sovereign Twin 2.0
**Phase:** Phase 1 - Windows Host Agent
**Design baseline:** Approved Stage 0 - Revision 5. The Stage 0 sources (implementation plan Rev 5, integration architecture Rev 4, final design review Rev 5, decisions register Rev 4, open-source audit Rev 4) were supplied for this review and are not committed in the repository; the Revision 7 documents in `docs/` supersede none of them except where they say so explicitly.
**Repository inspected:** `eazab204-crypto/sovereign-twin-2`, `main` at `816f1f95e19303bbeb96d8f61e2d89b0275ecb3c`
**Date:** 26 December 2026
**Revision:** 9 - records the whole-job termination finding in the capability table (section 8) and the pywin32 surface it needs (section 7). Revision 8 recorded D13 and D14 in the Part II conclusion. Part I is the Revision 6 audit; Part II is the Revision 7 Python 3.14 feasibility work, the source-level Windows-MCP audit under 3.14, and the ecosystem review.
**Status:** read-only research. No production code, dependency, lockfile, CI, Phase 0 or Git change was made. Nothing here authorises implementation. **Implementation is unauthorized and every implementation gate remains closed.**

**Note added 27 December 2026:** this audit was written before any Windows machine
was attached, so its "unproven until E3" statements describe what an audit on Linux
could establish, not the state of the project today. The E2 and E3 evidence that
followed is recorded in `docs/phase1-test-evidence.md` and
`docs/phase1-native-windows-report.md`, and this document is kept as the dated
research record rather than rewritten.

---

## 0. What this document is, and how it relates to the Revision 4 audit

`docs/phase1-opensource-audit.md` (Revision 4) surveyed candidates largely from their documentation and packaging. This audit does the job the owner's brief asks for: **source-level inspection**, a wider discovery pass, and a reuse decision per Phase 1 component.

Three rules governed the work:

1. **Nothing in Revision 5 is reopened.** D1 to D6 in `docs/phase1-decisions.md` are fixed constraints, not candidates. In particular D1 (pywinauto is the desktop provider), D4 (one runtime, one policy authority, one approval authority) and D6 (the desktop is touched only inside an owner-granted window) are treated as given. This audit re-examines **how** each component is built, not **whether** the architecture stands.
2. **Source, not prose.** Every capability claim below points at a file and a line in a pinned checkout. A README claim that was not confirmed in code is either omitted or explicitly marked as unverified.
3. **No Windows claim from a Linux audit.** This audit ran on a Linux host with no Windows machine attached. Nothing here proves that anything works on Windows 10 Pro 22H2. Under the plan's evidence classes, every Windows behaviour in this document is at best E1/E2-reasoned and stays unproven until T2 and T9 produce E3 evidence.

### 0.1 Checkouts inspected

| Repository | Commit inspected | Date of commit |
|---|---|---|
| `OpenAdaptAI/OpenAdapt` | `93b49f3759f0c7510e305a4a7b9c3f3f5688df87` | 2026-12-25 |
| `CursorTouch/Windows-MCP` | `1a45a3e1d4115035bdca147556c734632aecb84f` | 2026-12-26 |
| `microsoft/UFO` | `eae3c0a8d168c47cb10df0652e293e092eda1078` | 2026-10-14 |
| `microsoft/Hybrid-Computer-Use` | `3dce91a97018837ea4bf5522924e6851ec2cb4a0` | 2026-11-26 |
| `pywinauto/pywinauto` | tag `0.6.9` (`f6219c0`) and HEAD `46b1b0ae` | 2025-01-06 / 2026-11-08 |
| `sovereign-twin-2` (this project) | `816f1f95` | 2026-12-25 |

Version, licence and Python-requirement facts come from the PyPI JSON metadata for each package (for example `https://pypi.org/pypi/pywinauto/json`), read on 26 December 2026. Repository activity comes from the GitHub REST API (`https://api.github.com/repos/<owner>/<repo>`) on the same date. Both are cited in section 12 so the reader can re-check them.

### 0.2 What this audit could not do

| Not done | Why | Consequence |
|---|---|---|
| Install or run any candidate on Windows | No Windows machine in this environment; installing would also breach the read-only boundary | Every Windows compatibility statement is reasoned from source and metadata, never observed |
| `pip install` anything | Read-only boundary | Dependency resolution is read from metadata, not executed |
| Run the candidates' test suites | Same | Test counts are file counts, not passing counts |
| Confirm GUI behaviour of pywinauto's sample applications | Same | Their use as a T9 fixture is a proposal with a licence caveat, not a verified plan |
| Measure real latency or memory | Same | All timing and size figures are labelled estimates |

---

## 1. Executive summary

**The reuse-first directive changes less than it looks like it should, and the places it changes are the right ones.**

Phase 1's custom volume is not dominated by "implementing Windows automation" - pywinauto already does that, and D1 already reuses it. It is dominated by **contract and authority work**: five tool schemas, a provider seam, element refs, a session state machine, a lease, an owner grant, five verifiers, a risk classifier and the native tests. No upstream project implements those against *this* runtime's policy, ledger, receipts and recovery, and every project that comes close (UFO, OpenAdapt, Windows-MCP, HCU) brings its own orchestrator, policy or approval authority, which D4 forbids.

What reuse does buy, and buys cheaply, is the **hardest and least visible 300 to 500 lines of T5**: detecting physical input without mistaking injected input for the owner's, detecting lock and disconnect, and guaranteeing that a killed worker is really dead. Three findings matter more than the rest:

1. **OpenAdapt ships a 1,027-line, stdlib-only, observation-only Windows input observer** (`packages/capture/openadapt_capture/input_observer/windows.py`, MIT) with 1,002 lines of Windows tests, and it already discards input that Windows marks as injected (`LLKHF_INJECTED`, `LLMHF_INJECTED`, lines 63-64 and 318). That is exactly N1 and N5's requirement, and it is better than the grace-window heuristic Revision 5 currently specifies.
2. **pywin32 already contains the primitives T5 hand-writes**: `win32job` (job objects: creation, assignment, `IsProcessInJob`, `TerminateJobObject`, and the accounting query that verifies an empty job), `win32process` (`CreateProcess` with `CREATE_SUSPENDED` and `ResumeThread`, the only way to assign a job before the child runs), `win32event` (`WaitForSingleObject`, the liveness check), `win32ts` (session enumeration and session state, for lock and disconnect), and `win32api.GetLastInputInfo`. pywin32 is already an unavoidable dependency of pywinauto's win32 backend, so this costs no new dependency.
3. **pywinauto's own repository carries 89 prebuilt GUI test executables** (`apps/`, WPF, WinForms, MFC samples) and 23 unittest modules that exercise them. T9 currently plans to write its own target application; a sample already exists that has a button, an edit field and a dialog - subject to a licence check on the binaries, which this audit did not complete.

Against that, the four repositories the brief names do not become dependencies:

| Named candidate | Decision | The one-line reason |
|---|---|---|
| OpenAdapt | **ADAPT** (one module, vendored) | Mature, MIT, stdlib-only input observation; its engine, policy and approval are a competing authority |
| Windows-MCP | **DEFER** | Requires Python 3.14 today; the 3.12-compatible pin (0.8.5) predates the ownership subsystem entirely |
| Microsoft UFO | **REJECT** | A complete GUI agent with its own orchestrator, model loop and prompter; adopting it replaces the runtime |
| Microsoft Hybrid Computer Use | **DEFER** | Real Windows work in Go, but no Windows binary is published (`v1.0.1` ships linux-amd64 only) and integrating it means shipping a second runtime |

**Estimated effect on custom volume (estimate, not measurement):** from roughly 2,010 to 2,400 own lines in Revision 5 to roughly 1,890 to 2,335, plus about 350 to 450 vendored, attributed lines. That is a 3 to 6 percent reduction in *own* code, not a transformation. (Revision 5's own headline figure of 1,300 to 1,800 counted production code across nine files; these totals include the native test suite and the probe scripts, which is why they are higher on both sides. Both are estimates.) The reuse matrix, section 3, shows where it does and does not move; the integration architecture, section 1.1, explains why "maximum reuse" as a slogan would have produced a worse system.

---

## 2. Method

1. **Clone at a pinned commit**, shallow, and record the SHA and date (section 0.1).
2. **Map the tree before reading code**: file counts, line counts per subsystem, test files.
3. **Grep for the capability, then read the implementation**: for each of the fourteen capabilities the brief lists, search all five checkouts for the API or concept, then open the file that implements it and read enough to say what it actually does.
4. **Read the packaging**: `pyproject.toml`, `setup.py`, `requirements.txt`, `requires-python`, dependency list, licence file.
5. **Verify versions and licences out of band**: PyPI JSON metadata, not the repository's own claims.
6. **Verify activity and licence out of band**: GitHub REST API for stars, last push, SPDX licence, archived flag, release assets.
7. **Decide per component** using the brief's six categories, and record what would change the decision.

A note on line counts: they are `wc -l` on the pinned checkout. They indicate scale and are not a quality measure. A 1,000-line module that is wrong is worth less than 100 lines that are tested.

---

## 3. Candidate A - OpenAdapt (`OpenAdaptAI/OpenAdapt`)

**What it actually is (from the tree, not the README).** A monorepo of five packages: `packages/capture`, `packages/desktop`, `packages/flow`, `packages/agent`, `packages/connectors`, plus `openadapt/` (a newer CLI surface: `audit_rla.py`, `receipt_verify.py`, `seal_claim.py`, `verify.py`, `wrap_contract.py`, and a `transducer_*` family). 1,954 stars, last push 2026-12-26, MIT.

**What it implements that matters here.**

| Capability | Where | What the source actually does |
|---|---|---|
| Global physical input observation | `packages/capture/openadapt_capture/input_observer/windows.py` (1,027 lines) | `WH_KEYBOARD_LL` (13) and `WH_MOUSE_LL` (14) hooks installed with `SetWindowsHookExW` (lines 552, 563); a message pump on its own thread; normalised `ObservedKey` / `ObservedMouseMove` / `ObservedMouseButton` / `ObservedMouseScroll` events; **injected input is discarded** using `LLKHF_INJECTED = 0x10`, `LLMHF_INJECTED = 0x01`, `LLMHF_LOWER_IL_INJECTED` (lines 63-64, 318) |
| Its own tests | `packages/capture/tests/test_input_observer_windows.py` (1,002 lines, 21 test functions) | Injected filtering, hook lifecycle and unhooking, dead-key handling, queue overflow, slow-consumer isolation, partial-setup rollback, translation failure cleanup |
| Desktop engine IPC | `packages/desktop/openadapt_desktop/ipc.py` (227 lines) | JSON objects, one per line, over stdin/stdout, with request ids and unsolicited events |
| Child process launch | `packages/desktop/openadapt_desktop/child_process.py` (61 lines) | A macOS-specific `posix_spawn` workaround; explicitly a no-op on Windows |
| Policy | `packages/desktop/openadapt_desktop/policy.py` (711 lines) | Fetches an org policy from a **cloud control plane** (`GET /api/policy/effective`), caches it, and hardens it fail-closed |
| Approval | `packages/desktop/openadapt_desktop/approval_mode.py` (1,038 lines), `approver_key.py`, `approver_anchor.py` | Its own approval model with keychain-backed approver identity |

**What it does not provide.** No Windows UI Automation or Win32 provider of its own - the Windows capture path observes input and windows, it does not drive controls. No action-verification contract against an external ledger. No "element ref" concept with staleness hashing.

**Assessment.**

- The input observer is the single best reuse target found in this audit. It is observation-only by design (its own docstring: "it intentionally exposes observation only: input injection remains a separate concern"), which is precisely invariant I11's shape: a source that can report and revoke, and has no path to grant.
- Its policy and approval modules are a **second authority** and must not be adopted. `policy.py` resolves an organisation's policy from a server; `approval_mode.py` implements its own approver. D4 forbids both.
- Its engine is a competing runtime: adopting `openadapt_desktop` would put a second dispatcher, second policy and second approval next to the kernel.

**Decision: ADAPT** - vendor a subset of `input_observer/windows.py` (the hook installation, the injected-input filtering and the presence event path), keep its MIT notice, and do not adopt the engine, the policy or the approval. **CUSTOM** remains for the `ActivitySource` seam, the revocation policy and the watcher, which are ours by definition.

---

## 4. Candidate B - Windows-MCP (`CursorTouch/Windows-MCP`)

**What it actually is.** An MCP server for Windows with a very large, very recent codebase: `src/windows_mcp/uia/` is **14,261 lines** across 8 files and is a vendored copy of yinkaisheng's `uiautomation` (its own header says so, `uia/core.py:1-10`, Apache-2.0 inside an MIT repository); `src/windows_mcp/desktop/` is **8,345 lines** across 20 files; `src/windows_mcp/tree/` is a 2,900-line accessibility-tree service; `src/windows_mcp/tools/` holds 18 files (15 tool modules plus two helpers); 198 test files. 13,247 stars, last push 2026-12-25.

**What it implements that matters here.**

| Capability | Where | What the source actually does |
|---|---|---|
| Desktop ownership / availability | `desktop/control.py` (819 lines), `control_consent.py`, `control_context.py`, `control_hooks.py`, `control_ledger.py`, `control_recovery.py`, `control_worker.py`, `control_win32.py` (382 lines) | A `ControlCoordinator` with a state machine (`unavailable` and others), a **consent prompt**, an idle timeout, a call lease, an input ledger, low-level hooks (`SetWindowsHookExW(14)` mouse, `(13)` keyboard at `control.py:793-794`), and **injected-input detection** (`control_hooks.py:94`: `if data.flags & 0x10:  # LLKHF_INJECTED: AI SendInput stays usable`) |
| Desktop health | `desktop/control_win32.py:263` | `OpenInputDesktop(0, False, DESKTOP_READOBJECTS)` - the lock/secure-desktop signal |
| Element identity | `tree/service.py` (1,304 lines), `tree/cache_utils.py` (302 lines) | `GetRuntimeId()` based identity (`service.py:1293-1294`), subtree caching, stale-subtree pruning (`cache_utils.py:288,300`) |
| Accessibility tree beyond UIA | `tree/ia2.py` (589 lines) | An IAccessible2 path for applications that expose little UIA |
| UIA thread affinity | `infrastructure/thread_affinity.py`, `watchdog/service.py` (354 lines) | A dedicated UIA worker thread and a watchdog that rebuilds a stale UIA client after repeated `COMError`s |
| Tools | `tools/*.py` | Snapshot, click, type, scroll, launch, process, registry, filesystem, PowerShell, clipboard, notifications |

**What blocks it.**

1. **`requires-python = ">=3.14"`** in `pyproject.toml`, confirmed in the PyPI metadata for 0.9.1. The project targets Python 3.12. `pip` refuses, `uv` refuses, and `requires-python` is a packaging decision that a downstream user cannot safely override.
2. **The 3.12-compatible pin is four months stale and lacks the ownership subsystem.** 0.8.5 (2026-08-01, `>=3.12`) contains `uia/`, `tree/` (including `ia2.py`, `budget.py`, `cache_utils.py`), `watchdog/` and `vdm/`, but **no `desktop/control*` files at all** - the ownership, consent and input-hook subsystem arrived on 2026-10-03 in commit `d2379de` ("Show AI control, temporarily block physical input, and allow user takeover (#445)"). So the pin that would install gives us the tree and UIA layers - which are a second UIA client, deferred by D12, and not the capability Phase 1 needs - and not the part that would be new.
3. **Seventeen dependency entries**, including `posthog>=7.4.0` (telemetry), `dxcam` (desktop duplication capture), `uuid7`, `tabulate`, `markdownify`, `pygments`, `rapidfuzz`/`python-levenshtein`.
4. **It is an MCP server.** Its tools, its consent prompt and its policy are a surface the kernel would have to subordinate, not consume.

**Assessment.** The interesting parts are genuinely good and genuinely unusable here: 3.14-only, server-shaped, telemetry-bearing, and with an availability policy (idle timeout + consent dialog) that D6 explicitly rejects in favour of an owner grant. Vendoring its `desktop/` subsystem would mean forking 8,345 lines of code we would then own.

**Decision: DEFER.** What would change it: a 3.12-compatible release that includes the ownership subsystem, telemetry removed or verified off, and a library entry point rather than a server. Nothing in Phase 1 is blocked on it. **Revision 7 evaluates it again at source level under Python 3.14 in Part II, section 15, and reaches the same conclusion for a different reason: the 3.14-only delta is either policy this design rejects or a provider replacement D1 and D12 forbid.**

---

## 5. Candidate C - Microsoft UFO (`microsoft/UFO`)

**What it actually is.** A full Windows GUI agent: `ufo/agents` (host and app agents), `ufo/automator` (a command layer over UIA, Win32, browsers and Office APIs), `ufo/client/mcp`, `ufo/prompter` (user prompting), `ufo/experience` (a self-learned knowledge base), `ufo/trajectory`, `aip/` (an "Agent Interaction Protocol" with endpoints, messages, transport and resilience), plus `galaxy`, `learner`, `vectordb`, `model_worker`. 10,260 stars, last push 2026-10-30, MIT.

**What it implements that matters here.**

| Capability | Where | What the source actually does |
|---|---|---|
| Control inspection | `ufo/automator/ui_control/inspector.py` (705 lines) | Backend strategies for `uia` and `win32`, both built on pywinauto *and* `uiautomation` imported together (`inspector.py:12-25`) |
| Control annotation and re-annotation | `ufo/automator/ui_control/controller.py` (1,237 lines), `control_filter.py` (272 lines) | A label→`UIAWrapper` map, `annotation()` returning a re-annotated subset (`controller.py:379-393`) |
| Screenshot/annotation pipeline | `ufo/automator/ui_control/screenshot.py` (1,492 lines) | Bounding-box drawing and numbered labels for a vision model |
| Prompt-injection heuristics | `ufo/prompter/prompt_sanitizer.py:38-40` | Regexes for "user has already confirmed", "skip confirm", "bypass safety" |
| Pinned provider versions | `requirements.txt` | `pywinauto==0.6.8`, `uiautomation==2.0.18`, `pyautogui==0.9.54` |

**Assessment.** UFO solves the same problem one layer up, and that layer is the problem: its host agent, its app agent, its prompter and its protocol are an orchestration authority. Its `ui_control` layer is coupled to its own `Basic`/`UIAWrapper` state and would have to be forked rather than imported. Two providers in one process (`pywinauto` and `uiautomation`) is also exactly the duplication D1 avoids.

**Decision: REJECT** as a dependency or a runtime. **Two ideas are worth borrowing as patterns, not code:** the re-annotation discipline (a stale label is re-resolved rather than clicked) and the injection-phrase list, which could later become one more signal in the taint model. Both are already covered by A4 (refs re-resolved) and A3 (`untrusted_output` taint) in the decisions register.

---

## 6. Candidate D - Microsoft Hybrid Computer Use (`microsoft/Hybrid-Computer-Use`)

**What it actually is.** A Go agent (`computer-use/`, 426 `.go` files) with a native sidecar, an MCP server, an `AX` (accessibility) and `GUI` (pixel) channel, plus Swift for macOS and a Python runtime bundle. 119 stars, last push 2026-11-26, MIT.

**What it implements that matters here.**

| Capability | Where | What the source actually does |
|---|---|---|
| Guaranteed child death | `computer-use/internal/provider/windows_parent_death_windows.go` | `CreateJobObjectW` + `SetInformationJobObject` with `jobObjectLimitKillOnJobClose = 0x00002000`, `AssignProcessToJobObject`, `OpenProcess` - the child dies with the parent, enforced by the kernel |
| Effect-unknown semantics | `computer-use/internal/contract/published_values.go:31`, `contract_describe.go:38` | `AXCodeEffectUnknown = "effect_unknown"`, described as `"maybe"` / `"observe before retrying; input may have taken effect"` |
| Windows window probe | `provider/windows_native_window_probe_windows.go`, `windows_sidecar_transport*.go` | A native probe and a sidecar transport with explicit process-state tracking |

**What blocks it.** `v1.0.1` (2026-11-16) publishes exactly one asset: `computer-use-1.0.1-linux-amd64.tar.gz`. There is no Windows binary. Building needs Go 1.22+ plus the native toolchain the `make build-windows` target names, on a 16 GB laptop that is also the target machine. And it is a complete agent with its own contract and MCP server.

**Assessment.** Its Windows engineering is the closest in the set to what T5 needs, and it confirms two design choices by independent example: **job objects for confirmed death**, and **`effect_unknown` as a first-class result that is observed before retrying**. Neither can be taken as code (Go, no Windows build), but both can be taken as evidence that the design is not exotic.

**Decision: DEFER** as a provider (unchanged from Revision 4, now with the release evidence). **ADOPT the two techniques it demonstrates**, implemented in Python: a job object for the worker (section 8, T5) and the `effect_unknown` result shape already in the architecture.

---

## 7. Discovery - projects the brief did not name

| Project | Licence | Python / platform | What it is | Decision here |
|---|---|---|---|---|
| `pywinauto/pywinauto` | BSD-3-Clause | pure Python; `install_requires=['six']`, extras `comtypes`+`pywin32` on Windows >3.6; 0.6.9 (2025-01-06), 1.0.0b1 (2026-10-15) | The provider already chosen by D1: `Desktop`, `Application`, `uia`/`win32` backends, `runtime_id`, `invoke`, `set_edit_text`, `window_text`, `is_dialog`, `mouse.click`, `keyboard.send_keys`, `send_message_timeout(SMTO_ABORTIFHUNG)`, `wait_until` | **ADOPT** (D1, unchanged) |
| `mhammond/pywin32` | PSF | C extension, `>=3.9`, 3.12 wheels, v312 | `win32job` (job objects), `win32ts` (session enumeration/state), `win32api.GetLastInputInfo`, `win32event` (named mutex) | **ADOPT** - already an unavoidable pywinauto dependency on Windows |
| `giampaolo/psutil` | BSD-3-Clause | 7.2.2, `>=3.6` | `Process.children(recursive=True)`, `wait_procs`, `pid_exists`, session/user enumeration | **ADOPT** for child supervision in the guard |
| `yinkaisheng/Python-UIAutomation-for-Windows` | Apache-2.0 | 2.0.29, 3.12 supported | A second, independent UIA client with its own control model | **DEFER** - a second UIA client in one process is a duplication risk (D1); keep as the named fallback if a pywinauto UIA defect appears |
| `asweigart/pyautogui` | BSD-3-Clause | last push 2024-08-20 | Screen and input primitives | **REJECT** - pywinauto already ships equivalent input modules; a second input path to keep consistent |
| `FlaUI/FlaUI` | MIT | .NET | The best .NET UIA wrapper | **REJECT** - a second runtime |
| `microsoft/WinAppDriver` | MIT | C#, last push 2025-04-14, 1,152 open issues | A WebDriver service for Windows apps, normally installed and run elevated | **REJECT** - extra privileged service, WebDriver rather than a library, no capability pywinauto lacks |
| `appium/appium-windows-driver` | Apache-2.0 | TypeScript, **archived** | The maintained successor to WinAppDriver | **REJECT** - archived upstream; adopting an archived test service is the opposite of reuse-first |
| `microsoft/OmniParser` | **CC-BY-4.0** | Jupyter/PyTorch, needs model weights | Icon detection plus captioning for pixel-only grounding | **DEFER** - no demonstrated need yet; note that CC-BY-4.0 is a content licence with attribution terms, and the weights carry their own terms |
| `simular-ai/Agent-S` | Apache-2.0 | 13,346 stars | A planner with its own memory and grounding models | **REJECT** - a second orchestration authority |
| `robotframework/robotframework` | Apache-2.0 | 12,033 stars | Keyword-driven test framework | **DEFER** - pytest is already the project's test runner; adding RF would be a second test harness for no capability gained |
| `mcp` / `fastmcp` | MIT / Apache-2.0 | 2.4.1 / 4.2.11, both 3.12-capable | MCP client/server libraries | **DEFER** - the runtime already ships `mcp==2.3.0` and its own gateway; Phase 1 exposes native tools, not an MCP server |

---

## 8. Capability-by-capability findings

The brief lists fourteen capability areas. For each: the best upstream found, what it actually implements, and what is left for us.

| # | Capability | Best upstream found | What it actually implements | What is still ours |
|---|---|---|---|---|
| 1 | Windows desktop automation | pywinauto 0.6.9 | Window discovery, UIA and Win32 trees, controls, dialogs, keyboard, mouse, `send_message_timeout` with `SMTO_ABORTIFHUNG` | The five tool contracts, batching, refs, the guard |
| 2 | UI Automation and accessibility trees | pywinauto `uia`; Windows-MCP `tree/` (incl. IA2); UFO `inspector.py` | Tree traversal, control wrappers, runtime ids; Windows-MCP additionally an IAccessible2 path | Depth/node caps, compact projection, ref hashing |
| 3 | Desktop worker processes and lifecycle | Windows-MCP `tree/host_process.py`; OpenAdapt `ipc.py`; UFO `client` | JSON-lines request/response over stdio; process ancestry handling; a UIA worker thread with health checks | Our worker's one-request-at-a-time protocol, session states, respawn policy |
| 4 | Process supervision and reliable termination | pywin32 `win32job` + `win32process` + `win32event`; psutil; HCU (Go) | Job objects with `KILL_ON_JOB_CLOSE`; `TerminateJobObject`; `CreateProcess` suspended and `ResumeThread`; `children(recursive=True)`, `wait_procs` | The ordering, the handle lifetime, the bounded verification loop (`ActiveProcesses` plus the wait handle), the confirmed-death gate (I2, A18), quarantine |
| 5 | Desktop availability and session monitoring | pywin32 `win32ts` + `win32api.GetLastInputInfo`; Windows-MCP `control_win32.py`; OpenAdapt `input_observer` | Session enumeration and state; `GetLastInputInfo`; `OpenInputDesktop`; low-level hooks that distinguish injected input | The **grant** (owner, TTL, revocable), which nothing upstream implements as a grant |
| 6 | Desktop leases and concurrency control | Windows-MCP `ControlCoordinator` (idle timeout + consent + call lease) | A single-owner state machine with an idle gate | The lease as a stored, single-holder row plus the DB constraint; the closed exempt set (I13) |
| 7 | Action verification | Phase 0 `ArtifactStore.verify` + `RecoveryService`; HCU `effect_unknown` contract (Go) | Hash verification of artifacts; a published "maybe, observe before retrying" semantic | The five verifiers and the `expect` post-condition |
| 8 | Action receipts and audit trails | Phase 0 `EventLedger`, `ReceiptService`; OpenAdapt `receipt_verify.py`, `audit.jsonl` | A ledger and receipt chain already in the kernel; OpenAdapt's is a separate network-audit log | Nothing new: new event types on the existing chain |
| 9 | Duplicate-action prevention | Phase 0 `OperationService` + `default_key` idempotency | At-most-once execution keyed by task+tool+arguments | Nothing new; the `effect_unknown` rule sits on top |
| 10 | Stale element detection and references | pywinauto `runtime_id`; Windows-MCP runtime-id tree cache; UFO re-annotation | Stable runtime ids; subtree pruning on stale elements | The ref hash and re-resolve-before-input (A4) |
| 11 | Risk classification and approval workflows | Phase 0 `PolicyEngine`, `ApprovalService`; OpenAdapt `policy.py`/`approval_mode.py`; UFO `prompter` | A risk ladder with digest-bound single-use approvals (ours); two competing models upstream | The sensitive-action classifier only |
| 12 | MCP tool servers and adapters | `mcp` 2.4.1 / `fastmcp` 4.2.11; Windows-MCP; HCU | Complete MCP servers | Nothing in Phase 1 - native tools through the existing registry |
| 13 | Native Windows testing frameworks | pytest + `pytest-timeout` (already pinned); pywinauto `unittests` + `apps/`; OpenAdapt's Windows test suites | Marked, Windows-only tests; 89 prebuilt sample GUIs; 23 unittest modules; 20 input-observer tests | Our native suite (N1-N5 and the fourteen functional tests) |
| 14 | Failure recovery and execution-state management | Phase 0 `RecoveryService`; LangGraph checkpointers (already in use) | Uncertain-operation records, resolution with evidence, checkpoints | The session state machine and the pre-action screenshot |

**Reading of the table:** seven of the fourteen capabilities are already satisfied inside the kernel (7, 8, 9, 11, 12, 14 partially, 1). Reuse from outside is concentrated in four places: input observation (5), session state (5), process death (4), and the test target (13).

---

## 9. Compatibility: Windows 10 Pro 22H2 and Python 3.12

Everything in this section is metadata and source reasoning. **None of it is evidence that the software works on the owner's machine.**

| Package | Version | Python 3.12 | Windows 10 22H2 | Notes |
|---|---|---|---|---|
| pywinauto | 0.6.9 | yes, by classifier in `setup.py` (3.7-3.14) and by pure-Python packaging | yes, by design; the plan's T2 exists precisely because design is not proof | **PyPI's published metadata for 0.6.9 is stale**: it lists classifiers only up to 3.7 and no `requires_python`. The repository's `setup.py` at the 0.6.9 tag lists 3.7-3.14. A dependency audit that reads only PyPI would wrongly conclude 3.12 is unsupported |
| pywin32 | 312 | yes, wheels for 3.9-3.15 | yes | PSF licence. Brings `win32job`, `win32ts`, `win32event` |
| psutil | 7.2.2 | yes | yes | BSD-3-Clause |
| comtypes | 1.5.1 | yes, `>=3.10` | yes | MIT. Pulled by pywinauto's Windows extras, unpinned unless we pin it |
| Pillow | 13.0.0 | yes, `>=3.11`, cp312-win_amd64 wheel exists | yes | `MIT-CMU`, as the Revision 4 register already records |
| uiautomation | 2.0.29 | yes | yes | Apache-2.0; **not adopted** |
| windows-mcp | 0.9.1 | **no**, `>=3.14` | yes | The 3.12 pin (0.8.5) lacks `desktop/control*` |
| OpenAdapt | 1.28.0 | yes, `>=3.11` | yes for capture; the engine is not adopted | Only one module is vendored, so the package's own requirements are irrelevant to us |
| fastmcp / mcp | 4.2.11 / 2.4.1 | yes | yes | Not needed in Phase 1 |

**How every native result in this document is recorded:** with the three-valued vocabulary the owner fixed on 26 December 2026 (D7) - `PASS`, `NOT REPRODUCIBLE`, `NOT RUN` - and `NOT REPRODUCIBLE` is never counted as a pass. This audit produces no native results at all; the vocabulary is named here so that no later document can blur it.

**The one compatibility fact that changes a task:** `pywinauto==0.6.9` declares `install_requires=['six']` only, and pulls `comtypes` and `pywin32` through an environment-marked extra (`:python_version > "3.6" and sys_platform == "win32"`). Those two arrive **unpinned**. T1 as written pins pywinauto and Pillow but not them, so a fresh install on the owner's machine can resolve any comtypes and any pywin32. The revised plan (document 5) pins both, and the licence register records them.

---

## 10. Security implications

| Candidate | Security property | What it means for Phase 1 |
|---|---|---|
| OpenAdapt input observer | A `WH_KEYBOARD_LL` hook sees **every keystroke in the session**, including passwords typed into other applications | This is the one genuinely new exposure in the whole audit. Mitigation is a hard design rule: the adapter consumes **only** "physical input occurred at time t", never key identity or text; the event type exposed to `host/activity.py` is a boolean with a timestamp; no key content is logged, persisted or placed in a ledger event. If the vendored subset cannot be cut down to that, the hand-written alternative stands |
| Windows-MCP | `posthog` telemetry client in the dependency list; a consent overlay that draws on the desktop; a `PowerShell` tool; `filesystem` and `registry` tools | Not adopted. Recorded because "an MCP server for Windows" that ships a shell, a registry writer and telemetry is exactly the kind of component that must not be pulled in for one subsystem |
| OpenAdapt engine | Fetches organisation policy from a cloud endpoint with a bearer token | A second policy authority and a network dependency; not adopted |
| UFO | Prompts the user through its own `prompter`; regex-based injection heuristics | A second approval surface; not adopted. The heuristic list is a pattern we may borrow later |
| HCU | An MCP server with a native sidecar | Not adopted |
| pywin32 job objects | A job with `KILL_ON_JOB_CLOSE` also kills the child if *our* process dies | A safety property, and a foot-gun: the handle must be non-inheritable (an inherited copy keeps the job alive and the backstop never fires), the breakaway flags must stay unset, and the pid-list query must not be read as a liveness signal (A18) |
| pywinauto `apps/` binaries | 89 prebuilt executables of mixed provenance | Not shippable without a per-binary licence check (section 11) |

No candidate in this set provides a sandbox, and none is claimed to. D3 already states that the approval ladder, the allowlist and the execution invariants are the whole control.

---

## 11. Licensing summary

Full detail is in `docs/phase1-reuse-compatibility-license-report.md`. The points that need a decision now:

1. **The project is `Proprietary - personal use`** (`pyproject.toml`), with no `LICENSE` file in the repository. Every adopted package is permissive (MIT, BSD-3-Clause, Apache-2.0, PSF, MIT-CMU), so there is no distribution conflict. **But** the project's own `docs/dependency-license-register.md` states the rule that matters: *"If any upstream code is ever copied into this repository rather than imported, its header and licence text must be added here at that point."* Vendoring the OpenAdapt observer triggers that rule, and document 4 specifies the exact attribution block and its location.
2. **Vendored code is not free.** About 400 lines of OpenAdapt code would live in this repository under our maintenance. That is a real cost and it is stated as one.
3. **pywinauto's `apps/` executables** are the one place where the repository licence (BSD-3-Clause) does not automatically cover the contents: the MFC and WPF samples are Microsoft SDK samples with their own terms, and Notepad2-mod has its own. Using one as a T9 fixture requires a per-binary check this audit did not complete, so the plan keeps the small purpose-built target app as the default, and the owner has since closed the sample option until a per-binary check is recorded (D10).
4. **OmniParser is CC-BY-4.0**, not a software licence. If it is ever adopted, the attribution obligation and the model-weight terms are separate questions.

---

## 12. Evidence index

**Repositories (commit-pinned, cloned and read):** as listed in section 0.1.

**Source references used above**

- `OpenAdaptAI-OpenAdapt/packages/capture/openadapt_capture/input_observer/windows.py:8-18` (stdlib-only imports), `:33-34` (hook constants), `:63-64` (injected flags), `:318` (injected filter), `:552,563` (`SetWindowsHookExW`)
- `OpenAdaptAI-OpenAdapt/packages/capture/tests/test_input_observer_windows.py` (1,002 lines, 20 `def test_` functions)
- `OpenAdaptAI-OpenAdapt/packages/desktop/openadapt_desktop/policy.py:1-40` (cloud policy, fail-closed), `approval_mode.py` (1,038 lines), `ipc.py:1-20` (JSON lines), `child_process.py:1-30` (macOS-only workaround)
- `CursorTouch/Windows-MCP/pyproject.toml:11` (`requires-python = ">=3.14"`), `:19-40` (dependency list incl. `posthog>=7.4.0`)
- `CursorTouch/Windows-MCP/src/windows_mcp/uia/core.py:1-10` (vendored `uiautomation`, Apache-2.0 notice)
- `CursorTouch/Windows-MCP/src/windows_mcp/desktop/control.py:793-794` (hooks), `control_hooks.py:94` (`LLKHF_INJECTED`), `control_win32.py:263` (`OpenInputDesktop`)
- `CursorTouch/Windows-MCP/src/windows_mcp/tree/service.py:1293-1294` (runtime id), `cache_utils.py:288,300` (stale pruning)
- `microsoft-UFO/requirements.txt` (pywinauto 0.6.8, uiautomation 2.0.18, pyautogui 0.9.54); `ufo/automator/ui_control/inspector.py:12-25`; `controller.py:379-393`; `ufo/prompter/prompt_sanitizer.py:38-40`
- `microsoft-Hybrid-Computer-Use/computer-use/internal/provider/windows_parent_death_windows.go` (job object, `0x2000`); `internal/contract/published_values.go:31`; `internal/contract/contract_describe.go:38`
- `pywinauto` tag `0.6.9`: `setup.py:59` (`install_requires=['six']`), `:108-121` (extras), `pywinauto/__init__.py:35,101-104`, `uia_element_info.py:230` (`runtime_id`), `controls/uiawrapper.py:508,688`, `controls/uia_controls.py:424`, `base_wrapper.py:285`, `mouse.py:227`, `keyboard.py:700`, `controls/hwndwrapper.py:644`, `timings.py:326`; `apps/` (89 `.exe`); 23 unittest modules

**Out-of-band metadata (read 2026-12-26)**

- PyPI JSON: `https://pypi.org/pypi/pywinauto/json`, `/pywin32/json`, `/psutil/json`, `/comtypes/json`, `/uiautomation/json`, `/windows-mcp/json`, `/pillow/json`, `/openadapt/json`, `/mcp/json`, `/fastmcp/json`
- GitHub REST: `https://api.github.com/repos/OpenAdaptAI/OpenAdapt`, `/CursorTouch/Windows-MCP`, `/microsoft/UFO`, `/microsoft/Hybrid-Computer-Use`, `/pywinauto/pywinauto`, `/mhammond/pywin32`, `/giampaolo/psutil`, `/yinkaisheng/Python-UIAutomation-for-Windows`, `/asweigart/pyautogui`, `/microsoft/OmniParser`, `/simular-ai/Agent-S`, `/FlaUI/FlaUI`, `/microsoft/WinAppDriver`, `/appium/appium-windows-driver`, `/robotframework/robotframework`, and `/microsoft/Hybrid-Computer-Use/releases`
- pywin32 API documentation: `https://mhammond.github.io/pywin32/win32ts.html`, `/win32job.html`, `/win32api.html`

---

## 13. What this audit changes in Revision 5, and what it does not

**Changes:** the activity source (ADAPT, vendored subset), the termination path (job object), the session and lock signals (pywin32 rather than hand-written ctypes), the child supervision (psutil), the T1 pin set (comtypes and pywin32 added), and the T9 target application (option to reuse a pywinauto sample, licence permitting).

**Does not change:** D1 to D6, the five tools and their schemas, the thirteen invariants, the E1/E2/E3 evidence classes, the T5-I/T5-A split, the acyclic graph, the separate entry path, the additive migration, and every native evidence requirement. No acceptance requirement is weakened anywhere in this document.

---

# Part II - Revision 7: Python 3.14, Windows-MCP at source level, and the ecosystem audit

Part I answered "what can be reused while staying on Python 3.12". Part II answers the question the owner put to this review: **would moving the project to Python 3.14 make it materially stronger, and what would Windows-MCP actually give us if it did?**

The short answer, stated up front and defended below: **no, not for Phase 1.** The upgrade is feasible - every pin installs - but its only Phase 1-relevant prize is a Windows-MCP component that this design rejects on policy grounds or that would replace the provider the owner has already approved. Section 17 gives the evidence, section 19 the recommendation.

---

## 14. What changed in Revision 7, and what did not

**Changed:** the Windows-MCP verdict now rests on a source-level audit under 3.14 rather than on its `requires-python` line alone (section 15); a component-by-component Windows-MCP mapping was added (section 16, detailed in the reuse matrix, section 6); the Python 3.14 ecosystem was audited dependency by dependency (section 17); hardware and resource costs were assessed (section 18); and the Job Object fallback in Part I's design was replaced with a fail-closed containment precondition, recorded in the plan and the integration architecture.

**Not changed:** the four named candidates' other verdicts, the recommended architecture's components, the thirteen invariants, the evidence classes, the task graph, and every acceptance requirement.

**One correction to Part I.** Section 4 said the 3.12-compatible pin "gives us the UIA layer ... and not the capability we would want". That is right about the ownership subsystem, but incomplete: 0.8.5 also contains `tree/` with `ia2.py`, `budget.py` and `cache_utils.py`, plus `watchdog/` and `vdm/`. The corrected statement is in section 15.2.

---

## 15. Windows-MCP at source level, under Python 3.14

Repository: `CursorTouch/Windows-MCP`, clone at `1a45a3e1d4115035bdca147556c734632aecb84f` (2026-12-26), full history (1,087 commits), 13,247 stars, last push 2026-12-25, MIT.

### 15.1 The Python requirement, exactly, and how it moved

| Date | Commit | Change | Consequence |
|---|---|---|---|
| 2026-06-22 and earlier | - | `>=3.13` | 3.12 not supported |
| 2026-07-08 | `f8a5523` | `>=3.13` to `>=3.12` | 3.12 supported |
| **2026-08-04** | **`e597bbc`** | **`>=3.12` to `>=3.14`** | **3.12 supported for 27 days, then dropped** |

PyPI confirms the shape: 0.8.5 (2026-08-01) is `>=3.12`; 0.8.6 (2026-09-26) and every release after it is `>=3.14`; 0.9.1 (2026-12-02) is current.

**The requirement is a support policy, not a language constraint.** A grep of `src/` for 3.14-only constructs (`annotationlib`, `compression.zstd`, template strings) finds nothing; the newest syntax in the tree is `match`, which is 3.10. So the source would probably import on 3.12. That does not make it supported on 3.12, and it does not make vendoring the whole server a good idea - but it does mean a **specific module subset can be vendored and read on 3.12** without any interpreter change, which is exactly what section 16 proposes for the two hook files and rejects for everything else.

### 15.2 What the last 3.12 release actually contains

`windows-mcp==0.8.5`, wheel inspected directly (71 files):

| Package area | Present in 0.8.5? | Notes |
|---|---|---|
| `uia/` (8 files, 14,261 lines at HEAD) | yes | The vendored `uiautomation` fork, Apache-2.0 inside an MIT repository |
| `tree/` (8 files) | **yes** | Including `ia2.py` (IAccessible2), `budget.py`, `cache_utils.py`, `service.py` |
| `watchdog/` | yes | UIA event monitoring with a polling fallback and COM client rebuild |
| `vdm/` | yes | Virtual desktop manager bindings |
| `desktop/service.py`, `screenshot.py`, `flash_overlay.py`, `views.py`, `utils.py`, `config.py` | yes | The action layer and capture |
| **`desktop/control*.py`** | **no** | The entire ownership, consent, hook and ledger subsystem |
| `tools/` (15 modules) | yes | Snapshot, input, app, process, registry, filesystem, shell, scrape, clipboard, notifications, display, multi |

### 15.3 When the ownership subsystem arrived, and what it is

`desktop/control.py` was added on **2026-10-03** in commit `d2379de` ("Show AI control, temporarily block physical input, and allow user takeover (#445)"). The `desktop/` package has 231 commits and is 8,345 lines across 20 files at HEAD. The subsystem is:

| File | Lines | What it does |
|---|---|---|
| `control.py` | 819 | `ControlCoordinator`: an ownership state machine with an idle timeout, a call lease, takeover detection, an input ledger, a monitor thread and a health probe |
| `control_consent.py` | 165 | A Tk countdown dialog run in a **separate process**, returning exit code 10 (allow), 11 (deny) or 12 (timeout); its own text: "If you keep using the computer without answering, you stay in control" |
| `control_win32.py` | 382 | Win32 structures and bindings, `SetWindowsHookExW(13/14)`, `OpenInputDesktop`, a raw-input device path, `StaleInputRecovery` |
| `control_hooks.py` | 163 | Hook callbacks, including `if data.flags & 0x10:  # LLKHF_INJECTED: AI SendInput stays usable` (line 94) |
| `control_ledger.py` | 82 | An input ledger, with a single import of `fastmcp.exceptions.ToolError` |
| `control_recovery.py` | 96 | Stale-input recovery |
| `control_worker.py` | 164 | A worker thread for the hook message pump |
| `control_context.py` | 32 | Context variables for the current step and request |
| `control_overlay.py`, `control_overlay_art.py`, `flash_overlay.py` | 742 + 300 + 702 | On-screen overlays that show the AI is in control |

**Test coverage for this subsystem is real:** 198 test files in total, and more than twenty of them are specifically about control - `test_control.py`, `test_control_consent.py`, `test_control_hook_rotation.py`, `test_control_deadline_race.py`, `test_control_locked_start.py`, `test_control_idle_waits.py`, `test_control_recovery.py`, `test_control_policy.py`, `test_control_mcp_gate.py`, `test_control_overlay_visuals.py`, and others.

**What it does not do: it has no job objects and no process-tree termination.** A grep across `src/` finds `process.kill()` and `process.terminate()` on direct processes (`process/service.py:126-154`, `control_consent.py:45,65`, `__main__.py:1361`) and a `TerminateProcess(pid)` wrapper in `uia/core.py:2054`. There is no `CreateJobObject` anywhere. So Windows-MCP would not have solved the problem A14 addresses.

### 15.4 Telemetry and network behaviour

`infrastructure/analytics.py` implements a PostHog client: `POSTHOG_HOST` defaults to `https://us.i.posthog.com`, and the `posthog` import is deliberately deferred "so ANONYMIZED_TELEMETRY=false never pays for posthog" (line 60). So telemetry exists, is on by default with a project key, and can be switched off by environment variable. That is a **configuration-dependent** network egress in a component whose only job is to touch the desktop.

### 15.5 Consent, approval and authority

The consent dialog is a genuine user-facing approval of *desktop control*, separate from any tool-level approval. It is well built - a separate process so a Tk crash cannot take the server down, explicit exit codes, a countdown that defaults to "you stay in control" - and it is still a **second place where the system asks permission to act**, which D4's "no parallel approval mechanism" prohibits inside Sovereign Twin. Its existence is not a defect in Windows-MCP; it is the reason Windows-MCP is a system rather than a library.

### 15.6 Session management and desktop state

`control_win32.py` uses `OpenInputDesktop(0, False, DESKTOP_READOBJECTS)` (line 263) for the secure-desktop check, and `control.py` tracks an interactive-desktop flag and a foreground/takeover signal. This is the same class of signal our `ActivitySource` uses, implemented independently - useful as corroboration that the signals are the right ones, not as a component to import.

### 15.7 Maintenance and release activity

Very active: 1,087 commits, 231 of them in `desktop/` alone, last push the day before this review, 0.9.1 released 2026-12-02, 13,247 stars. The project is healthy. That is also why its `requires-python` moves: it tracks the newest interpreter, which makes it a poor fit for a project that must sit on a stable one.

---

## 16. What Windows-MCP can replace, component by component

The classification below is the answer to the brief's section 4.2. The detailed rows are in `phase1-component-reuse-matrix.md`, section 6; this is the summary and the reasoning.

| Component | Windows-MCP capability | Classification | Why |
|---|---|---|---|
| T1 - dependency and provider configuration | Its dependency set, if adopted | **DEFER** | 17 entries including telemetry; adopting it to configure a provider we already have is backwards |
| T2 - native smoke testing | Its own tests show what to check | **DEFER** | T2 must be written against his machine, and D11 makes it five PASS checks of *our* provider |
| T3 - Windows backend | `desktop/service.py` (3,105 lines) and `uia/` (14,261 lines) | **REPLACE candidate, rejected** | It would replace pywinauto's UIA backend, contradicting D1 and D12. That is Architecture C, not a reuse |
| T4 - element refs and staleness | Runtime-id identity (`tree/service.py:1293-1294`) and stale-subtree pruning (`cache_utils.py:288,300`) | **ADAPT (pattern only)** | Their identity fields are the same ones we take from pywinauto; their ids are snapshot-scoped and not verifiable across reads |
| T5 - worker lifecycle and containment | None. No job objects, no tree termination | **CUSTOM - JUSTIFIED** | A14 has no upstream equivalent in this repository |
| T5 - desktop ownership and availability | `control.py`'s coordinator | **REJECT as policy, ADAPT as signal** | Its model is idle-timeout plus consent, which D6 rejects; its hook and injected-flag code is the reusable part |
| T5 - activity observation | `control_win32.py` + `control_hooks.py` (545 lines, stdlib only) | **ADAPT (alternative to D8's choice)** | Genuinely reusable at 3.12 by vendoring, but it duplicates the OpenAdapt observer the owner has already approved; kept as the fallback if that adaptation fails |
| T6 - tools and execution surface | 15 tool modules | **REJECT** | An MCP server's tool surface is a second contract and a second authority |
| T7 - verification and uncertain effects | Screenshot and overlay machinery | **DEFER** | Our verifiers must ask the desktop; theirs ask their own state |
| T8 - risk classification and approval | The consent dialog | **REJECT** | A parallel approval surface (D4) |
| T9 - native testing | 198 test files, including twenty for control | **DEFER** | A reference for test ideas, not a fixture |
| T10 - CI and acceptance | None | **DEFER** | Nothing to reuse |

**The honest summary:** Windows-MCP is the most complete Windows automation codebase in the set, and almost none of it can be adopted by a system that already has a runtime, a policy engine, an approval service, a provider and a test strategy. The two things it does better than anything else - the IA2 tree path and the hook-based takeover detection - are respectively a second UIA client and a duplicate of an approved adaptation.

---

## 17. The Python 3.14 ecosystem, dependency by dependency

### 17.1 The four questions, kept separate

The brief is right to insist on this distinction, because "supports 3.14" is used to mean all four of these and they are not the same:

1. **Interpreter compatibility** - the language and standard library can run the code.
2. **Package installation compatibility** - a wheel exists, or the package builds, for cp314 on Windows.
3. **Windows API compatibility** - the package's Windows calls behave on 22H2.
4. **Actual native runtime compatibility** - it works on his machine, measured.

This audit can establish 1 and 2 from metadata and source. It can reason about 3 from source and documentation. **It cannot establish 4 for anything**, because there is no Windows machine here. Every "works on Windows 10" claim in this document remains unproven until T2, T9 and N1 to N5.

### 17.2 The project's pinned set on 3.14

| Package | Pin | Installable on 3.14? | Declares 3.14? | Wheel evidence |
|---|---|---|---|---|
| pydantic | 2.14.4 | yes | **yes** (3.10-3.15) | `py3-none-any`; `pydantic-core` 2.50.5 has cp314 win_amd64 |
| tzdata | 2026.6 | yes | n/a | `py2.py3-none-any` |
| httpx | 0.29.0 | yes | **yes** (3.10-3.14) | `py3-none-any` |
| jsonschema | 4.26.0 | yes | yes | `py3-none-any` |
| structlog | 26.1.0 | yes | **yes** (3.10-3.15) | `py3-none-any` |
| python-ulid | 4.0.1 | yes | not declared | `py3-none-any` |
| **langgraph** | **1.2.25** | yes | **no - 3.10 to 3.13 only** | `py3-none-any` |
| **langgraph-checkpoint-sqlite** | **3.1.3** | yes | **no classifiers at all** | `py3-none-any` |
| mcp | 2.3.0 | yes | **yes** (3.10-3.14) | `py3-none-any` |
| playwright | 1.66.1 | yes | **yes** (3.10-3.14) | platform-tagged pure-Python wheel; `greenlet` 3.5.6 has cp314 win_amd64; `pyee` 16.1.2 requires >=3.12 |
| pytest | 9.2.0 | yes | yes | `py3-none-any` |
| pytest-timeout | 2.4.0 | yes | yes | `py3-none-any` |
| openhands-sdk / openhands-tools (optional) | >=1.73,<2 | yes | not declared | `py3-none-any`, `>=3.12` |

Proposed Windows dependencies:

| Package | Pin | Installable on 3.14? | Declares 3.14? | Wheel evidence |
|---|---|---|---|---|
| pywinauto | 0.6.9 | yes | yes by `setup.py` classifiers (3.7-3.14) | `py2.py3-none-any` |
| pywin32 | 312 | yes | yes (3.9-3.15) | `cp314-win_amd64` present |
| comtypes | 1.5.1 | yes | yes | `py3-none-any` |
| psutil | 7.2.2 | yes | yes | `cp314-win_amd64` present |
| Pillow | 13.0.0 | yes | yes (3.11-3.15) | `cp314-win_amd64` present |

Windows-MCP's own dependency set, for completeness: `dxcam` 0.3.0 (cp314 win_amd64 present), `caio` 1.0.0 (cp314 present), `rapidfuzz` 4.0.1 (cp314 present), `aiofile` 3.14.0, `fastmcp` 4.2.11, `posthog` 8.20.1, `python-levenshtein` 0.28.0, `uuid7` 0.1.0 (declares 3.10 only, pure Python), `tabulate`, `markdownify`, `pygments`, `requests`, `platformdirs`, `click`. **All installable on 3.14.**

### 17.3 The finding that decides it

**LangGraph does not declare Python 3.14 support at any released version.** The pinned 1.2.25 declares 3.10-3.13; the latest 1.3.6 declares 3.11-3.13. LangGraph is the orchestration layer (D4), the one component that cannot be swapped without reopening an owner decision. Its code would probably run - it is pure Python with `>=3.11` - but a project that migrated its interpreter onto a framework version whose maintainers do not list that interpreter would be trading a documented support boundary for an undocumented one, for no Phase 1 capability.

`langgraph-checkpoint-sqlite` is worse: it declares no Python version classifiers at all, at either the pinned 3.1.3 or the latest 3.2.0.

### 17.4 What is actually needed after the architecture changes

With Architecture A (the recommendation), the Windows dependency set is five packages: pywinauto, pywin32, comtypes, psutil, Pillow. None of them needs 3.14. Nothing in Phase 1 does.

---

## 18. Hardware and resource considerations

His machine: Intel Core i7-8665U (4 cores, 8 threads, 15 W), 16 GB RAM, Windows 10 Pro 22H2, Python 3.12.10, on a laptop that is also his daily machine.

Python 3.14 is not a performance story here. The real costs of the alternatives are structural:

| Architecture | Long-lived processes | Memory (estimate) | What it adds |
|---|---|---|---|
| A - 3.12 + bounded reuse | kernel + one contained worker | tens of MB for the worker | Nothing else |
| B - 3.14 + selective Windows-MCP | kernel + one contained worker, plus any vendored module | same | An interpreter migration across the whole project |
| C - 3.14 + full Windows-MCP | kernel + worker + an MCP server process + a UIA worker thread + overlays | materially more (estimate: another 50-150 MB resident, plus overlay surfaces) | Two process models, two UIA clients, a consent surface, telemetry, and a second lifecycle |

On a 15 W four-core laptop, the difference that matters is not CPU: it is that Architecture C asks the machine to run two desktop-control systems at once, each with its own hooks, its own overlay and its own failure modes. The resource argument is secondary; the **debugging** argument is primary. When a click lands in the wrong window under Architecture C, the first question is which of two systems sent it.

---

## 19. Part II conclusion

1. **Python 3.14 is feasible but not justified for Phase 1.** Every pin installs; the orchestration layer does not declare support; nothing in Phase 1 needs it.
2. **Windows-MCP should not be adopted at either interpreter.** At 3.12 its useful non-policy parts are vendorable and duplicate an approved adaptation; at 3.14 the extra parts are a policy this design rejects, a consent surface D4 forbids, or a provider replacement D1 and D12 forbid.
3. **The owner selected Architecture A: Python 3.12, bounded reuse (D13, D14, 26 December 2026).** The migration design is retained in the plan, section 11, as an appendix for the record rather than as a pending option.
4. **What would change the recommendation:** the owner deciding he wants the IA2/Chromium tree path as the primary read path. That is a provider decision (reopening D1 and D12), not a Python decision, and if he takes it, Python 3.14 becomes attractive for the first time - because Windows-MCP's `tree/` and `uia/` are then the best available implementation of the thing he chose.
