# Phase 1 — Native Run Sheet (Windows 10)

What to run on the Windows 10 Pro 22H2 machine, in order, and what to send back.
Nothing here is optional: E3 is the only evidence class that can close T5-A, and
no CI run can stand in for it.

Run each block separately and paste back the whole console output, including the
summary lines. If a step fails, stop there and paste that block; the later blocks
depend on it.

Every command uses flags rather than environment variables, and `python` rather
than a version-pinned launcher. That is deliberate: an environment variable name
did not survive the trip from a chat window to a terminal twice (`ST_HOST_NATIVE`
arrived as `ST___NATIVE`, which looks like a suite that silently did nothing), and
plain `python` is the interpreter that is proven on this machine.

## 0. Which machine, and which Python

```powershell
python --version
[System.Environment]::OSVersion.Version
```

Expected: `Python 3.12.x`, and a version starting `10.0.19045`.

## 1. Get the code and install

Phase 1 was merged into `main` at `cf13e6f`, and the branch it came from is
identical to it. Either ref works; `main` is the one to use from now on.

```powershell
cd <the repository folder>
git fetch origin
git checkout main
git pull --ff-only origin main
git log --oneline -1
python -m pip install -r requirements-dev.txt
python -m pip install -e ".[host]"
python -c "import pywinauto, win32api, comtypes, psutil; print('pins ok')"
```

Expected: the tip commit, then `pins ok`.

## 2. The host unit tests on Windows (this is E2 for I1, I2, I8, I9)

```powershell
python -m pytest tests -q -m "not windows"
```

Expected: 411 passed, 3 skipped, 22 deselected. The three skips are platform
refusals that cannot run on Windows: two Linux refusal paths
(`test_host_backend.py:170`, `test_host_guard.py:522`) and
`test_host_worker_process.py:220`, which asserts a refusal on the platforms that
need it. This is exactly what the CI job recorded on `windows-2022`, so it is the
number to compare against. Paste the last five lines.

## 3. The native suite (this is T9)

```powershell
python -m pytest tests/test_host_native.py -q -m windows --run-native -rA --junitxml=native.xml --basetemp="C:\Users\tech plaza\st-temp"
```

`--basetemp` is not decoration on a machine that has run the suite from an elevated
session: pytest's default temp folder under `AppData\Local\Temp` is owned by that
session, and a medium-integrity run then fails with a wall of `PermissionError`
before a single test runs. Pointing it at a folder the current user owns avoids the
same problem for the `.pytest_cache` directory, which reports one warning per run
until it is cleared once from an elevated shell.

Expected: 29 passed and 4 skipped. The four skips are the tests that need you at
the keyboard (step 4), and they say so in the skip reason. If a banner reading
`HOST INTEGRITY: high` prints at the end of the run, the window is elevated: the
numbers are still real, but the run cannot be offered as E3 evidence. The suite runs only
when asked, and `--run-native` is how you ask. Paste the whole output; if
something fails, the failure message is the useful part, not a problem to hide.

If it hangs, it is the hung-window test; wait two minutes, then press Ctrl+C and
paste what you have.

## 4. The four tests that need you at the keyboard

These three are skipped unless `--run-native-manual` is passed, because each one
needs a person to do something the machine cannot do for itself. Each prints its
instruction and then waits.

```powershell
python -m pytest tests/test_host_native.py -q -m windows --run-native --run-native-manual -k "reports_real_input"
```

When it prints the instruction, press any key. It passes if the key is reported
within a minute.

```powershell
python -m pytest tests/test_host_native.py -q -m windows --run-native --run-native-manual -k "lock_and_unlock"
```

When it prints the instruction, press **Win+L**, wait two seconds, unlock. The
test passes if the lock is detected within two minutes.

```powershell
python -m pytest tests/test_host_native.py -q -m windows --run-native --run-native-manual -k "video_or_reading"
```

Start a video playing, then do not touch the keyboard or the mouse for two
minutes. The test passes if no input is reported.

```powershell
python -m pytest tests/test_host_native.py -q -s -m windows --run-native --run-native-manual -k "elevated"
```

Before running it, open Notepad with **Run as administrator** and leave it open.
The test finds the elevated window and asserts the host refuses to act on it,
naming both integrity levels. If no elevated window is open it fails and tells you
so; if your terminal is itself elevated it fails and says that instead, because the
design forbids an elevated host.

Why these four are separate: three need real human input, which injected keystrokes
are not, and the fourth needs an elevated application the host is supposed to
refuse. A suite that ran them unattended would be measuring the test harness.

## 5. The capability report

```powershell
python -m sovereign_twin.host.acceptance --junit native.xml --out host-acceptance.json --claim-owner-machine
```

Expected: a JSON report. `PASS` only if native tests executed and none failed.
If it says `FAIL` because tests were skipped, that is the rule working: a skipped
native suite is not a pass.

`--claim-owner-machine` says this run is being offered as owner-machine evidence,
and it is refused (exit 3) when the host itself is elevated, because an elevated
host has no target above it and cannot establish the integrity boundary. The report
always records `posture.host_integrity` and `posture.establishes_integrity_boundary`
whether or not the flag is passed.

## 6. The five tools, on Windows

```powershell
python -m sovereign_twin.host tools --enabled
python -m sovereign_twin tools
```

Expected: the first lists exactly five `host.windows_*` tools with their risk
classes; the second still lists exactly the five Phase 0 tools.

## What to send back

1. The output of step 0.
2. The summary lines of step 2.
3. The full output of step 3, including failures.
4. The four results from step 4.
5. `host-acceptance.json`.
6. The last lines of step 6.

That is enough to write `docs/phase1-native-windows-report.md` and to decide
whether T5-A closes.
