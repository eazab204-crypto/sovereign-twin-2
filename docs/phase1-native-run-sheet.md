# Phase 1 — Native Run Sheet (Windows 10)

What to run on the Windows 10 Pro 22H2 machine, in order, and what to send back.
Nothing here is optional: E3 is the only evidence class that can close T5-A, and
no CI run can stand in for it.

Run each block separately and paste back the whole console output, including the
summary lines. If a step fails, stop there and paste that block; the later blocks
depend on it.

## 0. Which machine, and which Python

```powershell
py -3.12 --version
[System.Environment]::OSVersion.Version
```

Expected: `Python 3.12.x`, and a version starting `10.0.19045`.

## 1. Get the branch and install

```powershell
cd <the repository folder>
git fetch origin
git checkout phase-0-reuse-first
git pull --ff-only origin phase-0-reuse-first
git log --oneline -1
py -3.12 -m pip install -r requirements-dev.txt
py -3.12 -m pip install -e ".[host]"
py -3.12 -c "import pywinauto, win32api, comtypes, psutil; print('pins ok')"
```

Expected: the tip commit, then `pins ok`.

## 2. The host unit tests on Windows (this is E2 for I1, I2, I8, I9)

```powershell
$env:ST_HOST_NATIVE = "1"
py -3.12 -m pytest tests -q -m "not windows"
```

Expected: `369 passed`, with the native module deselected. Paste the last five
lines.

## 3. The native suite (this is T9)

```powershell
py -3.12 -m pytest tests/test_host_native.py -q -m windows -rA --junitxml=native.xml
```

Expected: 18 tests. Some may fail on the first run: the accessibility names the
test app exposes are the one thing that could not be checked from the build
machine. Paste the whole output; the failures are the useful part, not a problem
to hide.

If it hangs, it is the hung-window test; wait two minutes, then press Ctrl+C and
paste what you have.

## 4. The two tests that need you at the keyboard

```powershell
$env:ST_NATIVE_MANUAL = "1"
py -3.12 -m pytest tests/test_host_native.py -q -m windows -k "lock_and_unlock"
```

When it prints the instruction, press **Win+L**, wait two seconds, unlock. The
test passes if the lock is detected within two minutes.

```powershell
py -3.12 -m pytest tests/test_host_native.py -q -m windows -k "video_or_reading"
```

Start a video playing, then do not touch the keyboard or the mouse for two
minutes. The test passes if no input is reported.

## 5. The capability report

```powershell
py -3.12 -m sovereign_twin.host.acceptance --junit native.xml --out host-acceptance.json
```

Expected: a JSON report. `PASS` only if native tests executed and none failed.
If it says `FAIL` because tests were skipped, that is the rule working: a skipped
native suite is not a pass.

## 6. The five tools, on Windows

```powershell
$env:ST_HOST_ENABLED = "1"
py -3.12 -m sovereign_twin.host tools
py -3.12 -m sovereign_twin tools
```

Expected: the first lists exactly five `host.windows_*` tools with their risk
classes; the second still lists exactly the five Phase 0 tools.

## What to send back

1. The output of step 0.
2. The summary lines of step 2.
3. The full output of step 3, including failures.
4. The two results from step 4.
5. `host-acceptance.json`.
6. The last lines of step 6.

That is enough to write `docs/phase1-native-windows-report.md` and to decide
whether T5-A closes.
