# Phase 1 implementation report

**Project:** Sovereign Twin 2.0
**Phase:** Phase 1 - Windows Host Agent
**Branch:** `phase-0-reuse-first`, baseline commit `7e924d7` (tree `7feae0c`, identical to `main` at `816f1f9`)
**Contract:** Phase 1 Full Implementation Execution Contract, Revision 9
**Status:** T0 harness delivered and waiting on the owner's machine; T1 complete; T2 harness delivered and waiting on the owner's machine. T3 not started, because the contract forbids starting it before T2 passes.

This report is updated at every task boundary. Every claim below names its evidence; anything not run is marked NOT RUN rather than left implied.

---

## 1. Task status

| Task | Status | Evidence |
|---|---|---|
| T0 - Playwright Windows 10 measurement | **PASS at E3, capability `OPERATIONAL`** | the owner's run on 26 December 2026, 22:00 EET; `docs/phase1-test-evidence.md` section 2.1 |
| T1 - Dependencies and configuration | **PASS** | commit `86ff345`; `docs/phase1-test-evidence.md` |
| T2 - Native pywinauto smoke test | **Harness ready, NOT RUN on the owner's machine** | `scripts/phase1/t2_pywinauto_smoke.py` (commit `6e84d7e`) |
| T3 to T10, T5-A | **NOT STARTED** | blocked by the T2 gate |

## 2. Files added

| Path | Task | What it is |
|---|---|---|
| `src/sovereign_twin/host/__init__.py` | T1 | The host package. Imports nothing Windows-only. |
| `src/sovereign_twin/host/config.py` | T1 | Frozen `HostSettings`, `from_env`, `redacted`. |
| `src/sovereign_twin/host/.env.example` | T1 | The four host variables, documented. |
| `tests/test_host_config.py` | T1 | 27 tests. |
| `scripts/phase1/t0_playwright_probe.py` | T0 | The T0 measurement harness. |
| `scripts/phase1/t2_pywinauto_smoke.py` | T2 | The T2 gate harness. |

## 3. Files modified

Three, all additive. The diff against `7e924d7` is 37 added lines and no removed or changed line.

| Path | Change | Why it is inside A17 |
|---|---|---|
| `pyproject.toml` | one new `host` optional-dependency group | A17 permits exactly one additive host group |
| `requirements.txt` | one appended block of five pins | A17 permits exactly one additive block |
| `docs/dependency-license-register.md` | five rows plus a section header | A17 permits additive rows in the documentation registers |

**Nothing else under `src/sovereign_twin/`, `tests/`, `.env.example`, `config/` or `.github/` changed.** Verified with `git diff --name-only 7e924d7 -- src/sovereign_twin tests .env.example config .github` excluding the new `host/` directory: empty output.

## 4. Reused components

| Component | Used for | Where |
|---|---|---|
| Phase 0 `Settings` and `ConfigurationError` | the host settings reuse the same error taxonomy and the same environment idiom, without editing either | `host/config.py` |
| Phase 0 `pyproject.toml` and `requirements.txt` structure | the pins land in the two approved manifests | both manifests |
| Playwright 1.66.1 (already a Phase 0 dependency) | T0 measures the existing integration, and the probe drives the same library the runtime uses | `t0_playwright_probe.py` |

Nothing was vendored, wrapped or replaced at T1. No upstream code was copied into the repository.

## 5. Custom code, and why it was necessary

| Code | Why it could not be reused |
|---|---|
| `HostSettings` | A17 forbids editing Phase 0 `Settings`, so the host needs its own frozen dataclass. It is 120 lines, of which the validation is the part that matters. |
| The two harnesses | No upstream component answers "does this work on this machine". Both are measurement and evidence tools, not product code. |

## 6. Security decisions made at T1

1. **Off by default.** `ST_HOST_ENABLED` defaults to false, and an empty value means unset, not true.
2. **Unknown values are rejected, not defaulted.** A typo in `ST_HOST_PRESENCE_SOURCE` raises `ConfigurationError` rather than silently choosing which activity detector runs.
3. **An unusable verification window is rejected.** A non-positive timeout, a non-positive poll, or a poll at or above the timeout all raise. A zero window would quarantine on every timeout and look like a containment bug.
4. **No secret is added, and `redacted()` says so.** Any secret added later must appear there as a boolean, never as a value.
5. **The Linux install path is preserved.** The three Windows-only pins carry `sys_platform == "win32"` markers in both manifests, so `pip install -r requirements-dev.txt` on Linux behaves exactly as it did before T1. Without the markers, A17's protection of Phase 0 would be defeated by a broken install rather than by an edit.

## 7. Tests executed

| Command | Environment | Result |
|---|---|---|
| `python -m pytest tests -q` | Linux, Python 3.12.16, clean venv, no Windows package installed | **109 passed, 0 failed** in 12.58 s |
| `python -m pytest tests/test_host_config.py -q` | same | 27 passed |
| `python scripts/phase1/t0_playwright_probe.py` | same, Chromium 161.0.8219.4 | ten steps PASS, `CAPABILITY: OPERATIONAL`. **This is harness validation at E1, not an E3 measurement, and it is not a Windows 10 claim.** |
| `python scripts/phase1/t2_pywinauto_smoke.py` | same | five FAIL with `ModuleNotFoundError: No module named 'pywinauto'`, `VERDICT: FAIL`. Expected without Windows: it proves the harness degrades honestly rather than crashing. |

## 8. Tests not executed

| Test | Why | What closes it |
|---|---|---|
| T2's five checks on Windows 10 Pro 22H2 | needs the owner's machine, and pywinauto cannot be installed on Linux | his run of `t2_pywinauto_smoke.py` |
| The Phase 0 suite on Windows | needs the owner's machine | his run of `python -m pytest tests -q` |
| Everything from T3 onward | blocked by the T2 gate, by the contract's own rule | T2 PASS |

## 9. Known limitations

1. **T1 cannot be verified as a Windows install from here.** The five pins resolve on PyPI and carry Windows wheels (pywin32 and Pillow) or are pure Python (pywinauto, comtypes), but that is metadata, not evidence that they install and import on his machine. T2's first check is exactly that evidence.
2. **The `host` group has never been installed on Windows.** Its first install is step 1 of the T2 sequence.
3. **The T2 harness has never run on Windows.** Its Linux run exercises only the failure paths.
4. **T0 is measured, and it passed:** every one of its ten steps on his Windows 10 build 19045, with the capability recorded as `OPERATIONAL`. That is a statement about practical compatibility on his machine, not about Playwright's official Windows 10 support, which the probe cannot establish.

## 10. Evidence references

| Evidence | Path or identifier |
|---|---|
| Baseline commit | `7e924d7` (tree `7feae0c`) |
| T0 harness commit | `06330ca` |
| T1 commit | `86ff345` |
| T2 harness commit | `6e84d7e` |
| Test evidence | `docs/phase1-test-evidence.md` |
| Boundary verification | section 3 above, command recorded |
| T0 artifact | `artifacts\t0\t0-evidence.json` on his machine; the pasted block is recorded in `docs/phase1-test-evidence.md` section 2.1 |
| T2 artifact, when he runs it | `artifacts/t2/t2-evidence.json` |
