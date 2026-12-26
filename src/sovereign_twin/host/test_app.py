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

#: The window title the native tests look for.
TITLE = "Sovereign Host Test App"
#: The names the accessibility tree exposes, and the tests match on.
BUTTON_NAME = "OK"
FIELD_LABEL = "Note"
DIALOG_BUTTON = "Open dialog"
DIALOG_TITLE = "Confirm"
DIALOG_YES = "Yes"
RESULT_IDLE = "idle"

CLASS_NAME = "SovereignHostTestApp"
DIALOG_CLASS = "SovereignHostTestDialog"

#: Control identifiers, used only to route WM_COMMAND.
ID_BUTTON = 1001
ID_FIELD = 1002
ID_DIALOG_BUTTON = 1003
ID_RESULT = 1004
ID_YES = 1005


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

        # -- the windows ---------------------------------------------------

        def create(self) -> None:
            message_map = {
                win32con.WM_DESTROY: self.on_destroy,
                win32con.WM_COMMAND: self.on_command,
            }
            window_class = win32gui.WNDCLASS()
            window_class.hInstance = instance
            window_class.lpszClassName = CLASS_NAME
            window_class.lpfnWndProc = message_map
            win32gui.RegisterClass(window_class)

            self.hwnd = win32gui.CreateWindow(
                CLASS_NAME, args.title, win32con.WS_OVERLAPPEDWINDOW,
                100, 100, 460, 220, 0, 0, instance, None,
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
            win32gui.ShowWindow(self.hwnd, win32con.SW_SHOW)
            win32gui.UpdateWindow(self.hwnd)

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

        # -- the messages --------------------------------------------------

        def on_command(self, hwnd, msg, wparam, lparam) -> None:
            control = win32api.LOWORD(wparam)
            if control == ID_BUTTON:
                text = win32gui.GetWindowText(self.field)
                win32gui.SetWindowText(self.result, f"pressed:{text}")
            elif control == ID_DIALOG_BUTTON:
                self.open_dialog()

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
    app.create()
    if args.exit_after:
        timer = win32gui.SetTimer(app.hwnd, 1, int(args.exit_after * 1000), None)
        assert timer
    win32gui.PumpMessages()
    return 0


if __name__ == "__main__":  # pragma: no cover - process entry
    raise SystemExit(main())
