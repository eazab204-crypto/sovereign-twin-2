"""The controlled test application must start, stay up, and say why if it cannot.

This file exists because of two defects that reached a Windows machine and cost
real time. First, the application called ``win32gui.SetTimer``, which does not
exist, and died before its window was created: twenty-one tests each waited twenty
seconds and reported "did not open a window". Second, the replacement timer ran a
handler inside the message loop that returned nothing, and the application produced
an unbounded stream of tracebacks while the window kept running.

Both are checked here, on any platform, in milliseconds:

* the startup path runs against **strict** stand-ins for the three pywin32 modules
  that expose only the names the real modules have, so a call to something that does
  not exist fails here rather than on a Windows machine;
* the application is asserted to install no timer-driven work at all, because that
  is the shape both defects had: work running inside the message loop;
* a startup failure must print its traceback and return non-zero, because the tests
  that need the window capture that stream and put it in the failure message.
"""

from __future__ import annotations

import sys

import pytest

from sovereign_twin.host import test_app


#: What ``win32gui`` actually provides, as far as this application may use it.
WIN32GUI_NAMES = {
    "WNDCLASS", "CreateWindow", "RegisterClass", "SendMessage", "ShowWindow",
    "UpdateWindow", "PumpMessages", "PostQuitMessage", "GetWindowText",
    "SetWindowText", "DestroyWindow", "SetForegroundWindow", "GetParent",
    "GetDlgCtrlID", "GetClassName", "PostMessage",
}

WIN32CON_NAMES = {
    "WM_DESTROY", "WM_COMMAND", "WM_CLOSE", "WS_OVERLAPPEDWINDOW", "WS_CHILD",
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


@pytest.fixture()
def app_world(monkeypatch):
    """The three pywin32 modules, strict, and a record of every window created."""
    created: list[tuple] = []
    posted: list[tuple] = []

    class WNDCLASS:                       # noqa: N801 - the pywin32 name
        """What pywin32's WNDCLASS is: an object with settable attributes."""

    def create_window(*args, **kwargs):
        created.append(args)
        return 1234

    def post_message(*args, **kwargs):
        posted.append(args)
        return 1

    gui = Strict("win32gui", WIN32GUI_NAMES, {"CreateWindow": create_window,
                                              "PumpMessages": lambda: None,
                                              "GetWindowText": lambda hwnd: "",
                                              "PostMessage": post_message,
                                              "WNDCLASS": WNDCLASS})
    con = Strict("win32con", WIN32CON_NAMES, {name: 1 for name in WIN32CON_NAMES})
    api = Strict("win32api", {"GetModuleHandle", "LOWORD", "HIWORD"},
                 {"GetModuleHandle": lambda name: 99,
                  "LOWORD": lambda value: value & 0xFFFF,
                  "HIWORD": lambda value: (value >> 16) & 0xFFFF})
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setitem(sys.modules, "win32con", con)
    monkeypatch.setitem(sys.modules, "win32api", api)
    return {"created": created, "posted": posted, "gui": gui}


def test_the_application_starts_against_the_names_the_real_modules_have(app_world):
    # No SetTimer on win32gui: if the application asks for one, this fails here in
    # milliseconds rather than as twenty-one native timeouts.
    assert test_app.main(["--title", "Stub App"]) == 0
    titles = [call[1] for call in app_world["created"] if len(call) > 1]
    assert "Stub App" in titles, titles


def test_the_application_installs_no_timer_driven_work():
    # Both defects that reached Windows were work running inside the message loop:
    # a timer callback the module did not have, and a handler that returned nothing.
    # The application now starts none at all, and this says so.
    source = (__import__("pathlib").Path(test_app.__file__)).read_text(encoding="utf-8")
    for forbidden in ("SetTimer", "WM_TIMER", "kill_timer", "KillTimer"):
        assert forbidden not in source, (
            f"{forbidden} is back in the test application: timer-driven work inside "
            f"the message loop is the shape of both defects this file exists for")


def test_exit_after_closes_through_the_window_not_a_timer(app_world):
    assert test_app.main(["--title", "Stub App", "--exit-after", "0.05"]) == 0
    # The close is posted as WM_CLOSE, which every window already handles.
    import time

    deadline = time.time() + 2
    while time.time() < deadline and not app_world["posted"]:
        time.sleep(0.02)
    assert app_world["posted"], "no WM_CLOSE was posted by --exit-after"
    assert app_world["posted"][0][1] == 1      # win32con.WM_CLOSE in the stand-in


def test_every_handler_returns_an_lresult_even_when_it_returns_nothing():
    # pywin32 requires an integer from every message-map handler. A handler that
    # returned None raised inside the window procedure, and on a timer that fired
    # four times a second it raised forever.
    assert test_app.reply(lambda *a: None)(1, 2, 3, 4) == 0
    assert test_app.reply(lambda *a: 7)(1, 2, 3, 4) == 7
    source = (__import__("pathlib").Path(test_app.__file__)).read_text(encoding="utf-8")
    for bare in ("WM_COMMAND: self.", "WM_DESTROY: self.", "WM_COMMAND: self.on"):
        assert bare not in source, f"a handler is installed unwrapped: {bare}"


def test_a_clean_run_passes_the_check():
    test_app.check_run(0, 5.0, "test-app: showing", "test-app: showing\n")


def test_an_error_loop_is_caught_by_the_check():
    # The shape of the defect that reached the owner's machine: the window stays up
    # and the stream never stops.
    loop = ("Traceback (most recent call last):\n"
            "TypeError: WNDPROC return value cannot be converted to LRESULT\n") * 200
    with pytest.raises(AssertionError) as excinfo:
        test_app.check_run(0, 5.0, "", loop)
    assert "error loop" in str(excinfo.value) or "reported an error" in str(excinfo.value)


def test_a_run_that_dies_immediately_is_caught_by_the_check():
    with pytest.raises(AssertionError) as excinfo:
        test_app.check_run(2, 0.4, "", "test-app: the test application failed to start")
    assert "did not stay up" in str(excinfo.value) or "exit code" in str(excinfo.value)


def test_a_startup_failure_is_reported_rather_than_swallowed(app_world, capsys):
    def broken(*args, **kwargs):
        raise RuntimeError("CreateWindow refused")

    app_world["gui"].CreateWindow = broken
    assert test_app.main(["--title", "Stub App"]) == 2
    captured = capsys.readouterr()
    assert "failed to start" in captured.err
    assert "CreateWindow refused" in captured.err
