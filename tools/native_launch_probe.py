"""Why did a launched app not show a window? One run, no guessing.

The two native launch tests fail with "the process started but no window owned by
pid N appeared within 20 s". The backend's own loop gives no detail: it does not
capture the child's output, and it only reports the timeout. This probe launches
the same app the same way and prints, every half second, every window the desktop
provider can see with its pid and title, then the child's own stdout and stderr.

Run it from the repository root:

    python tools/native_launch_probe.py
"""

from __future__ import annotations

import subprocess
import sys
import time

from sovereign_twin.host import test_app
from sovereign_twin.host.windows_backend import default_backend


def main() -> int:
    backend = default_backend()
    if backend.__class__.__name__ == "NullBackend":
        print("no Windows desktop provider on this platform")
        return 2
    command = [sys.executable, "-m", "sovereign_twin.host.test_app",
               "--title", "Probe App"]
    print("python:", sys.executable)
    print("command:", subprocess.list2cmdline(command))
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    print("launched pid:", process.pid)
    seen: dict[int, str] = {}
    deadline = time.time() + 20
    while time.time() < deadline:
        try:
            windows = backend.list_windows()
        except Exception as exc:  # noqa: BLE001 - the error is the finding
            print("list_windows raised:", repr(exc))
            windows = ()
        for window in windows:
            key = int(getattr(window, "handle", 0))
            if key not in seen:
                seen[key] = window.title
                print(f"  window handle={key} pid={window.process_id} title={window.title!r}")
        if any(window.process_id == process.pid for window in windows):
            print("RESULT: a window owned by the launched pid is visible")
            break
        if process.poll() is not None:
            print("RESULT: the process exited, code", process.returncode)
            break
        time.sleep(0.5)
    else:
        print("RESULT: no window owned by the launched pid within 20 s")
    if process.poll() is None:
        process.terminate()
    out, err = process.communicate(timeout=20)
    print("child stdout:", out.decode("utf-8", "replace").strip() or "(nothing)")
    print("child stderr:", err.decode("utf-8", "replace").strip() or "(nothing)")
    print("app title constant:", test_app.TITLE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
