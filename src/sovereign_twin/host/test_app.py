"""The controlled target application for the native tests (T9).

A real Win32 window: ``RegisterClass`` and ``CreateWindowEx``, a real ``BUTTON``
child, a real ``EDIT`` child, and a second top-level window for the dialog test.
Real child HWNDs with real control classes are what both the win32 and the uia
backends can enumerate.

**Why it is not Tkinter any more.** The first version was a Tk window, and the
fifth native run showed what that costs: Tk draws its widgets itself and exposes
nothing to Windows accessibility, so ``read_tree`` returned one node with an empty
name and every element lookup failed while the window itself was found. That is a
property of Tk, not a defect in the reader, and it is recorded as a limitation:
the host can drive Win32 controls and cannot drive a Tk application.

Run it with::

    python -m sovereign_twin.host.test_app

The plan named the entry point ``python -m sovereign_twin host-test-app``. That
would mean editing the Phase 0 ``cli.py``, which A17 forbids, so the app lives
here and is reached through the host package instead.
"""

from __future__ import annotations

import argparse
import sys

#: The window title the native tests look for.
TITLE = "Sovereign Host Test App"
#: The names the accessibility tree exposes, and the tests match on.
BUTTON_NAME = "OK"
FIELD_LABEL = "Note"
DIALOG_BUTTON = "Open dialog"
DIALOG_TITLE = "Confirm"
DIALOG_YES = "Yes"
RESULT_IDLE = "idle"

#: The second row of controls. They exist so every advertised action has a real
#: control to act on: a combo box for ``select``, a check box for the toggling
#: form of it, a second edit for ``focus``, and a window that can be closed.
COMBO_NAME = "Choice"
COMBO_ITEMS = ("Apple", "Banana", "Cherry")
SECOND_FIELD_LABEL = "Second"
CHECK_NAME = "Enable"
CHILD_BUTTON = "Open child"
CHILD_TITLE = "Sovereign Host Test Child"
#: What the app reports about itself, in one static, so a test can verify the
#: application's own state rather than the provider's opinion of it.
STATE_LABEL = "state"
STATE_IDLE = "state:none"
#: Mirrors of the two controls a programmatic change may not notify about. A
#: selection made through UI Automation can set the control's value without the
#: application ever receiving CBN_SELCHANGE, so the application publishes the
#: control's own state on a timer instead of trusting its own notifications.
COMBO_STATE_PREFIX = "combo:"
CHECK_STATE_PREFIX = "check:"
MIRROR_TIMER = 2
#: The ``--exit-after`` timer. Distinct from the mirror, because a WM_TIMER
#: carries only the id: sharing one meant the exit was swallowed by the mirror.
EXIT_TIMER = 1

CLASS_NAME = "SovereignHostTestApp"
DIALOG_CLASS = "SovereignHostTestDialog"
CHILD_CLASS = "SovereignHostTestChild"

#: Control identifiers, used only to route WM_COMMAND.
ID_BUTTON = 1001
ID_FIELD = 1002
ID_DIALOG_BUTTON = 1003
ID_RESULT = 1004
ID_YES = 1005
ID_STATE = 1006
ID_COMBO = 1007
ID_SECOND = 1008
ID_CHECK = 1009
ID_CHILD_BUTTON = 1010


def set_timer(hwnd: int, timer_id: int, elapse_ms: int) -> int:
    """Start a WM_TIMER for this window, without guessing which module owns it.

    ``win32gui`` has no ``SetTimer``: the first native run of the extended test
    application died on ``AttributeError: module 'win32gui' has no attribute
    'SetTimer'`` before the window existed, and every test that needed the window
    timed out waiting for it. The call goes to ``user32`` through ctypes, where the
    signature is explicit and there is no module to be wrong about.
    """
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SetTimer.restype = ctypes.c_void_p
    user32.SetTimer.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                                ctypes.c_void_p)
    return int(user32.SetTimer(ctypes.c_void_p(int(hwnd)), ctypes.c_void_p(int(timer_id)),
                               int(elapse_ms), None) or 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sovereign-twin-host-test-app",
                                     description="the controlled window the native tests drive")
    parser.add_argument("--title", default=TITLE)
    parser.add_argument("--exit-after", type=float, default=None,
                        help="close the window on its own after this many seconds")
    args = parser.parse_args(argv)

    import win32api
    import win32con
    import win32gui

    instance = win32api.GetModuleHandle(None)

    class App:
        def __init__(self) -> None:
            self.hwnd = None
            self.field = None
            self.result = None
            self.dialog = None
            self.state = None
            self.combo_state = None
            self.check_state = None
            self.combo = None
            self.second = None
            self.check = None
            self.child = None

        # -- the windows ---------------------------------------------------

        def create(self) -> None:
            message_map = {
                win32con.WM_DESTROY: self.on_destroy,
                win32con.WM_COMMAND: self.on_command,
                win32con.WM_TIMER: self.on_timer,
            }
            window_class = win32gui.WNDCLASS()
            window_class.hInstance = instance
            window_class.lpszClassName = CLASS_NAME
            window_class.lpfnWndProc = message_map
            win32gui.RegisterClass(window_class)

            # Registered once, not per open: RegisterClass refuses a class that
            # already exists, and a window that can be closed and reopened must not
            # fail on its second opening.
            child_class = win32gui.WNDCLASS()
            child_class.hInstance = instance
            child_class.lpszClassName = CHILD_CLASS
            child_class.lpfnWndProc = {win32con.WM_DESTROY: self.on_child_destroy}
            win32gui.RegisterClass(child_class)

            self.hwnd = win32gui.CreateWindow(
                CLASS_NAME, args.title, win32con.WS_OVERLAPPEDWINDOW,
                100, 100, 520, 380, 0, 0, instance, None,
            )

            win32gui.CreateWindow("STATIC", FIELD_LABEL, win32con.WS_CHILD | win32con.WS_VISIBLE,
                                  16, 16, 60, 20, self.hwnd, 0, instance, None)
            self.field = win32gui.CreateWindow(
                "EDIT", "", win32con.WS_CHILD | win32con.WS_VISIBLE | win32con.WS_BORDER
                | win32con.ES_LEFT | win32con.ES_AUTOHSCROLL,
                80, 14, 340, 24, self.hwnd, ID_FIELD, instance, None,
            )
            win32gui.CreateWindow(
                "BUTTON", BUTTON_NAME, win32con.WS_CHILD | win32con.WS_VISIBLE
                | win32con.BS_PUSHBUTTON,
                16, 60, 90, 30, self.hwnd, ID_BUTTON, instance, None,
            )
            win32gui.CreateWindow(
                "BUTTON", DIALOG_BUTTON, win32con.WS_CHILD | win32con.WS_VISIBLE
                | win32con.BS_PUSHBUTTON,
                120, 60, 140, 30, self.hwnd, ID_DIALOG_BUTTON, instance, None,
            )
            self.result = win32gui.CreateWindow(
                "STATIC", RESULT_IDLE, win32con.WS_CHILD | win32con.WS_VISIBLE,
                16, 110, 400, 24, self.hwnd, ID_RESULT, instance, None,
            )
            # -- the second row: one real control per advertised action ------
            # Each step is marked on stderr before it runs. A startup failure then
            # names the call that failed instead of leaving "did not open a window"
            # as the whole story.
            self.mark("combo label")
            win32gui.CreateWindow("STATIC", COMBO_NAME, win32con.WS_CHILD | win32con.WS_VISIBLE,
                                  16, 150, 60, 20, self.hwnd, 0, instance, None)
            self.mark("combo box")
            self.combo = win32gui.CreateWindow(
                "COMBOBOX", "", win32con.WS_CHILD | win32con.WS_VISIBLE
                | win32con.CBS_DROPDOWNLIST | win32con.WS_VSCROLL,
                80, 148, 180, 120, self.hwnd, ID_COMBO, instance, None,
            )
            self.mark("combo items")
            for item in COMBO_ITEMS:
                self.add_combo_item(item)
            self.mark("second field")
            win32gui.CreateWindow("STATIC", SECOND_FIELD_LABEL,
                                  win32con.WS_CHILD | win32con.WS_VISIBLE,
                                  16, 190, 60, 20, self.hwnd, 0, instance, None)
            self.second = win32gui.CreateWindow(
                "EDIT", "", win32con.WS_CHILD | win32con.WS_VISIBLE | win32con.WS_BORDER
                | win32con.ES_LEFT | win32con.ES_AUTOHSCROLL,
                80, 188, 180, 24, self.hwnd, ID_SECOND, instance, None,
            )
            self.mark("check box")
            self.check = win32gui.CreateWindow(
                "BUTTON", CHECK_NAME, win32con.WS_CHILD | win32con.WS_VISIBLE
                | win32con.BS_AUTOCHECKBOX,
                280, 188, 120, 24, self.hwnd, ID_CHECK, instance, None,
            )
            self.mark("child button")
            win32gui.CreateWindow(
                "BUTTON", CHILD_BUTTON, win32con.WS_CHILD | win32con.WS_VISIBLE
                | win32con.BS_PUSHBUTTON,
                16, 230, 120, 30, self.hwnd, ID_CHILD_BUTTON, instance, None,
            )
            self.mark("state labels")
            self.state = win32gui.CreateWindow(
                "STATIC", STATE_IDLE, win32con.WS_CHILD | win32con.WS_VISIBLE,
                16, 275, 300, 24, self.hwnd, ID_STATE, instance, None,
            )
            self.combo_state = win32gui.CreateWindow(
                "STATIC", COMBO_STATE_PREFIX + "none",
                win32con.WS_CHILD | win32con.WS_VISIBLE,
                330, 275, 170, 24, self.hwnd, 0, instance, None,
            )
            self.check_state = win32gui.CreateWindow(
                "STATIC", CHECK_STATE_PREFIX + "off",
                win32con.WS_CHILD | win32con.WS_VISIBLE,
                16, 300, 200, 24, self.hwnd, 0, instance, None,
            )
            self.mark("mirror timer")
            set_timer(self.hwnd, MIRROR_TIMER, 250)
            self.mark("showing")
            win32gui.ShowWindow(self.hwnd, win32con.SW_SHOW)
            win32gui.UpdateWindow(self.hwnd)

        def mark(self, step: str) -> None:
            """Say where startup got to, on stderr, before the step that may fail."""
            print(f"test-app: {step}", file=sys.stderr, flush=True)

        def add_combo_item(self, item: str) -> None:
            """Add one item, by the plain call and then by an explicit buffer.

            ``SendMessage`` with a Python string is the usual idiom and works on
            pywin32 builds that marshal it; where it does not, the string is passed
            as a null-terminated buffer instead. A failure here must not stop the
            application: an empty combo box makes one test fail with a message,
            while an exception here takes down all twenty-one.
            """
            try:
                win32gui.SendMessage(self.combo, win32con.CB_ADDSTRING, 0, item)
                return
            except Exception as exc:
                print(f"test-app: CB_ADDSTRING as a string failed: {exc!r}", file=sys.stderr, flush=True)
            try:
                win32gui.SendMessage(self.combo, win32con.CB_ADDSTRING, 0,
                                     item.encode("utf-16-le") + b"\x00\x00")
            except Exception as exc:
                print(f"test-app: CB_ADDSTRING as a buffer failed: {exc!r}", file=sys.stderr, flush=True)

        def open_dialog(self) -> None:
            if self.dialog:
                win32gui.SetForegroundWindow(self.dialog)
                return
            message_map = {win32con.WM_DESTROY: self.on_dialog_destroy,
                           win32con.WM_COMMAND: self.on_dialog_command}
            window_class = win32gui.WNDCLASS()
            window_class.hInstance = instance
            window_class.lpszClassName = DIALOG_CLASS
            window_class.lpfnWndProc = message_map
            win32gui.RegisterClass(window_class)
            # A real dialog: a popup window owned by the main window. Owned, not
            # child - a child window is not a window as far as the window list is
            # concerned, and a real application's dialog is its own top-level
            # window with an owner.
            self.dialog = win32gui.CreateWindow(
                DIALOG_CLASS, DIALOG_TITLE,
                win32con.WS_POPUP | win32con.WS_CAPTION | win32con.WS_SYSMENU,
                200, 200, 280, 140, self.hwnd, 0, instance, None,
            )
            win32gui.CreateWindow("STATIC", "Confirm the action",
                                  win32con.WS_CHILD | win32con.WS_VISIBLE,
                                  16, 16, 220, 20, self.dialog, 0, instance, None)
            win32gui.CreateWindow("BUTTON", DIALOG_YES,
                                  win32con.WS_CHILD | win32con.WS_VISIBLE
                                  | win32con.BS_PUSHBUTTON,
                                  170, 60, 80, 28, self.dialog, ID_YES, instance, None)
            win32gui.ShowWindow(self.dialog, win32con.SW_SHOW)

        def open_child(self) -> None:
            """A second top-level window, so ``close_window`` has something to close."""
            if self.child:
                win32gui.SetForegroundWindow(self.child)
                return
            self.child = win32gui.CreateWindow(
                CHILD_CLASS, CHILD_TITLE,
                win32con.WS_OVERLAPPEDWINDOW,
                560, 120, 300, 160, 0, 0, instance, None,
            )
            win32gui.CreateWindow("STATIC", "child window",
                                  win32con.WS_CHILD | win32con.WS_VISIBLE,
                                  16, 16, 200, 20, self.child, 0, instance, None)
            win32gui.ShowWindow(self.child, win32con.SW_SHOW)
            self.report("child:open")

        def on_child_destroy(self, hwnd, msg, wparam, lparam) -> None:
            self.child = None

        def on_timer(self, hwnd, msg, wparam, lparam) -> None:
            if wparam == EXIT_TIMER:
                win32gui.PostQuitMessage(0)
                return
            if wparam != MIRROR_TIMER:
                return
            try:
                self.mirror()
            except Exception:
                # Publishing state is a convenience for the tests. It must never
                # be able to take the application down: a timer that raises inside
                # the message loop kills the window the tests are driving, and the
                # failure then looks like "the application did not start".
                pass

        def mirror(self) -> None:
            """Publish what the two controls actually hold, however they changed."""
            if not self.combo_state or not self.check_state:
                return
            text = win32gui.GetWindowText(self.combo) or "none"
            wanted = COMBO_STATE_PREFIX + text
            if win32gui.GetWindowText(self.combo_state) != wanted:
                win32gui.SetWindowText(self.combo_state, wanted)
            checked = win32gui.SendMessage(self.check, win32con.BM_GETCHECK, 0, 0)
            wanted = CHECK_STATE_PREFIX + ("on" if checked else "off")
            if win32gui.GetWindowText(self.check_state) != wanted:
                win32gui.SetWindowText(self.check_state, wanted)

        def report(self, text: str) -> None:
            """Record what the application saw, for a test to read back."""
            win32gui.SetWindowText(self.state, text)

        # -- the messages --------------------------------------------------

        def on_command(self, hwnd, msg, wparam, lparam) -> None:
            control = win32api.LOWORD(wparam)
            notice = win32api.HIWORD(wparam)
            if control == ID_BUTTON:
                text = win32gui.GetWindowText(self.field)
                win32gui.SetWindowText(self.result, f"pressed:{text}")
            elif control == ID_DIALOG_BUTTON:
                self.open_dialog()
            elif control == ID_COMBO and notice == win32con.CBN_SELCHANGE:
                self.report(f"combo:{win32gui.GetWindowText(self.combo)}")
            elif control == ID_CHECK and notice == win32con.BN_CLICKED:
                checked = win32gui.SendMessage(self.check, win32con.BM_GETCHECK, 0, 0)
                self.report("checked" if checked else "unchecked")
            elif control == ID_SECOND and notice == win32con.EN_SETFOCUS:
                self.report("focus:second")
            elif control == ID_CHILD_BUTTON:
                self.open_child()

        def on_dialog_command(self, hwnd, msg, wparam, lparam) -> None:
            if win32api.LOWORD(wparam) == ID_YES:
                win32gui.SetWindowText(self.result, "confirmed")
                win32gui.DestroyWindow(self.dialog)
                self.dialog = None

        def on_dialog_destroy(self, hwnd, msg, wparam, lparam) -> None:
            self.dialog = None

        def on_destroy(self, hwnd, msg, wparam, lparam) -> None:
            win32gui.PostQuitMessage(0)

    app = App()
    try:
        app.create()
    except Exception:
        # A startup failure must be legible: the tests capture this stream and put
        # it in the failure message, because "the application did not open a
        # window" with no traceback is a mystery that costs twenty timeouts.
        import traceback

        traceback.print_exc()
        print("the test application failed to start", file=sys.stderr, flush=True)
        return 2
    if args.exit_after:
        timer = set_timer(app.hwnd, EXIT_TIMER, int(args.exit_after * 1000))
        if not timer:
            print("test-app: the exit timer could not be set", file=sys.stderr, flush=True)
            return 3
    win32gui.PumpMessages()
    return 0


if __name__ == "__main__":  # pragma: no cover - process entry
    raise SystemExit(main())
