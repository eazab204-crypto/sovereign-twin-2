# Capability completion: audit and plan

This is the audit the specialist accepted, recorded as it was sent, with one
editorial change: em dashes are written as hyphens. It was read-only work at
`bf3b56e`, and it describes the repository at that commit. The design that came
out of it is `00b-capability-completion-design.md`; what was built is
`../capability-completion-report.md`.

Statuses below come from code, the registry and tests, not from names or
documents. Nothing in the repository was modified by the audit.


**0. What was inspected.** Repository `eazab204-crypto/sovereign-twin-2`, default branch `main`, HEAD `bf3b56e9e9e805b3605260e80cacee1eb86c38e4` (the merge that fixed the probe budget; `phase-0-reuse-first` is the same tree, merged). Read from a throwaway clone at that SHA: source, tool registry, policy, verifiers, tests, workflows. Nothing in the repository was modified.

Statuses below come from code, registry and tests, not from names or documents.

**1. Windows desktop automation matrix**

| Required capability | Status | Evidence |
|---|---|---|
| 1. Application launch, allowlist + approval, verify it started | **IMPLEMENTED & VERIFIED** | `host.windows_launch` in `host/windows_tools.py`; starts the process, polls `list_windows` for a window owned by its pid, three named outcomes; `test_launch_starts_an_allowlisted_executable`, `test_launch_refuses_an_executable_outside_the_allowlist`. E1, E2 (CI 52174242862), E3 (native, medium host) |
| 2a. Enumerate and identify windows | **IMPLEMENTED & VERIFIED** | `host.windows_list_windows` via `EnumWindows`; `test_list_windows_finds_the_test_app` |
| 2b. Activate / focus | **IMPLEMENTED & VERIFIED** | action `focus` inside `host.windows_act`; `test_focus_moves_the_keyboard_focus_the_application_can_see` |
| 2c. Close | **IMPLEMENTED & VERIFIED** | action `close_window`; `test_close_window_closes_the_window_it_names`; approval path `test_close_window_with_unsaved_state_needs_approval` |
| 2d. Minimize / maximize / restore | **MISSING** | not in `ACTION_WIRE` (`invoke, click, type, keypress, set_value, select, focus, close_window`), no `ShowWindow` call anywhere in `src/` |
| 3. UI inspection, with documented fallbacks | **PARTIALLY IMPLEMENTED** | `host.windows_read_tree` (UIA/Win32), `test_read_tree_returns_the_button_and_field`; toolkits that draw their own controls return one empty node and are recorded NOT SUPPORTED (fifth native run); no fallback beyond refusing |
| 4. UI interaction | **IMPLEMENTED & VERIFIED** | `invoke`, `click`, `type`, `keypress`, `set_value`, `select` (combo and toggle), `focus`; each has a native test; stale refs, unresponsive windows, deadlines and quarantine all verified |
| 5. Process lifecycle (inspect state, terminate agent-started processes, verify) | **PARTIALLY IMPLEMENTED** | `launch` starts a process and identifies its window; there is no tool to inspect or terminate it. Containment (`host/windows_jobs.py`) terminates the host's **worker**, never the application. `psutil` is a declared `host` dependency and is imported nowhere in `src/` |
| 6. Reliability (launch failure, interaction failure, unavailable session, meaningful errors, verified end state) | **IMPLEMENTED & VERIFIED** | responsiveness probe (2000 ms), `ApplicationUnresponsive`, stale refs, `DesktopSuspect` on a dead session, `effect_unknown` verifiers, error taxonomy in `host/errors.py` |
| 7. Safety (allowlist, policy, approvals, containment, audit, no unrestricted input capture) | **IMPLEMENTED & VERIFIED** | allowlist; `host/policy.py:41` deny-list (`cmd.`, `powershell`, `reg add`, `schtasks`, `net user`); Phase 0 approval ladder; job-object containment; integrity refusal exercised at E3 (`4f37150`); injected input filtered (`test_win32_ignores_injected_input`) |

**2. Browser automation matrix**

The entire browser surface is `src/sovereign_twin/browser/playwright_engine.py` (123 lines) exposed as one tool, `browser.extract`: open a page, read the text of one CSS selector, capture a screenshot.

| Required capability | Status | Evidence |
|---|---|---|
| 1. Browser lifecycle, sessions, crash handling | **PARTIALLY IMPLEMENTED** | `BrowserSession` opens Chromium per action and closes it (`__enter__`/`close`, best-effort teardown); `test_session_closes_cleanly`. No persistent session, no crash recovery beyond an exception |
| 2. Navigation, redirects, readiness | **IMPLEMENTED & VERIFIED** | `goto(wait_until="domcontentloaded")`, 30 s default timeout, `check_url` plus schema `^https?://`; `test_extracts_text_and_screenshots`, `test_non_http_schemes_are_refused`; runs in CI on Windows |
| 3. DOM inspection (elements, controls, content) | **PARTIALLY IMPLEMENTED** | one selector's text, plus page title and status; no element enumeration, attributes or roles |
| 4. Interaction (click, type, select, scroll) | **PARTIALLY IMPLEMENTED, DORMANT** | `BrowserSession.click()` and `.fill()` exist and are called by nothing in the product; only `scripts/phase1/t0_playwright_probe.py` uses raw Playwright for fill/click |
| 5. Forms (fill, validate, submit, verify) | **MISSING** | no tool, no code path |
| 6. Tabs (create, switch, close) | **MISSING** | one page per session |
| 7. Downloads (verify completion, existence, integrity) | **MISSING** | the product has none; the T0 probe script clicked a download link once |
| 8. Screenshots as evidence | **IMPLEMENTED & VERIFIED** | written into the artifact store, SHA-256 verified by `verify_browser` (`screenshot_hash`); `test_screenshot_is_an_artifact_and_verifies` (host) and `test_extracts_text_and_screenshots` (browser) |
| 9. Reliability (timeouts, missing elements, recovery) | **PARTIALLY IMPLEMENTED** | timeouts and exception propagation; no retry or recovery policy |
| 10. Security (approvals, credential protection, no secret leakage) | **PARTIALLY IMPLEMENTED** | scheme check, headless default, `untrusted_output` tag, MEDIUM risk; no credential or session handling at all, so nothing to leak yet and nothing to protect with |

Evidence classes for the browser tool: E1 on Linux and E2 on Windows CI (unit step). The E3 evidence on his machine is for the Playwright **probe script** (`scripts/phase1/t0_playwright_probe.py`, ten steps including fill, click and a download, 26 December), not for the tool.

**3. Reuse recommendations - no new dependency is needed for any gap**

- Window state: pywinauto's `WindowSpecification.minimize/maximize/restore`, already a pinned dependency, rather than hand-rolled `ShowWindow` ctypes. ADOPT.
- Process lifecycle: `psutil` is already declared and unused; ADOPT it for inspect and terminate, scoped to pids the host itself launched. Alternative considered and rejected: raw `OpenProcess`/`TerminateProcess` ctypes, which reinvents what is already installed.
- Browser interaction, forms, tabs, downloads: Playwright already does all of it (`page.click/fill/select_option`, `context.new_page`, `expect_download`). ADOPT. Rejected: Selenium, Puppeteer, a second engine, or a new automation framework - all would add a second provider for the same job.
- Element discovery: reuse Playwright locators; no accessibility-tree library needed.

**4. Exact missing capabilities**

Windows: (a) minimize/maximize/restore; (b) a process tool that inspects and terminates applications the agent launched, with verification.
Browser: (a) click/fill/select/press as registered tools; (b) forms with submit and post-condition verification; (c) tabs; (d) downloads into the artifact store with integrity checks; (e) element enumeration (nice to have, not required for the workflows named in the brief).

**5. Risk and compatibility**

- Playwright on Windows 10: the repository records that official support starts at Windows 11 / Server 2019+, and that practical compatibility on his machine was unproven in the docs. The probe passed there, so the caveat is about support statements, not observed behaviour. I would validate the tool, not just the library, on his machine and keep the caveat in the docs.
- UIA coverage: Tk and custom-drawn toolkits stay unsupported. A vision fallback is out of scope unless a workflow needs it; I would not add one now.
- Minimize/maximize is unreliable on some modern/UWP windows; the verifier must read the window state back (`IsIconic`/`IsZoomed`) instead of trusting the call.
- Terminate is the riskiest new capability: it must be limited to pids recorded at launch, HIGH risk, approval-gated, verified dead, and never resolved by process name.
- Downloads need a fixed directory inside the artifact store, filename sanitisation, size limits and a SHA-256, or they become a path-traversal and disk-fill hazard.
- Tabs and session reuse raise credential-leak risk; keep sessions per-action unless a named workflow requires persistence.

**6. Minimal implementation plan**

1. **Window state**: three actions added to `host.windows_act` (`minimize`, `maximize`, `restore`) through pywinauto, each with a read-back post-condition. ~120 lines with tests.
2. **Process tool**: one new host tool, `host.windows_process`, with `inspect` and `terminate`, restricted to pids the host launched and recorded, HIGH risk, approval, verified termination. ~200 lines with tests.
3. **Browser act**: one new tool, `browser.act`, with an action enum (`click`, `fill`, `select`, `press`, `scroll`) reusing `BrowserSession`'s existing methods and a verifier that re-reads the page state. ~180 lines with tests.
4. **Forms**: a `submit` step in the same tool plus a post-condition (URL or text), tested against a local page. ~60 lines.
5. **Tabs**: `browser.tabs` (`open`, `switch`, `close`, `list`) over a session handle. ~120 lines.
6. **Downloads**: `browser.download` writing into the artifact store with size and hash verification. ~100 lines.
7. **End-to-end**: three scenarios - browser form flow, Windows launch/interact/close, and one workflow that mixes both through the runtime with approvals and receipts. ~150 lines.
8. **Acceptance**: CI on the exact final commit, plus one owner-machine run for the new native tests.

Total estimate: roughly 900–1,100 lines including tests, six new tool actions or tools, zero new dependencies, no change to the runtime, policy engine, approval ladder or existing tools.

**7. What I will not do**

No second orchestrator, browser engine or policy authority; no shell tool; no unrestricted input capture; no changes to Phase 0 or the existing five host tools beyond adding actions; no rerun of the four owner scenarios unless a code change invalidates them, and I would name the reason if it did.

Waiting for his approval before touching anything.
