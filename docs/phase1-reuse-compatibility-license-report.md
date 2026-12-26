# Phase 1 - reuse compatibility and licence report

**Project:** Sovereign Twin 2.0
**Phase:** Phase 1 - Windows Host Agent
**Baseline:** `main` at `816f1f95e19303bbeb96d8f61e2d89b0275ecb3c`
**Revision:** 9, with the final targeted consistency correction applied inside the same revision identity - adds the termination-verification condition to the ship gate (section 9.7) and records the wider pywin32 surface T5 now uses (section 1). Revision 8 recorded Python 3.12 as the owner's decision (D14) and where the five pins live; Revision 7 added the Python 3.14 dependency audit and the licence consequences of the architectures that were not chosen (section 9), and recorded D8 to D12's effect on the dependency set.
**Date:** 26 December 2026
**Status:** read-only research. No dependency was installed, added or changed. **Implementation is unauthorized.**

Every version, licence and Python requirement in this report was read from the package's own published metadata (PyPI JSON) or from the pinned source tree, not from a README. The source is named for each row so the value can be re-checked.

**Nothing in this report is evidence that a package works on Windows 10 Pro 22H2.** This audit ran on Linux with no Windows machine attached. Compatibility with his machine is established by T2, T9 and N1 to N5, and by nothing else.

---

## 1. Runtime dependencies after this audit

| Package | Pin | Licence (verified) | Source of the licence value | Python 3.12 | Windows 10 | Wheel | Notes |
|---|---|---|---|---|---|---|---|
| `pywinauto` | `==0.6.9` | BSD-3-Clause | PyPI JSON `info.license` = "BSD 3-clause"; repository `LICENSE` at tag 0.6.9 | yes, by `setup.py` classifiers 3.7-3.14 | yes, by design; unproven here | pure Python (`py2.py3-none-any`) | **PyPI metadata is stale**: it lists classifiers only to 3.7 and no `requires_python`. The tag's `setup.py` lists 3.7-3.14 |
| `pywin32` | `==312` | PSF | PyPI JSON `info.license` = "PSF" | yes (classifiers 3.9-3.15) | yes | C extension, `cp312-win_amd64` | **New pin.** Arrives unpinned through pywinauto's Windows extra |
| `comtypes` | `==1.5.1` | MIT | PyPI JSON `info.license` = "MIT" | yes, `>=3.10` | yes | pure Python | **New pin.** Same reason |
| `psutil` | `==7.2.2` | BSD-3-Clause | PyPI JSON `info.license_expression` = "BSD-3-Clause" | yes, `>=3.6` | yes | `cp312-win_amd64` | **New dependency**, guard supervision only |
| `Pillow` | `==13.0.0` | `MIT-CMU` | PyPI JSON `info.license_expression` = "MIT-CMU" (Revision 4 register already verified this) | yes, `>=3.11` | yes | `cp312-win_amd64` exists | Unchanged from Revision 5 |

Already present in Phase 0 and unchanged: `pydantic 2.14.4` (MIT), `langgraph 1.2.25` (MIT), `langgraph-checkpoint-sqlite 3.1.3` (MIT), `mcp 2.3.0` (MIT), `playwright 1.66.1` (Apache-2.0), `jsonschema 4.26.0` (MIT), `structlog 26.1.0`, `python-ulid 4.0.1` (MIT), `httpx 0.29.0` (BSD-3-Clause), `tzdata 2026.6` (Apache-2.0), `pytest 9.2.0` (MIT), `pytest-timeout 2.4.0` (MIT).

**Where the pins live (D14, A17).** They go in two places and nowhere else: a new `[project.optional-dependencies] host` group in `pyproject.toml`, and one appended block in `requirements.txt` - because `requirements-dev.txt` chains `requirements.txt` and that is the install path `README.md` and `docs/windows-install.md` document. Both changes are additive; no existing line moves. No new manifest file is created, and no Phase 0 source file is edited.

**The pinning gap this audit found.** `pywinauto==0.6.9` declares `install_requires=['six']` and pulls `comtypes` and `pywin32` through an environment-marked extra:

```
':python_version > "3.6" and sys_platform == "win32"': ['comtypes', 'pywin32']
```

Neither is version-constrained. A fresh `pip install pywinauto==0.6.9` on his machine therefore resolves whatever comtypes and pywin32 are current. For a phase whose whole point is a reproducible native gate, that is a gap: T2 would record "pywinauto 0.6.9" while silently running an unpinned pywin32 whose `win32job` behaviour the guard depends on. The revised plan pins both explicitly.

---

## 2. Vendored code

| Item | Detail |
|---|---|
| Upstream | `OpenAdaptAI/OpenAdapt`, `packages/capture/openadapt_capture/input_observer/windows.py`, commit `93b49f3759f0c7510e305a4a7b9c3f3f5688df87` (2026-12-25) |
| Licence | MIT - "Copyright (c) 2023 MLDSAI Inc., Richard Abrich, and contributors" |
| Size upstream | 1,027 lines |
| Size expected to be vendored | **estimate** 350 to 450 lines: hook installation, the injected-input filter, the normalised presence event, the pump lifecycle. The keyboard translation layer, dead-key handling and text output are dropped |
| Why it is vendored rather than imported | `openadapt` is a 1.28.0 package with a large dependency tree (capture, desktop, flow, agent, connectors) for one module that uses only the standard library. Importing the package to get one file would import the project |
| Obligations | Keep the MIT notice and permission text with the copied code; state the changes. MIT requires the copyright notice and permission notice to travel with the copy. It does not require publication of our modifications, and there is no copyleft |
| Where the obligations are met | `src/sovereign_twin/host/_vendor/openadapt_input/LICENSE` (full MIT text), `NOTICE.md` (origin, commit, what was cut, what changed), one row in `docs/dependency-license-register.md` |
| Maintenance | Ours. There is no upstream sync. Updating means reviewing a diff against a named commit, deliberately |
| Risk accepted | ~400 lines of code in the repository that we did not write and must understand well enough to defend. The alternative is ~250 to 300 hand-written lines with no test suite behind them |

**A second vendoring option, not recommended:** Windows-MCP's `uia/` (14,261 lines, a vendored copy of yinkaisheng's `uiautomation`, Apache-2.0 inside an MIT repository). Apache-2.0 adds a NOTICE obligation and a patent-termination clause; forking 14,261 lines to replace a library pywinauto already provides would be the largest maintenance liability in the project. Not adopted.

---

## 3. Candidates that are not dependencies, and why that is a licence answer too

| Project | Licence (verified) | Version / activity | Why it is not in the dependency set |
|---|---|---|---|
| `CursorTouch/Windows-MCP` | MIT (PyPI `info.license` = full MIT text) | 0.9.1, `requires-python >=3.14`; repo pushed 2026-12-25, 13,247 stars | Cannot install on 3.12; the 3.12 pin (0.8.5, 2026-08-01) has no `desktop/control*` files |
| `microsoft/UFO` | MIT (repo `LICENSE`) | pushed 2026-10-30, 10,260 stars | A second orchestration authority |
| `microsoft/Hybrid-Computer-Use` | MIT (repo `LICENSE`) | v1.0.1 (2026-11-16) ships `linux-amd64` only; pushed 2026-11-26, 119 stars | Go, no Windows binary, a second runtime |
| `yinkaisheng/Python-UIAutomation-for-Windows` | Apache-2.0 (PyPI `info.license`) | 2.0.29, Python 3.12 supported; pushed 2026-06-02 | A second UIA client next to pywinauto; named fallback |
| `asweigart/pyautogui` | BSD-3-Clause | pushed 2024-08-20 | Duplicates pywinauto's input modules |
| `FlaUI/FlaUI` | MIT | pushed 2026-08-13 | .NET, a second runtime |
| `microsoft/WinAppDriver` | MIT | pushed 2025-04-14, 1,152 open issues | A separate elevated WebDriver service |
| `appium/appium-windows-driver` | Apache-2.0 | **archived**; pushed 2026-11-07 | Adopting an archived test service is the opposite of reuse-first |
| `microsoft/OmniParser` | **CC-BY-4.0** | pushed 2026-11-25, 25,716 stars | No demonstrated need; CC-BY-4.0 is a content licence with attribution terms, and the model weights carry separate terms |
| `simular-ai/Agent-S` | Apache-2.0 | pushed 2026-12-25, 13,346 stars | A second planner |
| `robotframework/robotframework` | Apache-2.0 | pushed 2026-12-18 | pytest is already the runner |
| `mcp` / `fastmcp` | MIT / Apache-2.0 | 2.4.1 / 4.2.11 | The runtime already has `mcp==2.3.0` and its own gateway |
| `giampaolo/psutil` | BSD-3-Clause | 7.2.2, pushed 2026-12-13, 11,366 stars | **Adopted** |

---

## 4. Licence compatibility with this project

`pyproject.toml` declares `license = { text = "Proprietary - personal use" }`, and the repository has no `LICENSE` file.

| Licence | Compatible with a proprietary, non-distributed project? | Obligation that still applies | Action |
|---|---|---|---|
| MIT (comtypes, OpenAdapt subset) | yes | Keep the copyright and permission notice with the copied or distributed code | `LICENSE` + `NOTICE.md` in `_vendor`; register row |
| BSD-3-Clause (pywinauto, psutil, httpx) | yes | Keep the notice; do not use contributors' names to endorse | Notices stay in the installed distributions; nothing vendored |
| Apache-2.0 (playwright, tzdata) | yes | Keep notices; NOTICE file if one exists; patent grant and termination | Nothing vendored; no change |
| PSF (pywin32) | yes | Keep the notice | Nothing vendored; no change |
| `MIT-CMU` (Pillow) | yes | Keep the notice | Already recorded in Revision 4 |
| CC-BY-4.0 (OmniParser, if ever adopted) | only as content with attribution | Attribution, and separate terms for the weights | Not adopted |

No GPL, LGPL or AGPL package is a dependency, direct or vendored. No copyleft obligation attaches to the repository.

**The project's own rule.** `docs/dependency-license-register.md` states: *"If any upstream code is ever copied into this repository rather than imported, its header and licence text must be added here at that point."* Vendoring the OpenAdapt observer triggers that rule, and the rows below are the exact additions that rule requires. They are proposed here and **not applied**, because this audit is read-only and Phase 0 documents are not edited in this stage.

Proposed rows for `docs/dependency-license-register.md` (to be added by T1, not now):

| Package | Version | Licence | Why |
|---|---|---|---|
| `pywinauto` | 0.6.9 | BSD-3-Clause | Windows desktop provider (D1) |
| `pywin32` | 312 | PSF | job objects, session state, last-input time; already required by pywinauto's win32 backend |
| `comtypes` | 1.5.1 | MIT | COM/UIA binding used by pywinauto's uia backend |
| `psutil` | 7.2.2 | BSD-3-Clause | child supervision in the host guard |
| vendored: OpenAdapt input observer | commit `93b49f3` | MIT | physical-input presence detection; see `src/sovereign_twin/host/_vendor/openadapt_input/NOTICE.md` |

---

## 5. Windows 10 Pro 22H2: what is claimed, and what is proven

| Claim | Status | Where it can be settled |
|---|---|---|
| pywinauto drives UIA and Win32 on Windows 10 22H2 | **claimed by design, unproven** | T2's five checks, on his machine (E3) |
| pywin32 312's `win32job`, `win32ts`, `win32api.GetLastInputInfo` behave as documented on 22H2 | **documented, unproven** | T5's native tests (E2) and N1 to N5 (E3) |
| The vendored observer installs its hooks in his session and filters injected input | **unproven** | N1 and N5 (E3) |
| `OpenInputDesktop` fails in a disconnected session | **unproven, and may not be reproducible on his machine** | N4 (E3), recorded as PASS, NOT REPRODUCIBLE or NOT RUN |
| Playwright 1.66.1 drives Chromium on Windows 10 22H2 | **unproven; official support stops at Windows 11 / Server 2019+**. A negative T0 result limits browser automation only, classified `limited` or `unavailable`, and blocks no host task | T0 (E3) |
| A pywinauto sample executable runs on 22H2 and exposes a usable tree | **unproven, and not licence-checked** | T9, if the option is taken |

The table exists so that no later document can quietly upgrade a claim. Under the plan's rule 5, no document may claim Windows 10 compatibility on E1 or E2 evidence, and this report claims none.

---

## 6. Known limitations carried forward

| Limitation | Source | Effect on Phase 1 |
|---|---|---|
| pywinauto 0.6.9 was released 2025-01-06; the next release is `1.0.0b1`, a beta from 2026-10-15 | PyPI release list | The stable pin is 18 months old and the beta is 2 months old. Q3 in the decisions register stays open: if a 3.12 defect appears, the beta is the exception path |
| pywinauto's repository HEAD has restructured its package layout (`desktop.py` and `uia_element_info.py` no longer exist at HEAD) | `pywinauto` HEAD tree | **Any source-level reference in this audit cites tag 0.6.9, not HEAD.** A future upgrade to 1.x is not a version bump; it is a port |
| pywinauto's PyPI metadata for 0.6.9 is stale (classifiers to 3.7, no `requires_python`) | PyPI JSON vs tag `setup.py` | An automated licence/Python audit will mis-report this package. The register must record the source of its value |
| comtypes and pywin32 arrive unpinned | `setup.py:108-121` | Pinned explicitly in T1 |
| A low-level keyboard hook is a keylogging surface | `input_observer/windows.py` design | Presence-only adapter; no key content anywhere (see the integration architecture, section 5) |
| UIA coverage varies by application (Electron, Java, Qt, custom-drawn) | Revision 5, known limits 4 | Unchanged; the deferred visual provider stays deferred |
| Windows-MCP's 3.12 pin (0.8.5) predates the ownership subsystem | PyPI release list + wheel contents | DEFER; no Phase 1 impact |
| HCU has no Windows release asset | GitHub releases API | DEFER; no Phase 1 impact |
| `appium-windows-driver` is archived | GitHub API `archived: true` | The WebDriver route is closed, not merely deprioritised |

---

## 7. Maintenance status of what we depend on

| Dependency | Last release | Last commit | Stars | Verdict |
|---|---|---|---|---|
| pywinauto | 1.0.0b1, 2026-10-15 (stable 0.6.9, 2025-01-06) | 2026-11-08 | 6,521 | Active, but the stable line is old. Acceptable for a pinned provider with a native gate in front of it |
| pywin32 | 312 | 2026-12-25 | 5,641 | Actively maintained, tracks new Python versions quickly |
| psutil | 7.2.2 | 2026-12-13 | 11,366 | Actively maintained |
| comtypes | 1.5.1 | - | - | Mature; the UIA binding path pywinauto already relies on |
| OpenAdapt (vendored subset) | 1.28.0 | 2026-12-26 | 1,954 | Very active. Irrelevant to us after vendoring except as a source of upstream fixes worth porting |

---

## 8. What must be true before any of this ships

1. T1 pins all five packages explicitly in `pyproject.toml` and `requirements.txt`, and records them with their licence source in `docs/dependency-license-register.md`.
2. The vendored directory carries `LICENSE` (full MIT text) and `NOTICE.md` (origin, commit, changes, date).
3. `test_host_import_boundaries` passes, so the vendored module is reachable only through `presence.py`.
4. A test asserts the presence adapter's public event type carries no key identity and no text. This is a type-level assertion, not a review note.
5. N1, N4 and N5 are recorded at E3 with the three-valued vocabulary (PASS / NOT REPRODUCIBLE / NOT RUN), and NOT REPRODUCIBLE is never written as PASS.
6. The purpose-built `host-test-app` is the T9 fixture (D10). No pywinauto sample binary is used, so no per-binary licence question remains open.

---

## 9. Revision 7: Python 3.14 compatibility, and what changed in the dependency set

### 9.1 What the owner decided, and what it changes here

| Decision | Effect on this report |
|---|---|
| **D8** - vendor the OpenAdapt observer conditionally | The obligations in section 2 become conditions of use: isolation verified, MIT text and NOTICE kept, every removed and modified section documented, one adapter, a reversible fallback, and tests through our adapter |
| **D9** - a keyboard hook only as presence detection | One new obligation with a test behind it: the adapter's public event type cannot carry key identity or text, and nothing key-shaped reaches the ledger, the logs or an artifact |
| **D10** - no pywinauto sample executable | The `apps/` binaries are removed from the dependency and fixture conversation; no licence question about them remains open |
| **D12** - no second UIA provider | `uiautomation` is not a dependency, not a fallback, and not a vendored option |

### 9.2 The four questions, kept apart

"Supports Python 3.14" is used to mean four different things. This report keeps them separate, because only the first two can be established from here:

1. **Interpreter compatibility** - the language and standard library can run the code.
2. **Package installation compatibility** - a wheel exists for cp314 on Windows.
3. **Windows API compatibility** - the package's Windows calls behave on 22H2.
4. **Actual native runtime compatibility** - it works on his machine, measured.

This report establishes 1 and 2 from metadata and source, reasons about 3, and **establishes 4 for nothing**. There is no Windows machine in this environment. Every Windows 10 statement in this report and in the other six documents remains unproven until T2, T9 and N1 to N5 produce E3 evidence.

### 9.3 The dependency set on Python 3.14

| Package | Pin | Installs on 3.14? | Declares 3.14? | Wheel evidence |
|---|---|---|---|---|
| pydantic | 2.14.4 | yes | yes (3.10-3.15) | `py3-none-any`; pydantic-core 2.50.5 has cp314 win_amd64 |
| tzdata | 2026.6 | yes | n/a | `py2.py3-none-any` |
| httpx | 0.29.0 | yes | yes (3.10-3.14) | `py3-none-any` |
| jsonschema | 4.26.0 | yes | yes | `py3-none-any` |
| structlog | 26.1.0 | yes | yes (3.10-3.15) | `py3-none-any` |
| python-ulid | 4.0.1 | yes | not declared | `py3-none-any` |
| **langgraph** | **1.2.25** | yes | **no - 3.10 to 3.13 only** (latest 1.3.6: 3.11-3.13) | `py3-none-any` |
| **langgraph-checkpoint-sqlite** | **3.1.3** | yes | **no classifiers at all** | `py3-none-any` |
| mcp | 2.3.0 | yes | yes (3.10-3.14) | `py3-none-any` |
| playwright | 1.66.1 | yes | yes (3.10-3.14) | platform-tagged pure-Python wheel; greenlet 3.5.6 cp314 win_amd64; pyee 16.1.2 requires >=3.12 |
| pytest | 9.2.0 | yes | yes | `py3-none-any` |
| pytest-timeout | 2.4.0 | yes | yes | `py3-none-any` |
| openhands-sdk / openhands-tools (optional) | >=1.73,<2 | yes | not declared | `py3-none-any`, `>=3.12` |
| pywinauto | 0.6.9 | yes | yes by `setup.py` classifiers (3.7-3.14) | `py2.py3-none-any` |
| pywin32 | 312 | yes | yes (3.9-3.15) | cp314 win_amd64 present |
| comtypes | 1.5.1 | yes | yes | `py3-none-any` |
| psutil | 7.2.2 | yes | yes | cp314 win_amd64 present |
| Pillow | 13.0.0 | yes | yes (3.11-3.15) | cp314 win_amd64 present |

**Every pin installs on 3.14.** That is the easy half of the question, and it is not the half that decides it.

### 9.4 The finding that decides it

**LangGraph declares no Python 3.14 support at any released version.** The pinned 1.2.25 declares 3.10-3.13; the latest 1.3.6 declares 3.11-3.13. LangGraph is the orchestration layer (D4), so it cannot be swapped without reopening an owner decision. Its code is pure Python with `requires-python >=3.11` and would probably run - but "probably runs" is a weaker position than "declared supported", and a migration would trade a documented boundary for an undocumented one.

`langgraph-checkpoint-sqlite` declares no Python version classifiers at all, at 3.1.3 or 3.2.0.

**Decision (owner, 26 December 2026): retain Python 3.12 for Phase 1 (D14).** The 3.14 tables in this section remain as the evidence behind that decision, not as a pending option.

### 9.5 What a 3.14 migration would require, if he chooses it

The full design is in the plan, section 11. The dependency-side requirements are:

1. A separate environment (`py -3.14 -m venv .venv314`), never the system interpreter, with `.venv` on 3.12 retained as rollback.
2. A pinned `requirements-py314.txt`, with every pin that has to move recorded beside it with its reason. LangGraph is the expected one.
3. `pip install --only-binary=:all:` as an installation proof: if any dependency has no wheel, the migration stops rather than building from source on his laptop.
4. The full Phase 0 regression suite, the acceptance scenario, the release gate and the Windows workflow, green on 3.14 before anything Phase 1 is attempted.
5. Playwright's seven checks, LangGraph and MCP contract tests, OpenHands direct-mode tests, SQLite checkpoint recovery, pywinauto/COM import and the T2 five checks, and the import-boundary tests.
6. Every moved pin recorded in `docs/dependency-license-register.md` with its licence and the reason for the move.

### 9.6 Licensing consequences of the architectures that were not chosen

For completeness, because a future decision could reopen them:

| Architecture | What it would add | Licence consequence |
|---|---|---|
| B - 3.14 + selective Windows-MCP | Its stdlib-only hook modules, or its `tree/` layer | MIT for the repository's own code. If `uia/` is vendored, its Apache-2.0 origin applies: keep the licence, keep or create a NOTICE, and accept the patent-termination clause |
| C - 3.14 + full Windows-MCP | ~25,000 lines across `desktop/`, `tree/` and `uia/` | MIT plus Apache-2.0 for `uia/`, plus `posthog` telemetry (MIT) and the rest of its 17 dependencies |

Neither is recommended, and neither is adopted. They are recorded so that the licence register is not the thing that surprises the owner if he reopens the provider decision.

### 9.7 What must be true before any of this ships (updated for Revision 9)

1. T1 pins all four Windows packages explicitly and records them with their licence source in `docs/dependency-license-register.md`.
2. The vendored directory carries `LICENSE` (full MIT text) and `NOTICE.md` (origin, commit, changes, date), as D8 requires.
3. `test_host_import_boundaries` passes, so the vendored module is reachable only through `presence.py`.
4. A test asserts the presence adapter's public event type carries no key identity and no text (D9).
5. N1, N4 and N5 are recorded at E3 with the three-valued vocabulary, and NOT REPRODUCIBLE is never written as PASS (D7).
6. Containment is verified before the worker runs (spawn suspended, assign, `IsProcessInJob`, then resume), and a containment failure quarantines the session with zero dispatches (A14).
7. A deadline terminates the whole job (`TerminateJobObject`), the job reads `ActiveProcesses == 0`, and the worker's wait handle is signalled before the state leaves `suspect`; a termination that cannot be verified quarantines the session and keeps the job handle open (A14, A18).
8. `uiautomation` appears nowhere in the dependency set or the code (D12).
