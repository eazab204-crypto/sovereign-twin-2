# Phase 1 test evidence

**Branch:** `phase-0-reuse-first` at the commit named per row
**Evidence levels:** E1 = Linux, isolated; E2 = Windows CI or a controlled Windows integration; E3 = the owner's Windows 10 Pro 22H2 machine. No row below claims a level it did not reach.

A test that was not executed is marked **NOT RUN**. A test that could not be reproduced is **NOT REPRODUCIBLE**. Neither is ever counted as a pass.

---

## 1. E1 - Linux, Python 3.12.16, clean virtual environment

Environment: `uv venv --python 3.12` (CPython 3.12.16), `uv pip install -r requirements-dev.txt`, `uv pip install -e .`, `python -m playwright install chromium` (Chromium 161.0.8219.4). No Windows package is installed, and none is importable.

### 1.1 The whole suite

| Field | Value |
|---|---|
| Command | `python -m pytest tests -q --timeout=120` |
| Commit | `86ff345` |
| Result | **109 passed, 0 failed, 0 skipped** |
| Exit code | 0 |
| Duration | 12.58 s |
| Evidence level | E1 |
| Log | terminal output, reproduced below in summary form |

Before T1 the same command reported 82 tests (80 passed and 2 failed on a missing Chromium binary, which the browser install above resolves). T1 adds 27, none of which touches a Phase 0 behaviour.

### 1.2 The T1 tests, by name

Command: `python -m pytest tests/test_host_config.py -q` - **27 passed**, exit code 0, E1.

| Test | What it proves |
|---|---|
| `test_every_host_setting_has_its_approved_default` | enabled off, presence `observer`, 5 s, 0.05 s |
| `test_defaults_mean_disabled_even_with_an_empty_environment` | an empty or blank value is unset, not true |
| `test_enabled_parses_the_accepted_truthy_spellings[1\|true\|TRUE\|yes\|on]` | five accepted truthy spellings |
| `test_enabled_parses_the_accepted_falsy_spellings[0\|false\|no\|off]` | four accepted falsy spellings |
| `test_an_unparseable_boolean_is_rejected` | a nonsense flag raises `ConfigurationError` |
| `test_an_explicit_presence_source_parses` | both approved values parse, and case is normalised |
| `test_an_unknown_presence_source_is_rejected` | a typo cannot pick the detector |
| `test_the_verification_window_parses_as_seconds` | explicit floats parse |
| `test_an_unusable_verification_window_is_rejected[env0..env5]` | zero, negative, non-numeric, and poll at or above the timeout all raise |
| `test_settings_are_frozen` | `FrozenInstanceError` on assignment |
| `test_redacted_output_carries_no_secret_and_is_json_safe` | four keys, no credential-shaped key, JSON-serialisable |
| `test_phase0_settings_are_untouched` | the 34 Phase 0 `Settings` fields are exactly the frozen list |
| `test_phase0_settings_from_env_is_unchanged_and_has_no_host_fields` | deterministic, and no `host*` field leaked into Phase 0 |
| `test_host_settings_are_not_part_of_phase0_settings` | the two objects are independent in both directions |
| `test_importing_the_host_package_pulls_in_no_windows_module` | importing the host package loads no win32, pywinauto or comtypes module |

### 1.3 The protected boundary

| Field | Value |
|---|---|
| Command | `git diff --diff-filter=MDR --name-only 7e924d7 -- src/sovereign_twin tests .env.example config .github ':!src/sovereign_twin/host'` |
| Result | empty output |
| Meaning | no Phase 0 file was modified, deleted or renamed. New files under `host/` are additions and are excluded by the path filter; `--diff-filter=MDR` is what makes the check about change rather than about presence |
| Evidence level | E1 |

### 1.4 The manifests are additive

| Field | Value |
|---|---|
| Command | `git diff --stat 7e924d7 -- pyproject.toml requirements.txt` |
| Result | `pyproject.toml` 10 insertions, `requirements.txt` 9 insertions, 0 deletions |
| Evidence level | E1 |

### 1.5 Import probe of the pinned desktop provider

| Field | Value |
|---|---|
| Command | `uv venv --python 3.12`, then `uv pip install pywinauto==0.6.9 six`, then `python -c "import pywinauto"` |
| Result | `pywinauto 0.6.9 imports on 3.12.16` |
| Second result | `import pywinauto.application` raises `ModuleNotFoundError: No module named 'win32process'` on Linux |
| Evidence level | E1 |
| What it proves | the pin is importable on Python 3.12, and the Windows backend needs pywin32 at import time |
| What it does not prove | that pywinauto drives a real desktop on his machine. Only T2 does that |

The second result is why the approved import rules put pywinauto behind a lazy import inside the worker and the backend module: a module-scope import would break the Linux suite, and it is also the reason pywin32 is pinned explicitly rather than left to pywinauto's extra.

## 2. T0 - Playwright measurement

| Field | Value |
|---|---|
| Command | `python scripts/phase1/t0_playwright_probe.py` |
| Environment | Linux, Python 3.12.16, Playwright 1.66.1, Chromium 161.0.8219.4 |
| Result | ten steps PASS, `CAPABILITY: OPERATIONAL` |
| Exit code | 0 |
| Evidence level | **E1 only** - harness validation. This is not a Windows measurement and no Windows 10 claim rests on it. |
| Artifact | `artifacts/t0/t0-evidence.json` |
| On Windows 10 Pro 22H2 | **PASS, E3** - the owner's run, 26 December 2026, 22:00 EET |

The ten steps are launch, navigation, DOM inspection, locator interaction, screenshot with a re-hash, file upload, file download, context lifecycle, graceful shutdown, and error handling.

### 2.1 The owner's E3 run

Environment as reported by the harness: `python 3.12.10 | playwright 1.66.1 | chromium 161.0.8219.4 | Windows-10-10.0.19045-SP0`, which is Windows 10 build 19045, the 22H2 line.

| Step | Result | Detail |
|---|---|---|
| launch | PASS | chromium 161.0.8219.4 |
| navigation | PASS | `file://` page loaded, status 200 |
| dom_inspection | PASS | heading read as `T0 probe page` |
| locator_interaction | PASS | field typed and read back, button flipped `#result` to `clicked` |
| screenshot | PASS | 11,676 bytes, sha256 `69f258b7868e57cd...`, re-hash matches |
| file_upload | PASS | `t0-upload.txt` |
| file_download | PASS | suggested `t0-download.txt`, 18 bytes |
| context_lifecycle | PASS | second context opened clean and closed |
| graceful_shutdown | PASS | context closed without error |
| error_handling | PASS | double close, bad URL and missing selector all handled |

**CAPABILITY: OPERATIONAL.** Every probe step passed on his machine.

**What this establishes:** Playwright 1.66.1 drives Chromium on Windows 10 Pro 22H2 in practice, with a headed-capable desktop session, including upload and download. **What it does not establish:** official Windows 10 support, which remains a statement about Playwright's support policy rather than about his machine, and any claim about a browser feature the probe did not exercise.

**Where the artifact is:** `artifacts\t0\t0-evidence.json` on his machine. The pasted block above is the record kept in this repository; the JSON itself has not been copied into the repository and is not claimed as present here.

## 3. T2 - native pywinauto smoke

| Field | Value |
|---|---|
| Command | `python scripts/phase1/t2_pywinauto_smoke.py` |
| Environment | Linux, Python 3.12.16, no pywinauto |
| Result | five FAIL, `ModuleNotFoundError: No module named 'pywinauto'`, `VERDICT: FAIL` |
| Exit code | 1 |
| Evidence level | **E1 only** - it proves the harness fails honestly instead of crashing |
| On Windows 10 Pro 22H2 | **PASS, E3** - the owner's run, 26 December 2026, 22:06 EET |

The five checks are import and versions, both-backend discovery, UIA tree and a known control read, keyboard and mouse interaction with a verified result, and bounded timeout and error handling with an unresponsive child process confirmed dead.

### 3.1 The owner's E3 run

Environment as reported by the harness: `python 3.12.10 | Windows-10-10.0.19045-SP0 | build 19045 | dpi 96 | elevated True`; `pywinauto 0.6.9, pywin32 312, comtypes 1.5.1, psutil 7.2.2`.

| Check | Result | Detail |
|---|---|---|
| 1 import and versions | PASS | all four pinned versions resolved exactly as pinned |
| 2 backend discovery | PASS | win32 saw 183 windows, uia saw 10; 1 only in uia, 5 only in win32 |
| 3 UIA tree and control read | PASS | 6 text controls and 2 buttons read; version line `Version 22H2 (OS Build 19045.4412)` |
| 4 keyboard and mouse | PASS | typed `T2 smoke 200511`, read back matches; the mouse click closed the dialog |
| 5 bounded timeout and errors | PASS | `ProcessNotFoundError` in 2.0 s; destroyed element raised `COMError`; the unresponsive child (pid 22004) did not answer within 5 s and was killed and confirmed dead |

**VERDICT: PASS.** Five genuine results on real hardware.

**The stated limit, recorded rather than smoothed over:** the run was **elevated**, so it does not establish behaviour in a non-elevated session. The Host Agent is designed not to require elevation, and nothing here proves it behaves identically without it. The non-elevated case stays unproven until a run records it.

## 4. The Phase 0 suite on the owner's machine

| Field | Value |
|---|---|
| Command | `python -m pytest tests -q` |
| On his machine | **NOT RUN** |
| Why it matters | it is the regression baseline the protected-boundary work depends on |
| Expected | `109 passed`, because no test in the suite is Windows-marked yet and the four integration tests pass with a browser installed |

The command is `pytest`, not `unittest`. `python -m unittest discover -s tests -t .` fails with `ImportError: Start directory is not importable`, because `tests/` has no `__init__.py`, and the suite is written as pytest functions, so unittest would collect zero tests even if it imported.

## 5. Not executed, and what closes each

| Item | Status | Closes with |
|---|---|---|
| Phase 0 suite on Windows | NOT RUN | the owner's `python -m pytest tests -q` |
| T3 onward | NOT STARTED | T2 PASS, then the graph in the plan |
