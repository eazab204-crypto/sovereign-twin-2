"""The controlled target application for the native tests (T9).

The native suite must not depend on Notepad's layout surviving a Windows update,
so it drives a window this project owns: one button, one text field, one dialog,
with names that do not change between builds.

Run it with::

    python -m sovereign_twin.host.test_app

The plan named the entry point ``python -m sovereign_twin host-test-app``. That
would mean editing the Phase 0 ``cli.py``, which A17 forbids, so the app lives
here and is reached through the host package instead. The deviation is recorded
in ``docs/phase1-test-evidence.md`` and in the implementation report.

tkinter is imported inside ``main`` so that importing this module on Linux, where
the rest of the suite runs, pulls in no GUI toolkit.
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sovereign-twin-host-test-app",
                                     description="the controlled window the native tests drive")
    parser.add_argument("--title", default=TITLE)
    parser.add_argument("--exit-after", type=float, default=None,
                        help="close the window on its own after this many seconds")
    args = parser.parse_args(argv)

    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title(args.title)
    root.geometry("420x220")

    frame = ttk.Frame(root, padding=12)
    frame.pack(fill="both", expand=True)

    ttk.Label(frame, text=FIELD_LABEL).grid(row=0, column=0, sticky="w")
    field = ttk.Entry(frame, width=40, name="note_field")
    field.grid(row=0, column=1, sticky="we", pady=(0, 8))

    result = ttk.Label(frame, text="idle", name="result_label")
    result.grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 8))

    def on_ok() -> None:
        # The label is the post-condition the tests assert on: it changes only
        # when the button was really pressed.
        result.configure(text=f"pressed:{field.get()}")

    def on_dialog() -> None:
        dialog = tk.Toplevel(root)
        dialog.title(DIALOG_TITLE)
        dialog.geometry("260x120")
        body = ttk.Frame(dialog, padding=12)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Confirm the action").pack(anchor="w", pady=(0, 8))

        def confirm() -> None:
            result.configure(text="confirmed")
            dialog.destroy()

        ttk.Button(body, text=DIALOG_YES, command=confirm).pack(anchor="e")
        dialog.transient(root)

    ttk.Button(frame, text=BUTTON_NAME, command=on_ok, name="ok_button").grid(
        row=2, column=0, sticky="w")
    ttk.Button(frame, text=DIALOG_BUTTON, command=on_dialog, name="dialog_button").grid(
        row=2, column=1, sticky="e")

    if args.exit_after:
        root.after(int(args.exit_after * 1000), root.destroy)

    root.mainloop()
    return 0


if __name__ == "__main__":  # pragma: no cover - process entry
    raise SystemExit(main())
