"""The controlled test application must be able to start. Checked in seconds.

This file exists because of a one-line defect that cost seven minutes and
twenty-one timeouts: the application called ``win32gui.SetTimer``, which does not
exist, and died before its window was created. Every native test that needed the
window failed with "the test application did not open a window within 20 s", and
the traceback was going to a stream nobody read.

Two guards live here, and both run on any platform:

* the application's startup path is executed against **strict** stand-ins for the
  three pywin32 modules, which expose only the names the real modules have. Asking
  for anything else fails here, in milliseconds, instead of on a Windows machine;
* the timer it starts is checked to go through ``test_app.set_timer``, so it cannot
  quietly go back to a module that does not own the call.
"""

from __future__ import annotations

import sys
import types

import pytest

from sovereign_twin.host import test_app


#: What ``win32gui`` actually provides, as far as this application may use it.
#: Anything outside this list is a name that does not exist, which is exactly the
#: defect this file was written for.
WIN32GUI_NAMES = {
    "WNDCLASS", "CreateWindow", "RegisterClass", "SendMessage", "ShowWindow",
    "UpdateWindow", "PumpMessages", "PostQuitMessage", "GetWindowText",
    "SetWindowText", "DestroyWindow", "SetForegroundWindow", "GetParent",
    "GetDlgCtrlID", "GetClassName",
}

WIN32CON_NAMES = {
    "WM_DESTROY", "WM_COMMAND", "WM_TIMER", "WS_OVERLAPPEDWINDOW", "WS_CHILD",
    "WS_VISIBLE", "WS_BORDER", "WS_POPUP", "WS_CAPTION", "WS_SYSMENU", "WS_VSCROLL",
    "ES_LEFT", "ES_AUTOHSCROLL", "BS_PUSHBUTTON", "BS_AUTOCHECKBOX", "SW_SHOW",
    "CB_ADDSTRING", "CBS_DROPDOWNLIST", "CBN_SELCHANGE", "EN_SETFOCUS",
    "BN_CLICKED", "BM_GETCHECK",
}


class Strict:
    """A module stand-in that only has the names the real module has."""

    def __init__(self, name: str, names: set[str], overrides: dict | None = None) -> None:
        self._name = name
        self._names = names
        self._values = dict(overrides or {})

    def __getattr__(self, item: str):
        if item in self._values:
            return self._values[item]
        if item in self._names:
            def recorded(*args, **kwargs):
                return 0
            setattr(self, item, recorded)
            return recorded
        raise AttributeError(
            f"module {self._name!r} has no attribute {item!r}: the real one does not "
            f"have it either, and the application must not ask for it")


class _Function:
    """A ctypes function: settable ``restype``/``argtypes``, and callable."""

    def __init__(self, record) -> None:
        self.restype = None
        self.argtypes = None
        self._record = record

    def __call__(self, *args):
        return self._record(*args)


class FakeUser32:
    """The only Windows call the application makes outside pywin32."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.SetTimer = _Function(self._set_timer)

    def _set_timer(self, hwnd, timer_id, elapse, callback):
        self.calls.append((hwnd.value if hasattr(hwnd, "value") else hwnd,
                           timer_id.value if hasattr(timer_id, "value") else timer_id,
                           elapse, callback))
        return 42


@pytest.fixture()
def app_world(monkeypatch):
    """The three pywin32 modules, strict, plus a user32 that records its calls."""
    created: list[tuple] = []

    def create_window(*args, **kwargs):
        created.append(args)
        return 1234

    class WNDCLASS:                       # noqa: N801 - the pywin32 name
        """What pywin32's WNDCLASS is: an object with settable attributes."""

    gui = Strict("win32gui", WIN32GUI_NAMES, {"CreateWindow": create_window,
                                              "PumpMessages": lambda: None,
                                              "GetWindowText": lambda hwnd: "",
                                              "WNDCLASS": WNDCLASS})
    con = Strict("win32con", WIN32CON_NAMES, {name: 1 for name in WIN32CON_NAMES})
    api = Strict("win32api", {"GetModuleHandle", "LOWORD", "HIWORD"},
                 {"GetModuleHandle": lambda name: 99,
                  "LOWORD": lambda value: value & 0xFFFF,
                  "HIWORD": lambda value: (value >> 16) & 0xFFFF})
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setitem(sys.modules, "win32con", con)
    monkeypatch.setitem(sys.modules, "win32api", api)

    import ctypes

    user32 = FakeUser32()
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: user32, raising=False)
    return {"created": created, "user32": user32, "gui": gui}


def test_the_application_starts_against_the_names_the_real_modules_have(app_world):
    # No SetTimer on win32gui: if the application asks for one, this fails here in
    # milliseconds rather than as twenty-one native timeouts.
    assert test_app.main(["--title", "Stub App"]) == 0
    titles = [call[1] for call in app_world["created"] if len(call) > 1]
    assert "Stub App" in titles, titles
    assert app_world["user32"].calls, "the mirror timer must be started"


def test_the_mirror_timer_goes_through_the_helper(app_world):
    test_app.main(["--title", "Stub App"])
    (hwnd, timer_id, elapse, callback), = app_world["user32"].calls[:1]
    assert hwnd == 1234
    assert timer_id == test_app.MIRROR_TIMER
    assert elapse == 250
    assert callback is None


def test_exit_after_uses_its_own_timer_id(app_world):
    assert test_app.main(["--title", "Stub App", "--exit-after", "0.01"]) == 0
    ids = [call[1] for call in app_world["user32"].calls]
    assert test_app.MIRROR_TIMER in ids
    assert test_app.EXIT_TIMER in ids
    assert test_app.EXIT_TIMER != test_app.MIRROR_TIMER


def test_a_startup_failure_is_reported_rather_than_swallowed(app_world, capsys):
    # A window that cannot be created must say so on stderr and return non-zero,
    # because the tests that need it capture that stream and put it in the failure.
    def broken(*args, **kwargs):
        raise RuntimeError("CreateWindow refused")

    app_world["gui"].CreateWindow = broken
    assert test_app.main(["--title", "Stub App"]) == 2
    captured = capsys.readouterr()
    assert "failed to start" in captured.err
    assert "CreateWindow refused" in captured.err
