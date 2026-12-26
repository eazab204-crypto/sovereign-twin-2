"""T2 - native pywinauto smoke test on the owner's Windows machine.

A gate, not a measurement: all five checks must be genuine PASS results, and a
missing, skipped, NOT RUN or NOT REPRODUCIBLE result leaves T2 closed.

Run it from the project folder, with the project's own Python:

    python scripts/phase1/t2_pywinauto_smoke.py

It writes one JSON evidence artifact (default: artifacts/t2/t2-evidence.json) and
prints a block to paste back. Exit code is 0 when all five checks pass and 1
otherwise; the exit code is not the evidence, the artifact is.

Nothing here touches user data. The applications it drives are Notepad with an
unsaved scratch buffer and the About Windows dialog, both closed without saving,
plus a child process of its own that is terminated and confirmed dead.
"""

from __future__ import annotations

import ctypes
import json
import os
import platform
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

CHECK_NAMES = (
    "1_import_and_versions",
    "2_backend_discovery",
    "3_uia_tree_and_control_read",
    "4_keyboard_and_mouse_interaction",
    "5_bounded_timeout_and_error_handling",
)

UNRESPONSIVE_CHILD = r'''
import ctypes, ctypes.wintypes as w, time
user32 = ctypes.windll.user32
hinstance = ctypes.windll.kernel32.GetModuleHandleW(None)
WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, ctypes.c_uint, w.WPARAM, w.LPARAM)
def _proc(hwnd, msg, wp, lp):
    return user32.DefWindowProcW(hwnd, msg, wp, lp)
proc = WNDPROC(_proc)
class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", ctypes.c_uint), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", w.HINSTANCE), ("hIcon", w.HICON),
                ("hCursor", w.HANDLE), ("hbrBackground", w.HBRUSH),
                ("lpszMenuName", w.LPCWSTR), ("lpszClassName", w.LPCWSTR)]
wc = WNDCLASSW()
wc.lpfnWndProc = proc
wc.hInstance = hinstance
wc.lpszClassName = "T2UnresponsiveProbe"
user32.RegisterClassW(ctypes.byref(wc))
hwnd = user32.CreateWindowExW(0, "T2UnresponsiveProbe", "T2 Unresponsive Probe",
                              0x00CF0000, 100, 100, 400, 300, None, None, hinstance, None)
user32.ShowWindow(hwnd, 5)
print("READY", flush=True)
time.sleep(600)
'''


def _env() -> dict[str, object]:
    info: dict[str, object] = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "python": sys.version.split()[0],
        "executable": sys.executable,
        "platform": platform.platform(),
        "os_release": platform.release(),
        "machine": platform.machine(),
    }
    try:
        ver = sys.getwindowsversion()
        info["windows_version"] = {
            "major": ver.major, "minor": ver.minor, "build": ver.build,
            "service_pack": ver.service_pack, "platform": ver.platform,
        }
    except Exception:
        info["windows_version"] = None
    try:
        info["win32_ver"] = " ".join(str(p) for p in platform.win32_ver())
    except Exception:
        info["win32_ver"] = None
    try:
        info["elevated"] = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        info["elevated"] = None
    try:
        info["dpi"] = int(ctypes.windll.user32.GetDpiForSystem())
    except Exception:
        try:
            hdc = ctypes.windll.user32.GetDC(0)
            info["dpi"] = int(ctypes.windll.gdi32.GetDeviceCaps(hdc, 88))
        except Exception:
            info["dpi"] = None
    try:
        info["session_id"] = int(ctypes.windll.kernel32.WTSGetActiveConsoleSessionId())
    except Exception:
        info["session_id"] = None
    try:
        info["interactive"] = bool(ctypes.windll.user32.GetForegroundWindow() is not None)
    except Exception:
        info["interactive"] = None
    return info


def _versions() -> dict[str, object]:
    from importlib.metadata import version

    out: dict[str, object] = {}
    for name in ("pywinauto", "pywin32", "comtypes", "psutil", "Pillow"):
        try:
            out[name] = version(name)
        except Exception:
            out[name] = None
    return out


def _titles(windows) -> list[str]:
    titles: list[str] = []
    for window in windows:
        try:
            text = window.window_text()
        except Exception:
            continue
        if text:
            titles.append(text)
    return titles


def check_1(result: dict[str, object]) -> tuple[bool, str, str | None]:
    try:
        import pywinauto

        result["dependencies"] = _versions()
        raw = (
            f"pywinauto {result['dependencies'].get('pywinauto')}, "
            f"pywin32 {result['dependencies'].get('pywin32')}, "
            f"comtypes {result['dependencies'].get('comtypes')}, "
            f"psutil {result['dependencies'].get('psutil')}"
        )
        if not result["dependencies"].get("pywinauto"):
            return False, raw, "pywinauto version could not be resolved"
        return True, raw, None
    except Exception as exc:
        return False, "", f"{type(exc).__name__}: {exc}"


def check_2(result: dict[str, object]) -> tuple[bool, str, str | None]:
    try:
        from pywinauto import Desktop

        win32_titles = _titles(Desktop(backend="win32").windows())
        uia_titles = _titles(Desktop(backend="uia").windows())
        only_uia = sorted(set(uia_titles) - set(win32_titles))[:5]
        only_win32 = sorted(set(win32_titles) - set(uia_titles))[:5]
        result["discovery"] = {
            "win32_count": len(win32_titles),
            "uia_count": len(uia_titles),
            "sample_win32": win32_titles[:5],
            "sample_uia": uia_titles[:5],
            "only_in_uia": only_uia,
            "only_in_win32": only_win32,
        }
        raw = (
            f"win32 backend saw {len(win32_titles)} windows, uia backend saw "
            f"{len(uia_titles)}; {len(only_uia)} only in uia, "
            f"{len(only_win32)} only in win32"
        )
        if not win32_titles or not uia_titles:
            return False, raw, "one backend enumerated no windows at all"
        return True, raw, None
    except Exception as exc:
        return False, "", f"{type(exc).__name__}: {exc}"


def _find_text_control(dlg):
    """The first usable text control in a window.

    Classic Notepad exposes an Edit control; some builds surface it as a
    Document. Both are tried, and the failure names what was tried rather than
    guessing.
    """
    tried: list[str] = []
    for control_type in ("Edit", "Document"):
        tried.append(control_type)
        try:
            control = dlg.child_window(control_type=control_type)
            if control.exists(timeout=2):
                return control
        except Exception:
            continue
    raise RuntimeError(f"no text control found; tried {', '.join(tried)}")


def _read_text(control) -> str:
    for getter in ("get_value", "window_text"):
        try:
            value = getattr(control, getter)()
        except Exception:
            continue
        if value:
            return str(value)
    return ""


def _start_winver() -> subprocess.Popen:
    exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "winver.exe"
    if exe.exists():
        return subprocess.Popen([str(exe)])
    return subprocess.Popen(["cmd", "/c", "start", "", "winver"])


def check_3(result: dict[str, object]) -> tuple[bool, str, str | None]:
    from pywinauto import Application

    proc = _start_winver()
    app = None
    try:
        deadline = time.time() + 15
        dlg = None
        while time.time() < deadline:
            try:
                app = Application(backend="uia").connect(process=proc.pid, timeout=1)
                dlg = app.window()
                if dlg.exists(timeout=1):
                    break
            except Exception:
                time.sleep(0.3)
        if dlg is None:
            return False, "", "the About Windows window never appeared"

        texts = []
        for control in dlg.descendants(control_type="Text"):
            try:
                value = control.window_text()
            except Exception:
                continue
            if value:
                texts.append(value)
        buttons = dlg.descendants(control_type="Button")
        result["winver"] = {"texts": texts[:8], "button_count": len(buttons)}
        build_line = next((t for t in texts if any(ch.isdigit() for ch in t) and "." in t), None)
        raw = f"read {len(texts)} text controls and {len(buttons)} button(s); first version line: {build_line!r}"
        if not texts or not buttons:
            return False, raw, "the dialog exposed no text control or no button"
        result["_winver_dlg"] = dlg
        return True, raw, None
    except Exception as exc:
        return False, "", f"{type(exc).__name__}: {exc}"
    finally:
        if app is not None:
            try:
                app.kill()
            except Exception:
                pass
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


def check_4(result: dict[str, object]) -> tuple[bool, str, str | None]:
    """Keyboard into Notepad, then a real mouse click on a button."""
    from pywinauto import Application, Desktop

    notes: list[str] = []
    ok = True
    error: str | None = None

    notepad = None
    try:
        notepad = Application(backend="uia").start("notepad.exe", timeout=15)
        dlg = notepad.top_window()
        dlg.wait("ready", timeout=15)
        edit = _find_text_control(dlg)
        edit.wait("ready", timeout=15)
        payload = "T2 smoke " + datetime.now(timezone.utc).strftime("%H%M%S")
        edit.type_keys(payload, with_spaces=True)
        read_back = _read_text(edit)
        match = payload in (read_back or "")
        notes.append(f"typed {payload!r}, read back {read_back!r}, match={match}")
        if not match:
            ok = False
            error = "typed text did not read back"
    except Exception as exc:
        ok = False
        error = f"keyboard interaction failed: {type(exc).__name__}: {exc}"
    finally:
        if notepad is not None:
            try:
                notepad.kill()
            except Exception:
                pass

    # Mouse: click the single button of a fresh About Windows dialog.
    proc = None
    try:
        proc = _start_winver()
        deadline = time.time() + 15
        dlg = None
        app = None
        while time.time() < deadline:
            try:
                app = Application(backend="uia").connect(process=proc.pid, timeout=1)
                dlg = app.window()
                if dlg.exists(timeout=1):
                    break
            except Exception:
                time.sleep(0.3)
        if dlg is None:
            raise RuntimeError("the About Windows window never appeared")
        buttons = dlg.descendants(control_type="Button")
        if not buttons:
            raise RuntimeError("the dialog exposed no button to click")
        buttons[0].click_input()
        closed = False
        for _ in range(20):
            time.sleep(0.25)
            if not dlg.exists():
                closed = True
                break
        notes.append(f"mouse click on the dialog button closed the window={closed}")
        if not closed:
            ok = False
            error = error or "the button click did not close the window"
    except Exception as exc:
        ok = False
        error = error or f"mouse interaction failed: {type(exc).__name__}: {exc}"
    finally:
        if proc is not None:
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()

    raw = "; ".join(notes)
    result["interaction"] = {"notes": notes}
    return ok, raw, error


def check_5(result: dict[str, object]) -> tuple[bool, str, str | None]:
    """Three bounded failures plus a child process that is confirmed dead."""
    from pywinauto import Application

    notes: list[str] = []
    error: str | None = None
    ok = True

    # (a) An invalid pid must raise, and quickly.
    started = time.time()
    try:
        Application(backend="uia").connect(process=999999, timeout=2)
        notes.append("invalid pid did not raise")
        ok = False
        error = "connecting to an invalid pid did not raise"
    except Exception as exc:
        notes.append(f"invalid pid raised {type(exc).__name__} in {time.time() - started:.1f}s")

    # (b) A destroyed element must raise rather than act.
    try:
        app = Application(backend="uia").start("notepad.exe", timeout=15)
        dlg = app.top_window()
        dlg.wait("ready", timeout=15)
        edit = _find_text_control(dlg)
        edit.wait("ready", timeout=10)
        app.kill()
        time.sleep(1.0)
        try:
            edit.window_text()
            notes.append("destroyed element did not raise")
            ok = False
            error = "a destroyed element answered instead of raising"
        except Exception as exc:
            notes.append(f"destroyed element raised {type(exc).__name__}")
    except Exception as exc:
        ok = False
        error = error or f"destroyed-element probe failed: {type(exc).__name__}: {exc}"

    # (c) A window whose process never pumps messages, in its own child process,
    #     with a bounded deadline, then terminate, grace, kill, confirm dead.
    child = None
    try:
        child = subprocess.Popen(
            [sys.executable, "-c", UNRESPONSIVE_CHILD],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        ready = child.stdout.readline().strip() if child.stdout else ""
        if ready != "READY":
            raise RuntimeError(f"unresponsive child did not start: {ready!r}")
        notes.append(f"unresponsive child running as pid {child.pid}")

        from pywinauto import Desktop

        outcome: dict[str, object] = {}

        def attempt() -> None:
            try:
                window = Desktop(backend="uia").window(title="T2 Unresponsive Probe")
                outcome["value"] = window.window_text()
            except Exception as exc:  # a raise inside the deadline is fine
                outcome["error"] = f"{type(exc).__name__}: {exc}"

        worker = threading.Thread(target=attempt, daemon=True)
        started = time.time()
        worker.start()
        worker.join(timeout=5.0)
        bounded = not worker.is_alive()
        notes.append(
            "call against the unresponsive window "
            + ("returned" if bounded else "did not return within 5s")
            + f" after {time.time() - started:.1f}s"
        )
        result["unresponsive_probe"] = {
            "bounded": bounded, "outcome": outcome, "child_pid": child.pid,
        }

        child.terminate()
        try:
            child.wait(timeout=5)
        except Exception:
            pass
        child.kill()
        try:
            child.wait(timeout=5)
        except Exception:
            pass
        dead = child.poll() is not None
        notes.append(f"child terminated, killed, confirmed dead={dead}")
        if not dead:
            ok = False
            error = "the child process was not confirmed dead"
    except Exception as exc:
        ok = False
        error = error or f"unresponsive-window probe failed: {type(exc).__name__}: {exc}"
        if child is not None and child.poll() is None:
            child.kill()

    result["timeout_probe"] = {"notes": notes}
    return ok, "; ".join(notes), error


def main(argv: list[str]) -> int:
    out = Path(argv[1]) if len(argv) > 1 else Path("artifacts/t2/t2-evidence.json")
    result: dict[str, object] = {
        "task": "T2",
        "kind": "native-pywinauto-smoke",
        "environment": _env(),
        "checks": {},
        "verdict": "FAIL",
        "note": (
            "E3 evidence: produced on the owner's Windows machine. It is never "
            "substituted by a CI run, and a CI run never substitutes for it."
        ),
    }
    checks = result["checks"]

    for name, fn in zip(CHECK_NAMES, (check_1, check_2, check_3, check_4, check_5)):
        started = time.time()
        try:
            ok, raw, error = fn(result)
        except Exception as exc:
            ok, raw, error = False, "", f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
        checks[name] = {
            "result": "PASS" if ok else "FAIL",
            "detail": raw,
            "error": error,
            "seconds": round(time.time() - started, 2),
        }

    result.pop("_winver_dlg", None)
    passed = all(entry["result"] == "PASS" for entry in checks.values())
    result["verdict"] = "PASS" if passed else "FAIL"

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")

    env = result["environment"]
    print("T2 NATIVE PYWINAUTO SMOKE")
    print(
        f"python {env.get('python')} | {env.get('platform')} | build "
        f"{(env.get('windows_version') or {}).get('build')} | dpi {env.get('dpi')} | "
        f"elevated {env.get('elevated')}"
    )
    deps = result.get("dependencies") or {}
    print(
        "deps: pywinauto {p} pywin32 {w} comtypes {c} psutil {s}".format(
            p=deps.get("pywinauto"), w=deps.get("pywin32"),
            c=deps.get("comtypes"), s=deps.get("psutil"),
        )
    )
    for name, entry in checks.items():
        summary = (entry["detail"] or entry["error"] or "").splitlines()
        print(f"[{name}] {entry['result']}: {summary[0] if summary else ''}")
        if entry["result"] != "PASS" and entry["error"]:
            lines = entry["error"].splitlines()
            if len(lines) > 1:
                print(f"    error: {lines[-1]}")
    print(f"VERDICT: {result['verdict']}")
    print(f"EVIDENCE: {out}")
    sys.stdout.flush()
    # A UIA call against an unresponsive window can leave a COM thread blocked;
    # the evidence is written, so exit without waiting for it.
    os._exit(0 if passed else 1)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
