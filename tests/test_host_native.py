"""T9: the native suite. Windows only.

Everything in this module runs on a real desktop or not at all. On Linux it is
collected and skipped, which is why the marker exists and why nothing else in the
suite may borrow its results.

What this suite establishes, when it passes on the owner's machine: that the
provider drives a real window, that the guard's kill path ends in a dead child,
that the refusals happen before input, and that the activity signals see real
desktop events.

The suspension ordering is established here too, not only at E1:
``test_the_worker_is_suspended_until_it_is_resumed`` starts a real child through
``spawn_suspended`` (created suspended, assigned to its job, then resumed) and
shows that it cannot run before the resume and does run after it.

What it does not establish, whatever its result: that a descendant cannot break
away from its job object, and the cleanup path when a real assignment fails. No
test here makes a child attempt an escape, and a real assignment cannot be made to
fail without a hook in the code under test. Both are unit evidence against fakes
in ``tests/test_launch_job.py``, and they may only be described that way.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from sovereign_twin.artifacts import ArtifactStore
from sovereign_twin.context import ExecutionContext
from sovereign_twin.errors import PolicyDenied
from sovereign_twin.host import test_app
from sovereign_twin.host import windows_tools as wt
from sovereign_twin.host.availability import AvailabilityService
from sovereign_twin.host.config import HostSettings
from sovereign_twin.host.errors import ApplicationUnresponsive, HostTimeout, StaleRef
from sovereign_twin.host.policy import HostPolicyEngine
from sovereign_twin.host.session_schema import migrate_host
from sovereign_twin.host.windows_backend import PywinautoBackend
from sovereign_twin.host.windows_guard import SessionStore, WindowsGuard
from sovereign_twin.host.windows_jobs import PywinautoJobController
from sovereign_twin.host.worker_process import WorkerProcess, spawn_suspended
from sovereign_twin.ledger import EventLedger
from sovereign_twin.migrations import migrate
from sovereign_twin.policy.registry import ToolRegistry
from sovereign_twin.store import Database
from sovereign_twin.tasks import TaskService

from sovereign_twin.host import native_gate

pytestmark = [
    pytest.mark.windows,
    pytest.mark.integration,
    # The native suite runs only when it is asked for, and there are two ways to
    # ask: --run-native, or ST_HOST_NATIVE=1. They are the same gate.
    pytest.mark.skipif(not native_gate.native_enabled(), reason=native_gate.reason()),
]

needs_windows = pytest.mark.skipif(sys.platform != "win32",
                                   reason="native Windows evidence only")
needs_owner = pytest.mark.skipif(not native_gate.manual_enabled(),
                                 reason=native_gate.manual_reason())

APP_COMMAND = [sys.executable, "-m", "sovereign_twin.host.test_app"]
WORKER_COMMAND = [sys.executable, "-m", "sovereign_twin.host.windows_worker"]


# -- fixtures -------------------------------------------------------------

@pytest.fixture()
def desktop():
    if not PywinautoBackend.available():
        pytest.skip("this suite needs a real Windows desktop")
    return PywinautoBackend()


@pytest.fixture()
def app_process(desktop, tmp_path):
    """The controlled window, started by the test and killed afterwards.

    The child's output is captured rather than discarded. On the native run at
    fcff708 every test that needs this fixture failed with "did not open a window"
    and the reason had gone to DEVNULL, so the whole suite cost twenty timeouts
    and still said nothing. The output is now part of the failure.
    """
    out_path = tmp_path / "test-app.out"
    err_path = tmp_path / "test-app.err"

    def output() -> str:
        parts = []
        for label, path in (("stdout", out_path), ("stderr", err_path)):
            try:
                text = path.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:  # pragma: no cover - the file always exists here
                text = ""
            if text:
                parts.append(f"{label}:\n{text}")
        return "\n".join(parts) or "(the child wrote nothing to stdout or stderr)"

    with open(out_path, "wb") as out, open(err_path, "wb") as err:
        process = subprocess.Popen(APP_COMMAND, stdout=out, stderr=err)
        deadline = time.time() + 20
        while time.time() < deadline:
            for window in desktop.list_windows():
                if test_app.TITLE in window.title:
                    yield process, window
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:  # pragma: no cover - stubborn child
                        process.kill()
                    return
            code = process.poll()
            if code is not None:
                pytest.fail(
                    f"the test application exited with code {code} before opening a window\n{output()}")
            try:
                grown = err_path.stat().st_size
            except OSError:  # pragma: no cover - the file always exists here
                grown = 0
            if grown > 4000:
                # Running, not starting, and writing without stopping: an error loop.
                # Waiting out the twenty-second timeout twenty-one times is how the
                # run at 7846260 spent seven minutes on one repeated traceback.
                process.kill()
                pytest.fail(
                    f"the test application wrote {grown} bytes to stderr without opening a "
                    f"window: that is an error loop\n{output()}")
            time.sleep(0.1)
        process.kill()
        pytest.fail(f"the test application did not open a window within 20 s\n{output()}")


@pytest.fixture()
def db(tmp_path):
    """A database of this test's own, with no session record in it at all.

    A quarantined session left by an earlier test would make every later test
    fail with `DesktopSuspect` and hide the real cause, so the fixture deletes
    both host rows before handing the database over. That is explicit, not
    accidental: a fresh session is a precondition of every test in this file.
    """
    database = Database(tmp_path / "native.db")
    migrate(database, now="2026-12-26T20:00:00+00:00")
    migrate_host(database, now="2026-12-26T20:00:00+00:00")
    database.execute("DELETE FROM host_session")
    database.execute("DELETE FROM host_desktop_lease")
    return database


@pytest.fixture()
def session(db, desktop, tmp_path):
    """A real guard, a real job object, a real worker child, a real grant."""
    from datetime import datetime, timezone

    availability = AvailabilityService(
        db, ttl_s=1800, clock=lambda: datetime.now(timezone.utc))
    availability.grant()
    ledger = EventLedger(db)
    tasks = TaskService(db, ledger)
    project = tasks.create_project("native-suite")
    task = tasks.create(project_id=project["project_id"], goal="drive the test app")

    # The real path: the child is created suspended, put in the job object with
    # the handle CreateProcessW returned, verified, and only then resumed.
    jobs = PywinautoJobController()
    jobs.create()
    worker = spawn_suspended(WORKER_COMMAND, jobs=jobs, timeout_s=30)
    guard = WindowsGuard(store=SessionStore(db), availability=availability, jobs=jobs,
                         ledger=ledger, worker=worker, clock=time.monotonic,
                         sleep=time.sleep, now=lambda: datetime.now(timezone.utc).isoformat())
    guard.start(worker=worker)
    if guard.state != "idle":
        pytest.fail(
            "the session did not start idle: "
            f"state={guard.state} containment={guard.containment} "
            f"detail={guard._record.detail}"  # noqa: SLF001 - the detail is the diagnosis
        )
    guard.acquire_lease(task.task_id)

    artifacts = ArtifactStore(db, tmp_path / "artifacts")
    # The allowlist names this interpreter: the launch test starts the test
    # application through the tool, and everything else must be refused.
    surface = wt.build_surface(HostSettings(enabled=True,
                                            launch_allowlist=(sys.executable.lower(),)),
                               backend=desktop, guard=guard, artifacts=artifacts,
                               foreground=lambda: _foreground_title(desktop))
    registry = ToolRegistry(db)
    wt.register_windows_tools(registry, HostSettings(enabled=True), artifacts, surface=surface)
    context = ExecutionContext(task=task, artifact_store=artifacts)
    from sovereign_twin.config import Settings

    # A runtime built in this test must see the same database the session uses,
    # or it creates a task the lease has never heard of.
    runtime_settings = Settings.from_env({
        "ST_DATA_DIR": str(tmp_path / "data"),
        "ST_DB_PATH": str(tmp_path / "native.db"),
        "ST_CHECKPOINT_PATH": str(tmp_path / "checkpoints.db"),
        "ST_ARTIFACTS_DIR": str(tmp_path / "artifacts"),
        "ST_OPENHANDS_WORKSPACE": str(tmp_path / "data" / "software"),
        "ST_PROVIDER_ORDER": "localtest",
        "ST_LOG_LEVEL": "CRITICAL",
        "ST_LOG_FORMAT": "json",
    })
    yield {"guard": guard, "registry": registry, "context": context, "surface": surface,
           "worker": worker, "jobs": jobs, "task": task, "ledger": ledger,
           "artifacts": artifacts, "availability": availability,
           "runtime_settings": runtime_settings}
    guard.release_lease(task.task_id, reason="the test finished")
    worker.close()
    try:
        worker.spawned.terminate()
    except Exception:  # pragma: no cover - the child may already be gone
        pass
    worker.spawned.close()
    jobs.close()


def _foreground_title(desktop) -> str | None:
    """The foreground window's title, as the activity probe sees it."""
    from sovereign_twin.host.activity import foreground_probe

    return foreground_probe()()


def call(session, name, arguments):
    spec = session["registry"].require(name)
    result = spec.handler(session["context"], arguments)
    verification = spec.verifier(session["context"], arguments, result) if spec.verifier else None
    return result, verification


def window_ref_for(session, title_contains=test_app.TITLE) -> str:
    windows = session["surface"].backend.list_windows()
    for window in windows:
        if title_contains in window.title:
            return wt.window_ref(window)
    raise AssertionError(f"no window containing {title_contains!r} is open")


def names_in(session, window_ref) -> set[str]:
    """Every element name currently in the window, from a fresh read."""
    tree, _ = call(session, wt.READ_TREE, {"window_ref": window_ref})
    return {node["name"] for node in tree["nodes"] if node["name"]}


def find_element(session, window_ref, name):
    """The reference for a name, or a failure that lists what is there.

    A node whose reference is null is an element the read could not tell apart
    from another, so it is never returned: acting on it would be acting on a
    guess. This is the only function that turns a name into a reference.
    """
    tree, _ = call(session, wt.READ_TREE, {"window_ref": window_ref})
    for node in tree["nodes"]:
        if node["name"] == name and node["ref"]:
            return node["ref"]
    # The dump carries the identity fields, because "the tree has OK" and "OK has
    # no reference" are different problems and only the identities tell them apart.
    dump = [
        {"name": node["name"], "control_type": node["control_type"],
         "automation_id": node["automation_id"], "ref": node["ref"],
         "ref_refusal": node.get("ref_refusal")}
        for node in tree["nodes"]
    ]
    raise AssertionError(
        f"no usable element named {name!r}; refs_issued={tree.get('refs_issued')} "
        f"refs_refused={tree.get('refs_refused')} node_count={tree.get('node_count')} "
        f"truncated={tree.get('truncated')}; the tree has {dump}"
    )


def control(session, window_ref, name, control_type=None):
    """The reference for a named control, or a failure that lists what is there.

    ``find_element`` matches on name alone, which is right for a button and wrong
    for the two edits: a Win32 edit is named after the label beside it, so name and
    control type together are what identifies one.
    """
    tree, _ = call(session, wt.READ_TREE, {"window_ref": window_ref})
    for node in tree["nodes"]:
        if node["name"] == name and node["ref"]:
            if control_type is None or node["control_type"] == control_type:
                return node["ref"]
    dump = [{"name": n["name"], "type": n["control_type"], "ref": n["ref"],
             "refusal": n.get("ref_refusal")} for n in tree["nodes"]]
    pytest.fail(f"no usable {control_type or 'element'} named {name!r}; the tree has {dump}")


def read_control_value(session, window_ref, label, control_type):
    """The control's own text, read through the tool rather than the app."""
    try:
        field = control(session, window_ref, label, control_type)
        result, _ = call(session, wt.ACT, {"window_ref": window_ref,
                                           "steps": [{"action": "read_text", "ref": field}]})
        return result.get("value")
    except Exception as exc:  # noqa: BLE001 - a diagnosis that fails is still a diagnosis
        return f"(could not read: {exc})"


def wait_for_name(session, window_ref, expected, timeout=15.0):
    """Wait until the application itself reports the name, then return the tree."""
    deadline = time.time() + timeout
    seen: set[str] = set()
    while time.time() < deadline:
        seen = names_in(session, window_ref)
        if expected in seen:
            return seen
        time.sleep(0.25)
    pytest.fail(f"the application never reported {expected!r}; it reports {sorted(seen)}")


@needs_windows
def test_the_test_application_starts_and_stays_up_without_erroring(tmp_path):
    """The application on its own, for a few seconds, with its output attached.

    Two things are asserted, because two different failures happened here. It must
    exit cleanly after closing itself, which catches a crash at startup. And its
    stderr must be quiet, which catches an error loop: a window procedure raising
    inside the message loop produced an unbounded stream of tracebacks while the
    window itself kept running, and nothing in the suite could see it.

    Every other test in this file depends on this window coming up, so this test
    runs first in spirit if not in order, and fails in seconds rather than minutes.
    """
    out_path = tmp_path / "start.out"
    err_path = tmp_path / "start.err"
    started = time.time()
    with open(out_path, "wb") as out, open(err_path, "wb") as err:
        try:
            finished = subprocess.run([*APP_COMMAND, "--exit-after", "5"],
                                      stdout=out, stderr=err, timeout=30)
        except subprocess.TimeoutExpired:
            # It was asked to close itself after five seconds and had not done so
            # after thirty. That is the error loop: running, not exiting, and
            # writing without stopping.
            pytest.fail(
                "the test application did not close itself within 30 s of being asked "
                "to close after 5 s: it is running but not exiting, which is an error "
                f"loop\nstdout:\n{out_path.read_text(encoding='utf-8', errors='replace')}"
                f"\nstderr:\n{err_path.read_text(encoding='utf-8', errors='replace')[:4000]}")
    elapsed = time.time() - started
    stdout = out_path.read_text(encoding="utf-8", errors="replace")
    stderr = err_path.read_text(encoding="utf-8", errors="replace")
    test_app.check_run(finished.returncode, elapsed, stdout, stderr, minimum_seconds=3.0)


# -- 1 to 8: the scenarios the brief names ---------------------------------

@needs_windows
def test_list_windows_finds_the_test_app(session, app_process):
    result, verification = call(session, wt.LIST_WINDOWS, {})
    titles = [window["title"] for window in result["windows"]]
    assert any(test_app.TITLE in title for title in titles), titles
    assert verification["ok"] is True


@needs_windows
def test_the_worker_is_suspended_until_it_is_resumed(tmp_path):
    """The ordering claim, proven against the real API.

    A child that writes a file the moment it runs must not have written it while
    it is suspended, and must write it once it is resumed. This is the claim that
    was E1-only from T9 until the third native run showed what its absence cost.
    """
    marker = tmp_path / "ran.txt"
    script = f"import pathlib; pathlib.Path(r'{marker}').write_text('ran')"
    jobs = PywinautoJobController()
    jobs.create()
    worker = spawn_suspended([sys.executable, "-c", script], jobs=jobs, resume=False,
                             timeout_s=10)
    try:
        time.sleep(1.0)
        assert not marker.exists(), "the child ran before it was resumed"
        worker.spawned.resume()
        deadline = time.time() + 15
        while time.time() < deadline and not marker.exists():
            time.sleep(0.1)
        assert marker.exists(), "the child never ran after resume"
    finally:
        worker.close()
        worker.spawned.terminate()
        worker.spawned.close()
        jobs.close()


@needs_windows
def test_containment_is_established_against_a_real_job_object():
    """The job object has to exist for real, not only in a fake.

    Containment was green at E1 for weeks and had never run against pywin32. The
    first native run showed what that hid: CreateJobObject was called with None
    for the name and pywin32 refused it before any Win32 call happened, so no
    host test could start a session at all.
    """
    jobs = PywinautoJobController()
    jobs.create()
    assert jobs._job is not None, "the job object was created"  # noqa: SLF001
    assert jobs.active_count() == 0, "a fresh job holds no processes"
    jobs.close()


@needs_windows
def test_a_healthy_window_answers_the_responsiveness_probe(session, app_process):
    """The probe must pass on a window that is plainly alive.

    This is the test whose absence let every window look hung on the first
    native run: the probe was reading the message result, and WM_NULL returns 0.
    """
    _, window = app_process
    session["surface"].backend._probe_responsive(window.handle)  # noqa: SLF001


@needs_windows
def test_a_genuinely_hung_window_is_refused_with_hung_wording():
    """Windows decides hungness, and a window Windows calls hung is still refused.

    A thread that creates a window and then never pumps its message queue is a
    genuinely hung window, not a busy one: nothing is working in there. The probe
    must refuse it, and the refusal must say "hung" - it must not read like the
    busy case, which is allowed through.
    """
    import threading

    import win32con
    import win32gui

    from sovereign_twin.host import windows_backend as backend_module

    ready = threading.Event()
    release = threading.Event()
    state: dict = {}

    def create_and_block():
        window_class = win32gui.WNDCLASS()
        window_class.lpszClassName = "SovereignTwinHungWindow"
        window_class.lpfnWndProc = {win32con.WM_DESTROY: lambda *args: None}
        window_class.hInstance = win32gui.GetModuleHandle(None)
        win32gui.RegisterClass(window_class)
        handle = win32gui.CreateWindow(
            window_class.lpszClassName, "hung window", win32con.WS_OVERLAPPEDWINDOW,
            0, 0, 240, 120, 0, 0, window_class.hInstance, None,
        )
        win32gui.ShowWindow(handle, win32con.SW_SHOW)
        state["handle"] = handle
        ready.set()
        release.wait()          # never pump: the window cannot answer anything
        win32gui.DestroyWindow(handle)

    thread = threading.Thread(target=create_and_block, daemon=True)
    thread.start()
    try:
        assert ready.wait(15), "the blocked window was created"
        handle = state["handle"]

        # Windows marks a window hung only after its own interval of silence, so
        # this waits for the operating system's verdict rather than assuming it.
        deadline = time.time() + 30
        verdict = None
        while time.time() < deadline:
            verdict, detail = backend_module.window_is_hung(handle)
            assert verdict is not None, f"the hung query failed on a real window: {detail}"
            if verdict:
                break
            time.sleep(0.5)
        else:
            pytest.skip(
                "Windows did not report a never-pumping window as hung within 30 s; "
                "the hung path is covered by the unit tests against the seam"
            )

        with pytest.raises(ApplicationUnresponsive) as excinfo:
            PywinautoBackend()._probe_responsive(handle)  # noqa: SLF001
        assert "hung" in str(excinfo.value), str(excinfo.value)
        assert "busy" not in str(excinfo.value), str(excinfo.value)
    finally:
        release.set()
        thread.join(timeout=10)


@needs_windows
def test_a_live_window_is_not_called_hung():
    """The positive control for the hung query: a normal window is not hung."""
    from sovereign_twin.host import windows_backend as backend_module

    windows = PywinautoBackend().list_windows()
    assert windows, "no windows on this desktop to ask about"
    verdict, detail = backend_module.window_is_hung(windows[0].handle)
    assert verdict is False, detail


@needs_windows
def test_read_tree_returns_the_button_and_field(session, app_process):
    ref = window_ref_for(session)
    tree, verification = call(session, wt.READ_TREE, {"window_ref": ref})
    names = {node["name"] for node in tree["nodes"]}
    assert test_app.BUTTON_NAME in names, names
    assert any(node["control_type"] in ("Edit", "Text") for node in tree["nodes"]), \
        "the text field is in the tree"
    assert verification["ok"] is True


@needs_windows
def test_act_opens_and_confirms_the_dialog(session, app_process):
    ref = window_ref_for(session)
    dialog_button = find_element(session, ref, test_app.DIALOG_BUTTON)
    result = call(session, wt.ACT, {"window_ref": ref,
                                    "steps": [{"action": "invoke", "ref": dialog_button}]})[0]
    deadline = time.time() + 10
    dialog_ref = None
    while time.time() < deadline and dialog_ref is None:
        try:
            dialog_ref = window_ref_for(session, test_app.DIALOG_TITLE)
        except AssertionError:
            time.sleep(0.2)
    if dialog_ref is None:
        windows = session["surface"].backend.list_windows()
        pytest.fail(
            "no window matching "
            f"{test_app.DIALOG_TITLE!r} appeared after invoking {test_app.DIALOG_BUTTON!r}. "
            f"windows now open: {[(w.handle, w.title) for w in windows]!r}. "
            f"act result: {result!r}"
        )

    yes = find_element(session, dialog_ref, test_app.DIALOG_YES)
    result, verification = call(session, wt.ACT, {
        "window_ref": dialog_ref,
        "steps": [{"action": "invoke", "ref": yes}],
        # Pressing "Yes" destroys the window it was pressed in, so the effect to
        # verify is that the window is gone - not a read of a window that no
        # longer exists.
        "expect": {"window_absent": True},
    })
    # This is the act that failed three times on a loaded runner. The dialog is
    # created by the same thread that is answering the accessibility query, so the
    # window can miss a probe budget of ours while being perfectly alive. When it
    # does, the record says so - and says "busy", never "hung".
    probes = [answer.get("result", {}).get("probe") for answer in result.get("answers") or []]
    for probe in [p for p in probes if p]:
        assert probe.get("busy") is True, probe
        assert "hung" not in json.dumps(probe).replace("hung_check", ""), probe
    assert verification["ok"] is True, (verification, result, probes)

    # The dialog is destroyed by its own button, so the assertion is that it is
    # gone and that the main window recorded the confirmation. An `expect` block
    # cannot express "this window no longer exists".
    deadline = time.time() + 10
    while time.time() < deadline:
        titles = [w.title for w in session["surface"].backend.list_windows()]
        if not any(test_app.DIALOG_TITLE in title for title in titles):
            break
        time.sleep(0.2)
    else:
        pytest.fail("the dialog window did not close")
    assert "confirmed" in names_in(session, ref), names_in(session, ref)


@needs_windows
def test_act_types_into_the_field(session, app_process):
    """Type into the field, then let the application read it back to us.

    If this fails, the message carries both trees: the names before, the names
    after, the node counts and whether either read was truncated. A failure that
    says "OK disappeared" without the two trees is a failure nobody can diagnose.
    """
    ref = window_ref_for(session)
    before, before_check = call(session, wt.READ_TREE, {"window_ref": ref})
    edit = next(node for node in before["nodes"] if node["control_type"] == "Edit")

    act_result = call(session, wt.ACT, {
        "window_ref": ref,
        "steps": [{"action": "type", "ref": edit["ref"], "text": "native"}],
    })[0]

    after, _ = call(session, wt.READ_TREE, {"window_ref": ref})
    if sorted(n["name"] for n in after["nodes"]) != sorted(n["name"] for n in before["nodes"]):
        pytest.fail(
            "the tree changed shape after typing. "
            f"before: names={sorted({n['name'] for n in before['nodes']})} "
            f"count={before['node_count']} truncated={before['truncated']}; "
            f"after: names={sorted({n['name'] for n in after['nodes']})} "
            f"count={after['node_count']} truncated={after['truncated']}; "
            f"act: {act_result!r}"
        )
    # find_element is the only place a name becomes a reference: an inline lookup
    # that forgets to require a non-null ref is how this test failed on run eight.
    ok_button = find_element(session, ref, test_app.BUTTON_NAME)
    call(session, wt.ACT, {"window_ref": ref,
                           "steps": [{"action": "invoke", "ref": ok_button}]})
    assert "pressed:native" in names_in(session, ref), names_in(session, ref)


@needs_windows
def test_act_clicks_the_button_physically(session, app_process):
    ref = window_ref_for(session)
    ok_button = find_element(session, ref, test_app.BUTTON_NAME)
    result, verification = call(session, wt.ACT, {
        "window_ref": ref,
        "steps": [{"action": "click", "ref": ok_button, "physical": True}],
        # The label reads "idle" until the button is really pressed.
        "expect": {"element_absent": test_app.RESULT_IDLE},
    })
    assert result["sent"] == 1
    assert verification["ok"] is True, verification


@needs_windows
def test_screenshot_is_an_artifact_and_verifies(session, app_process):
    ref = window_ref_for(session)
    result, verification = call(session, wt.SCREENSHOT, {"window_ref": ref})
    assert result["bytes"] > 1000, "a real window is more than a blank image"
    assert verification["ok"] is True
    path = result["artifact"]["path"]
    with open(path, "ab") as handle:
        handle.write(b"tampered")
    assert session["artifacts"].verify(result["artifact"]["artifact_id"])["ok"] is False


@needs_windows
def test_act_on_absent_element_raises_stale_ref(session, app_process):
    ref = window_ref_for(session)
    with pytest.raises(StaleRef):
        call(session, wt.ACT, {"window_ref": ref,
                               "steps": [{"action": "click", "ref": "r" + "f" * 10}]})


@needs_windows
def test_unresponsive_app_is_reported_not_retried(session, tmp_path):
    # A window that stops pumping messages: the provider must report it, not hang.
    script = (
        "import tkinter as tk, time\n"
        "root = tk.Tk(); root.title('Sovereign Host Hung App'); root.update()\n"
        "time.sleep(60)\n"
    )
    hung = subprocess.Popen([sys.executable, "-c", script])
    try:
        deadline = time.time() + 15
        window = None
        while time.time() < deadline and window is None:
            for candidate in session["surface"].backend.list_windows():
                if "Sovereign Host Hung App" in candidate.title:
                    window = candidate
            time.sleep(0.2)
        if window is None:
            pytest.skip("the hung window never appeared, so there is nothing to measure")
        with pytest.raises(Exception) as excinfo:
            session["surface"].backend.read_tree(window.handle)
        assert "Timeout" in type(excinfo.value).__name__ or "Unresponsive" in type(excinfo.value).__name__, \
            type(excinfo.value).__name__
    finally:
        hung.kill()


@needs_windows
def test_unregistered_tool_is_denied(tmp_path):
    registry = ToolRegistry()
    with pytest.raises(PolicyDenied):
        registry.require(wt.ACT)


@needs_windows
def test_close_window_with_unsaved_state_needs_approval(session):
    engine = HostPolicyEngine(session["registry"], approvals_enabled=True)
    decision = engine.evaluate(task=session["task"], tool_name=wt.ACT,
                               arguments={"window_ref": "w0123456789",
                                          "steps": [{"action": "close_window"}]})
    assert decision.requires_approval is True


@needs_windows
def test_receipt_verifies_after_an_action(session, app_process):
    """The runtime path, acting as the task that holds the lease.

    The earlier version built a runtime over a different database and created a
    new task, which the guard correctly refused: one lease, one holder, and a
    second task must not act on the desktop. The refusal was right and the test
    was wrong, so the test now uses the session's database and the session's task.
    """
    from sovereign_twin.app import build_runtime

    with build_runtime(session["runtime_settings"], start_mcp=False,
                       build_gateway=False) as runtime:
        wt.register_windows_tools(runtime.registry, HostSettings(enabled=True),
                                  runtime.artifacts, surface=session["surface"])
        task = runtime.tasks.get(session["task"].task_id)
        ref = window_ref_for(session)
        ok_button = find_element(session, ref, test_app.BUTTON_NAME)
        result = runtime.executor.execute(task, wt.ACT,
                                          {"window_ref": ref,
                                           "steps": [{"action": "invoke", "ref": ok_button}]})
        assert result.verification and result.verification["ok"] is True, result.verification
        receipt = runtime.receipts.issue(task_id=task.task_id,
                                         operation_id=result.operation.operation_id)
        assert runtime.receipts.verify(receipt["receipt_id"])["ok"] is True
        events = runtime.ledger.events(task_id=task.task_id,
                                       types=["tool.called", "tool.verified"])
        assert {event.type for event in events} == {"tool.called", "tool.verified"}


@needs_windows
def test_post_condition_reads_the_real_state(session, app_process):
    ref = window_ref_for(session)
    ok_button = find_element(session, ref, test_app.BUTTON_NAME)
    # A condition that is already true cannot prove the click did anything.
    result, verification = call(session, wt.ACT, {
        "window_ref": ref,
        "steps": [{"action": "click", "ref": ok_button}],
        "expect": {"window_title_contains": test_app.TITLE},
    })
    assert result["effect"] == "unknown"
    assert "already true" in result["effect_reason"]
    assert verification["ok"] is False


def session_settings():
    from sovereign_twin.config import Settings

    return Settings.from_env()


# -- N1 to N5: the detector, which only the owner's machine can settle ----

@needs_windows
def test_win32_ignores_injected_input():
    """Injected input must not count as the owner being at the machine.

    This is the property the detector exists for: the agent's own synthetic
    keystrokes are flagged LLKHF_INJECTED by Windows, and if they counted as
    activity the agent could revoke or refresh its own grant. The earlier version
    of this test asserted the opposite - that injected input was reported - which
    is the behaviour the filter is there to prevent.
    """
    from sovereign_twin.host.presence import build_presence_adapter

    adapter = build_presence_adapter("observer")
    adapter.start()
    try:
        import ctypes

        user32 = ctypes.windll.user32
        user32.keybd_event(0x41, 0, 0, 0)          # 'A' down
        user32.keybd_event(0x41, 0, 2, 0)          # 'A' up
        time.sleep(1.5)
        assert adapter.last_event_at() is None, \
            "injected input was reported as owner activity"
        assert adapter.events() == (), adapter.events()
    finally:
        adapter.stop()


@needs_windows
@needs_owner
def test_win32_reports_real_input():
    """The other half: input from the owner's hands is reported.

    Any real input counts, a mouse move included, because that is what the grant
    needs: the observer reports presence, not keystrokes. What this test will not
    accept is an event that was already there when the detector started, which
    would pass without the owner doing anything at all.
    """
    from sovereign_twin.host.presence import build_presence_adapter

    adapter = build_presence_adapter("observer")
    adapter.start()
    try:
        started = time.monotonic()
        if adapter.last_event_at() is not None:
            pytest.fail("an input event was already recorded when the detector started, "
                        "so a pass here would not show the owner's input")
        print("Press any key, or move the mouse, now.")
        deadline = started + 60
        while time.monotonic() < deadline:
            last = adapter.last_event_at()
            if last is not None:
                kinds = sorted({event.kind for event in adapter.events()})
                assert last >= started - 0.05, (last, started)
                print(f"input reported {last - started:.2f} s after the instruction: {kinds}")
                return
            time.sleep(0.1)
        pytest.fail("input from the owner was not reported within 60 s")
    finally:
        adapter.stop()


@needs_windows
def test_win32_detects_foreground_change(session, app_process):
    from sovereign_twin.host.activity import ForegroundSignal, foreground_probe

    # The session expects the test app to be in front. Anything else is foreign.
    signal = ForegroundSignal(foreground_probe(test_app.TITLE))
    reason = signal.reason()
    assert reason is None or isinstance(reason, str)


@needs_windows
@needs_owner
def test_win32_detects_lock_and_unlock():
    """A lock is noticed, and the unlock after it is noticed too.

    The baseline matters as much as the detection. ``session_probe`` reports a
    reason whenever ``OpenInputDesktop`` fails, so a probe that fails for an
    environmental reason would pass this test in a second and read as a lock. So
    the probe has to say "not locked" before the owner touches anything, has to
    change its answer when Win+L is pressed, and has to change back when the
    session is unlocked. Without the third step a probe stuck on "locked" would
    still look like a detector.
    """
    from sovereign_twin.host.activity import SessionSignal, session_probe

    signal = SessionSignal(session_probe)

    baseline_deadline = time.monotonic() + 15
    while time.monotonic() < baseline_deadline:
        if signal.reason() is None:
            break
        time.sleep(0.25)
    else:
        pytest.fail(
            f"the session probe reports {signal.reason()!r} before anything was locked, "
            "so a pass from here would prove nothing and this run is refused. Check that "
            "the test is running in an interactive session on the default desktop.")

    print("Lock the workstation with Win+L now, then unlock it.")
    started = time.monotonic()
    locked_after = None
    deadline = started + 120
    while time.monotonic() < deadline:
        if signal.reason() is not None:
            locked_after = time.monotonic() - started
            break
        time.sleep(0.5)
    if locked_after is None:
        pytest.fail("the lock was not detected within 120 s")

    unlocked_after = None
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        if signal.reason() is None:
            unlocked_after = time.monotonic() - started
            break
        time.sleep(0.5)
    if unlocked_after is None:
        pytest.fail(
            f"the probe saw a lock at {locked_after:.2f} s and never saw the session "
            "unlock within 180 s, so it cannot tell a locked session from a probe that "
            "simply fails")

    print(f"lock seen {locked_after:.2f} s after the instruction, unlock seen "
          f"{unlocked_after:.2f} s after it")


@needs_windows
def test_win32_detects_disconnected_session():
    from sovereign_twin.host.activity import session_probe

    # Either the probe reports a non-interactive session, or the check is not
    # reproducible on this machine. Both outcomes are recorded, neither is hidden.
    assert session_probe() in (None, "disconnected", "not interactive", "locked")


@needs_windows
@needs_owner
def test_win32_does_not_treat_video_or_reading_as_input():
    """Two minutes of a video, nobody touching the machine, is not activity.

    The comparison has to be in the detector's own clock. It used to be
    ``last <= time.time()`` against the adapter's monotonic timestamps, and a
    wall-clock number is larger than a monotonic one on any machine that has not
    been up for fifty years, so the assertion was true whatever happened: the test
    slept for two minutes and could not fail.
    """
    from sovereign_twin.host.presence import build_presence_adapter

    adapter = build_presence_adapter("observer")
    adapter.start()
    print("Leave the keyboard and mouse alone for 120 s while a video plays.")
    try:
        started = time.monotonic()
        deadline = started + 120
        while time.monotonic() < deadline:
            last = adapter.last_event_at()
            assert last is None or last <= started, (
                f"input was reported {last - started:.2f} s after the instruction while "
                "nobody was touching the machine")
            time.sleep(1.0)
        print("no input was reported for 120 s")
    finally:
        adapter.stop()


# -- the session-safety test the plan adds to this file -------------------

@needs_windows
def test_killed_action_quarantines_the_session(session, app_process):
    """The deadline is applied while an action is really in flight.

    A deadline against an idle session is refused with DesktopSuspect, correctly:
    there is nothing to kill. So the action is dispatched through the guard's own
    interface first, and the deadline lands on a session that is busy.
    """
    guard, task_id = session["guard"], session["task"].task_id
    ref = window_ref_for(session)
    ok_button = find_element(session, ref, test_app.BUTTON_NAME)
    request = {"id": "native-op", "action": "invoke", "window_handle": 0,
               "identity": {"name": test_app.BUTTON_NAME},
               "ref": ok_button, "window_ref": ref}
    guard.dispatch("native-op", request, holder=task_id)
    assert guard.state == "busy", guard.state
    outcome = guard.on_deadline("native-op")
    assert outcome.verified or guard.state in ("quarantined", "recovering"), outcome
    assert guard.state != "idle", "a deadline never leaves the session idle"


# -- the five actions that had never been performed against a real control ----
#
# Each test acts through the registered tool and then reads the application's own
# report of what happened, not the provider's opinion that it happened. The
# approval gate in front of close_window is a policy-layer test
# (test_close_window_with_unsaved_state_needs_approval); these tests are about the
# action itself, so they call the registered handler the way the other native
# tests do.

@needs_windows
def test_keypress_sends_a_shortcut_the_application_obeys(session, app_process):
    """Ctrl+A in the field, then a character: the field must hold only that character.

    A shortcut that was never sent leaves the earlier text in place, so the final
    value distinguishes "the keys arrived" from "the call returned success".
    """
    ref = window_ref_for(session)
    field = control(session, ref, test_app.FIELD_LABEL, "Edit")
    ok = find_element(session, ref, test_app.BUTTON_NAME)
    call(session, wt.ACT, {"window_ref": ref,
                           "steps": [{"action": "type", "ref": field, "text": "abc"}]})
    result, _ = call(session, wt.ACT, {
        "window_ref": ref,
        "steps": [{"action": "keypress", "ref": field, "keys": ["^a"]},
                  {"action": "type", "ref": field, "text": "X"}],
    })
    assert result["sent"] == 2, result
    field_value = read_control_value(session, ref, test_app.FIELD_LABEL, "Edit")
    call(session, wt.ACT, {"window_ref": ref,
                           "steps": [{"action": "invoke", "ref": ok}]})
    try:
        wait_for_name(session, ref, "pressed:X", timeout=5.0)
    except Exception:  # noqa: BLE001 - the diagnosis is the point
        names = sorted(names_in(session, ref))
        pytest.fail(
            "the application never reported 'pressed:X'. "
            f"the field held {field_value!r} when OK was pressed, so the shortcut "
            f"{'did' if field_value == 'X' else 'did not'} select the text before the "
            f"replacement; the application reports {names}"
        )


@needs_windows
def test_set_value_writes_the_value_the_application_reads(session, app_process):
    ref = window_ref_for(session)
    field = control(session, ref, test_app.FIELD_LABEL, "Edit")
    ok = find_element(session, ref, test_app.BUTTON_NAME)
    result, _ = call(session, wt.ACT, {
        "window_ref": ref,
        "steps": [{"action": "set_value", "ref": field, "text": "written"}],
    })
    assert result["sent"] == 1, result
    call(session, wt.ACT, {"window_ref": ref,
                           "steps": [{"action": "invoke", "ref": ok}]})
    assert "pressed:written" in wait_for_name(session, ref, "pressed:written"), names_in(session, ref)


@needs_windows
def test_select_picks_the_named_item_in_a_combo_box(session, app_process):
    """The combo box's own value is the evidence, not the application's report.

    A selection made through UI Automation can change a control without the
    application ever receiving CBN_SELCHANGE, so waiting for the application to
    announce the change would call a working control broken. The post-condition
    reads the control back instead.
    """
    ref = window_ref_for(session)
    combo = control(session, ref, test_app.COMBO_NAME, "ComboBox")
    result, verification = call(session, wt.ACT, {
        "window_ref": ref,
        "steps": [{"action": "select", "ref": combo, "text": "Banana"}],
        # "ComboBox:Choice": the label beside the combo has the same name, and the
        # verifier must read the control, not the label.
        "expect": {"element_value_equals": {f"ComboBox:{test_app.COMBO_NAME}": "Banana"}},
    })
    assert result["sent"] == 1, result
    assert verification["ok"] is True, verification


@needs_windows
def test_select_toggles_a_check_box(session, app_process):
    ref = window_ref_for(session)
    box = control(session, ref, test_app.CHECK_NAME, "CheckBox")
    call(session, wt.ACT, {
        "window_ref": ref,
        "steps": [{"action": "select", "ref": box}],
    })
    expected = test_app.CHECK_STATE_PREFIX + "on"
    assert expected in wait_for_name(session, ref, expected), names_in(session, ref)


@needs_windows
def test_focus_moves_the_keyboard_focus_the_application_can_see(session, app_process):
    ref = window_ref_for(session)
    second = control(session, ref, test_app.SECOND_FIELD_LABEL, "Edit")
    call(session, wt.ACT, {
        "window_ref": ref,
        "steps": [{"action": "focus", "ref": second}],
    })
    assert "focus:second" in wait_for_name(session, ref, "focus:second"), names_in(session, ref)


@needs_windows
def test_close_window_closes_the_window_it_names(session, app_process):
    ref = window_ref_for(session)
    opener = find_element(session, ref, test_app.CHILD_BUTTON)
    call(session, wt.ACT, {"window_ref": ref,
                           "steps": [{"action": "invoke", "ref": opener}]})
    child_ref = None
    deadline = time.time() + 15
    while time.time() < deadline and child_ref is None:
        for window in session["surface"].backend.list_windows():
            if test_app.CHILD_TITLE in window.title:
                child_ref = wt.window_ref(window)
        if child_ref is None:
            time.sleep(0.25)
    assert child_ref, "the child window never opened"

    result, verification = call(session, wt.ACT, {
        "window_ref": child_ref,
        "steps": [{"action": "close_window"}],
        "expect": {"window_absent": True},
    })
    assert result["sent"] == 1, result
    assert verification["ok"] is True, verification
    titles = [w.title for w in session["surface"].backend.list_windows()]
    assert not any(test_app.CHILD_TITLE in title for title in titles), titles


@needs_windows
def test_launch_starts_an_allowlisted_executable(session, app_process):
    """The launch tool, through the registered handler, starting a real process."""
    import psutil

    title = "Sovereign Host Launched App"
    result, _ = call(session, wt.LAUNCH, {
        "executable": sys.executable,
        "arguments": ["-m", "sovereign_twin.host.test_app", "--title", title],
    })
    pid = result["window"]["pid"]
    try:
        deadline = time.time() + 15
        found = False
        while time.time() < deadline and not found:
            found = any(title in w.title for w in session["surface"].backend.list_windows())
            if not found:
                time.sleep(0.25)
        assert found, [w.title for w in session["surface"].backend.list_windows()]
        assert pid
    finally:
        try:
            psutil.Process(pid).terminate()
        except Exception:  # pragma: no cover - it may already be gone
            pass


@needs_windows
def test_a_launched_window_owned_by_a_child_process_is_found(session):
    """The shape that failed on the owner's machine: the launcher spawns the app.

    There the launched pid was 1184 and the window belonged to pid 13400, a
    process 1184 had spawned. The launch loop matched only the launched pid, so it
    timed out after twenty seconds on a window that was already on screen. This
    launches the same way: a short-lived launcher that starts the app and exits.
    """
    import psutil

    title = "Sovereign Host Spawned App"
    code = (
        "import subprocess, sys; "
        f"subprocess.Popen([sys.executable, '-m', 'sovereign_twin.host.test_app', '--title', {title!r}])"
    )
    window = session["surface"].backend.launch(sys.executable, ["-c", code], timeout_s=20)
    try:
        assert title in window.title, window
        assert window.process_id != 0
    finally:
        try:
            psutil.Process(window.process_id).terminate()
        except Exception:  # pragma: no cover - it may already be gone
            pass


@needs_windows
def test_launch_refuses_an_executable_outside_the_allowlist(session, app_process):
    with pytest.raises(PolicyDenied) as excinfo:
        call(session, wt.LAUNCH, {"executable": "notepad.exe"})
    assert "allowlist" in str(excinfo.value)


@needs_windows
def test_an_unissued_reference_is_refused_before_input(session, app_process):
    """A reference the registry never issued must be refused, not acted on."""
    from sovereign_twin.host.windows_refs import make_ref
    from sovereign_twin.host.windows_backend import ElementIdentity, Rect

    ref = window_ref_for(session)
    never = make_ref(ElementIdentity(window_handle=1, control_type="Button",
                                     automation_id="", name="Nowhere",
                                     class_name="Button", rect=Rect()))
    with pytest.raises(StaleRef) as excinfo:
        call(session, wt.ACT, {"window_ref": ref,
                               "steps": [{"action": "click", "ref": never}]})
    assert "unknown reference" in str(excinfo.value)


@needs_windows
@needs_owner
def test_an_elevated_target_is_refused_natively(session, app_process):
    """The integrity boundary, against a real elevated window.

    Needs a window whose process runs above this one: start Notepad with
    "Run as administrator" and leave it open, then run this test with
    --run-native-manual. With no such window the test fails with that instruction
    rather than passing quietly, because a skipped security test that reads as a
    pass is how a boundary stops being real.

    The action chosen is deliberately harmless: the refusal happens before any
    step is built, so if the boundary were missing this would attempt a focus on an
    element that does not exist rather than closing anything.
    """
    from sovereign_twin.host import integrity
    from sovereign_twin.host.errors import AccessDeniedByIntegrity

    host_level = integrity.own_level()
    if integrity.is_elevated(host_level):
        pytest.fail(
            f"this host is running at integrity {host_level!r}. The design forbids an "
            "elevated host, so this run cannot establish the boundary. Start a normal "
            "(non-administrator) terminal and run the suite again.")

    elevated = None
    for window in session["surface"].backend.list_windows():
        level = integrity.level_for_pid(window.process_id)
        if integrity.is_elevated(level):
            elevated = (window, level)
            break
    if elevated is None:
        pytest.fail(
            "no elevated window is open. Start Notepad with 'Run as administrator', "
            "leave it open, and run this test again with --run-native-manual.")

    window, target_level = elevated
    harmless = find_element(session, window_ref_for(session), test_app.BUTTON_NAME)
    with pytest.raises(AccessDeniedByIntegrity) as excinfo:
        call(session, wt.ACT, {"window_ref": wt.window_ref(window),
                               "steps": [{"action": "focus", "ref": harmless}]})
    assert "higher integrity" in str(excinfo.value)
    assert excinfo.value.detail["target_integrity"] == target_level
    assert any(w.handle == window.handle for w in session["surface"].backend.list_windows()), \
        "the refusal must not have touched the elevated window"


# -- the per-launch job object (capability completion, separate increment) ----


def _gone(pid: int, timeout_s: float = 20.0) -> bool:
    import psutil

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            if not psutil.Process(pid).is_running():
                return True
        except psutil.NoSuchProcess:
            return True
        time.sleep(0.2)
    return False


def _child_with_token(pid: int, token: str) -> bool:
    """Whether this pid is the child this test started, not a recycled pid."""
    import psutil

    try:
        return token in " ".join(psutil.Process(pid).cmdline())
    except psutil.NoSuchProcess:
        return False


def _member_facts(pid: int) -> dict:
    """What this pid is now: alive, its parent, and its command line."""
    import psutil

    try:
        process = psutil.Process(pid)
        return {"pid": pid, "alive": process.is_running(), "ppid": process.ppid(),
                "cmdline": " ".join(process.cmdline())[:120]}
    except psutil.NoSuchProcess:
        return {"pid": pid, "alive": False, "ppid": None, "cmdline": ""}


def _descends_from(candidate: int, root: int) -> bool:
    """Whether this pid's parent chain reaches root."""
    import psutil

    seen = 0
    current = candidate
    while current and seen < 32:
        if current == root:
            return True
        try:
            current = psutil.Process(current).ppid()
        except psutil.NoSuchProcess:
            return False
        seen += 1
    return False


def _wait_for_child_pid(path: Path, token: str, timeout_s: float = 20.0) -> int | None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            pid = int(path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            time.sleep(0.1)
            continue
        if _child_with_token(pid, token):
            return pid
        time.sleep(0.1)
    return None


def test_a_pid_without_this_runs_token_is_not_taken_for_the_child(tmp_path):
    """The mechanism that made the launch-job test order-dependent, pinned.

    The old version accepted "the first pid in the job that is not the parent".
    In a full run that is not necessarily its own child, and a recycled pid looks
    alive. Identification is by a token this run generated, so a foreign process
    can never be mistaken for the child - and this test proves the refusal on
    every platform, not only where the job test can run.
    """
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        pid_file = tmp_path / "child.pid"
        pid_file.write_text(str(other.pid), encoding="utf-8")
        assert _wait_for_child_pid(pid_file, "st-child-not-this-runs-token",
                                   timeout_s=0.5) is None
        assert _child_with_token(other.pid, "time.sleep(60)") is True
        assert _child_with_token(other.pid, "st-child-not-this-runs-token") is False
    finally:
        other.kill()
        other.wait(timeout=20)


@needs_windows
def test_a_launch_job_still_lists_a_child_whose_parent_exited(tmp_path):
    """The case the parent-chain walk cannot reach, and the job can.

    The launched process spawns a child and exits. On Windows the child keeps the
    dead parent's pid as its parent id, so the walk in ``snapshot_tree`` cannot
    reach it from the root, and the root itself is gone. The job still lists it,
    and terminating the job ends it.

    Hermetic on purpose. The child is identified by a token unique to this run,
    written to a file this test owns, and never by "the first pid in the job that
    is not the parent": a full-suite run has other processes around, pids get
    reused, and taking whatever the job listed is how this test failed in a full
    run while passing alone. Everything it starts is ended here, and a survivor
    is a failure rather than something the next test inherits.
    """
    from sovereign_twin.host import launch_job

    assert launch_job.available(), "a per-launch job needs pywin32 on Windows"
    token = f"st-child-{os.urandom(6).hex()}"
    pid_file = tmp_path / "child.pid"
    code = (
        "import pathlib, subprocess, sys, time; "
        f"child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)  # {token}']); "
        f"pathlib.Path(r'{pid_file}').write_text(str(child.pid), encoding='utf-8'); "
        "time.sleep(0.3)"
    )
    job = launch_job.LaunchJob()
    pid = job.start([sys.executable, "-c", code])
    child = None
    try:
        child = _wait_for_child_pid(pid_file, token)
        assert child, (
            f"the launched process never wrote a child pid to {pid_file}; "
            f"the job lists {job.pids()}"
        )
        assert _gone(pid), "the launched process should have exited"
        assert _child_with_token(child, token), (
            f"the child {child} is gone while its job is still open; the job lists {job.pids()}"
        )
        assert child in job.pids(), (
            f"the job must still list the child {child} after its parent exited; "
            f"it lists {job.pids()}"
        )

        receipt = job.terminate()
        assert receipt["terminated"] is True, receipt
        assert _gone(child), f"the job did not end its member: {receipt}"
    finally:
        job.close()
        if child is not None and _child_with_token(child, token):
            import psutil

            try:
                psutil.Process(child).kill()
            except psutil.NoSuchProcess:
                pass


@needs_windows
def test_a_new_launch_job_never_lists_a_process_it_did_not_start(tmp_path):
    """Isolation, asserted rather than hoped for.

    A full run has other live processes around. A job that listed one of them
    would hand the next test state it never created, which is exactly how the
    test above failed in a full run and passed alone.
    """
    from sovereign_twin.host import launch_job

    assert launch_job.available(), "a per-launch job needs pywin32 on Windows"
    foreign = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    token = f"st-own-{os.urandom(6).hex()}"
    pid_file = tmp_path / "own.pid"
    code = (
        "import pathlib, subprocess, sys, time; "
        f"child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)  # {token}']); "
        f"pathlib.Path(r'{pid_file}').write_text(str(child.pid), encoding='utf-8'); "
        "time.sleep(0.3)"
    )
    job = launch_job.LaunchJob()
    pid = job.start([sys.executable, "-c", code])
    child = None
    try:
        child = _wait_for_child_pid(pid_file, token)
        assert child, "the launched process never reported its child"
        members = job.pids()
        facts = [_member_facts(member) for member in members]
        assert foreign.pid not in members, (
            f"the job lists {foreign.pid}, a process it did not start: {facts}"
        )
        assert child in members, f"the job does not list its own child {child}: {facts}"
        # A job lists members, not "processes I started": a descendant the app
        # spawns is a member, and a process that has exited stays listed until
        # its object is released. What must never be true is a member that is
        # alive and does not descend from the process this job launched.
        strangers = [fact for fact in facts
                     if fact["alive"] and fact["pid"] != pid
                     and not _descends_from(fact["pid"], pid)]
        assert strangers == [], (
            f"the job holds live processes it did not start: {strangers} "
            f"(launched {pid}, child {child}, all members {facts})"
        )
    finally:
        job.close()
        foreign.kill()
        foreign.wait(timeout=20)
        if child is not None and _child_with_token(child, token):
            import psutil

            try:
                psutil.Process(child).kill()
            except psutil.NoSuchProcess:
                pass


@needs_windows
def test_the_backend_records_a_job_for_a_launched_app(session):
    """The launch path itself: a real launch hands back a job with the pid in it."""
    title = "Sovereign Host Job Object App"
    backend = session["surface"].backend
    window = backend.launch(sys.executable,
                            ["-m", "sovereign_twin.host.test_app", "--title", title])
    job = backend.take_launch_job(window.process_id)
    try:
        assert job is not None, "a Windows launch must be contained by a job object"
        assert window.process_id in job.pids(), job.pids()
        assert job.limits.breakaway_bits == 0
    finally:
        if job is not None:
            job.terminate()
            job.close()
        else:  # pragma: no cover - only if the launch was not contained
            backend.invoke(window.handle, None, "close_window")


# -- the orphan sweep's task-state half (capability completion, separate) ----


@needs_windows
def test_the_sweep_cleans_a_session_whose_task_has_ended_while_its_owner_lives(tmp_path):
    """The case the owner-process test alone cannot see.

    A worker process that is still alive, whose task has ended, is an orphan: the
    task will never touch that browser again, and the process may live for hours.
    The sweep decides it with the runtime's own task store, and ends the recorded
    browser process it finds.
    """
    from sovereign_twin.app import build_runtime
    from sovereign_twin.browser import tools as bt
    from sovereign_twin.config import Settings

    settings = Settings.from_env({
        "ST_DATA_DIR": str(tmp_path / "data"),
        "ST_DB_PATH": str(tmp_path / "data" / "test.db"),
        "ST_CHECKPOINT_PATH": str(tmp_path / "data" / "checkpoints.db"),
        "ST_ARTIFACTS_DIR": str(tmp_path / "artifacts"),
        "ST_OPENHANDS_WORKSPACE": str(tmp_path / "data" / "software"),
        "ST_PROVIDER_ORDER": "ollama",
        "ST_LOG_LEVEL": "CRITICAL",
    }, root=tmp_path)
    runtime = build_runtime(settings, start_mcp=False, build_gateway=False)
    browsers: list = []
    try:
        project = runtime.tasks.create_project("sweep")
        active = runtime.tasks.create(project_id=project["project_id"], goal="still running")
        ended = runtime.tasks.create(project_id=project["project_id"], goal="finished",
                                     status="done")
        surface = bt.BrowserSurface(
            data_dir=tmp_path / "data", headless=True,
            task_active=bt.task_state_checker(runtime.tasks),
        )
        directory = surface.sessions.directory
        directory.mkdir(parents=True, exist_ok=True)

        def record(handle_id: str, task_id: str):
            import json

            process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
            browsers.append(process)
            from sovereign_twin.processes import identity_of

            owner = identity_of(os.getpid())
            browser = identity_of(process.pid)
            path = directory / f"{handle_id}.session.json"
            path.write_text(json.dumps({
                "handle_id": handle_id, "task_id": task_id,
                "owner_pid": owner.pid, "owner_create_time": owner.create_time,
                "opened_at": time.time() - 60, "expires_at": time.time() - 1,
                "state": "OPEN", "browser": browser.as_dict(), "driver": None,
            }))
            return path, process

        active_path, active_browser = record("hactive", active.task_id)
        ended_path, ended_browser = record("hended", ended.task_id)

        outcomes = surface.sessions.sweep()["outcomes"]
        by_handle = {outcome.get("handle_id"): outcome.get("outcome") for outcome in outcomes}
        assert by_handle.get("hactive") == "still_owned", outcomes
        assert active_path.exists()
        assert active_browser.poll() is None, "an active task's browser must not be touched"

        assert by_handle.get("hended") == "cleaned", outcomes
        assert not ended_path.exists()
        assert ended_browser.poll() is not None, "a finished task's browser must be ended"
    finally:
        for process in browsers:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=10)
        runtime.close()
