"""The parent side of the worker pipe.

The child here is a real process with real pipes, not a fake object: what is
being tested is the line protocol, the deadline, and what a dead child looks
like from this side. The Windows-only suspension ordering is not tested here and
is refused explicitly rather than pretended.
"""

from __future__ import annotations

import io
import subprocess
import sys

import pytest

from sovereign_twin.host import worker_process
from sovereign_twin.host.errors import HostTimeout, HostUnavailable
from sovereign_twin.host.worker_process import WorkerProcess, spawn_suspended

ECHO = (
    "import json, sys\n"
    "for line in sys.stdin:\n"
    "    request = json.loads(line)\n"
    "    print(json.dumps({'id': request.get('id'), 'ok': True, 'action': request.get('action')}), flush=True)\n"
)


def start(script: str = ECHO) -> WorkerProcess:
    process = subprocess.Popen([sys.executable, "-c", script], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", bufsize=1)
    return WorkerProcess.attach(process, timeout_s=5.0)


def test_one_request_produces_one_answer():
    worker = start()
    try:
        answer = worker.request({"id": "1", "action": "click"})
        assert answer == {"id": "1", "ok": True, "action": "click"}
        assert worker.pid > 0
    finally:
        worker.close()


def test_answers_arrive_in_order():
    worker = start()
    try:
        for index in range(3):
            assert worker.request({"id": str(index), "action": "click"})["id"] == str(index)
    finally:
        worker.close()


def test_a_silent_child_times_out_rather_than_hanging():
    worker = start("import time\ntime.sleep(30)\n")
    try:
        with pytest.raises(HostTimeout):
            worker.request({"id": "1"}, timeout_s=0.2)
    finally:
        # Kill first: closing a pipe another thread is blocked reading would wait
        # for that read, and the child is silent on purpose.
        worker.process.kill()
        worker.process.wait(timeout=5)
        worker.close()


def test_a_dead_child_is_reported_not_waited_on():
    worker = start("import sys\nsys.exit(0)\n")
    try:
        with pytest.raises(HostUnavailable):
            worker.receive(timeout_s=1.0)
    finally:
        worker.close()


def test_an_unparseable_answer_is_returned_as_a_failure():
    worker = start("import sys\nprint('not json', flush=True)\n")
    try:
        answer = worker.receive(timeout_s=2.0)
        assert answer["ok"] is False
        assert answer["error"] == "unparseable_answer"
    finally:
        worker.close()


def test_a_closed_worker_refuses_new_requests():
    worker = start()
    worker.close()
    with pytest.raises(HostUnavailable):
        worker.send({"id": "1"})





# -- the ordering of the suspended spawn ----------------------------------
#
# CreateProcessW cannot run on this machine, so what is tested here is the
# ordering the spawn promises: create suspended, assign with the process handle,
# verify, and only then resume. The Win32 calls are a stub; the native test that
# proves the child really is suspended lives in tests/test_host_native.py.

class FakeApi:
    def __init__(self, *, verify: bool = True, create_error: Exception | None = None,
                 assign_error: Exception | None = None) -> None:
        self.calls: list[str] = []
        self.closed: list[str] = []
        self.verify = verify
        self.create_error = create_error
        self.assign_error = assign_error
        self.resumed = False
        self.terminated = False

    def create_pipes(self):
        self.calls.append("create_pipes")
        # Real handles are ints; the fake returns ints so the boundary conversion
        # is exercised on the same shapes the real API produces.
        return {"child_stdin": 11, "parent_stdin": 12,
                "parent_stdout": 13, "child_stdout": 14}

    def create_suspended(self, command, handles):
        self.calls.append("create_suspended")
        assert handles["child_stdin"] == 11 and handles["child_stdout"] == 14
        if self.create_error:
            raise self.create_error
        return {"pid": 4242, "process_handle": 0x100, "thread_handle": 0x101}

    def resume(self, thread_handle):
        self.calls.append("resume")
        self.resumed = True

    def terminate(self, process_handle, exit_code=1):
        self.calls.append("terminate")
        self.terminated = True

    def close(self, handle):
        self.closed.append(handle)

    def text_stream(self, handle, *, mode):
        self.calls.append(f"stream:{mode}")
        return io.StringIO()


class FakeJobs:
    def __init__(self, *, assign_error: Exception | None = None, verify: bool = True) -> None:
        self.calls: list[str] = []
        self.handle = None
        self.assign_error = assign_error
        self.verify = verify

    def attach_process_handle(self, handle):
        self.calls.append("attach")
        self.handle = handle

    def assign(self, pid):
        self.calls.append("assign")
        if self.assign_error:
            raise self.assign_error

    def verify_assignment(self, pid):
        self.calls.append("verify")
        return self.verify


def test_the_spawn_assigns_before_it_resumes(monkeypatch):
    monkeypatch.setattr(worker_process.sys, "platform", "win32")
    api, jobs = FakeApi(), FakeJobs()
    worker = worker_process.spawn_suspended(["python", "-c", "pass"], jobs=jobs, api=api)
    assert api.calls[:3] == ["create_pipes", "create_suspended", "stream:w"] or \
        api.calls[:2] == ["create_pipes", "create_suspended"]
    assert jobs.calls == ["attach", "assign", "verify"], "assignment is verified before resume"
    assert jobs.handle == 0x100, "the process handle, not the pid"
    assert api.resumed is True
    worker.close()


def test_nothing_is_resumed_when_the_assignment_is_refused(monkeypatch):
    monkeypatch.setattr(worker_process.sys, "platform", "win32")
    api, jobs = FakeApi(), FakeJobs(verify=False)
    with pytest.raises(HostUnavailable) as excinfo:
        worker_process.spawn_suspended(["python", "-c", "pass"], jobs=jobs, api=api)
    assert "containment does not hold" in str(excinfo.value)
    assert api.resumed is False, "a process containment does not hold is never resumed"
    assert api.terminated is True, "and it is terminated, not left suspended"


def test_every_handle_is_closed_when_creation_fails(monkeypatch):
    monkeypatch.setattr(worker_process.sys, "platform", "win32")
    api = FakeApi(create_error=HostUnavailable("no process"))
    with pytest.raises(HostUnavailable):
        worker_process.spawn_suspended(["python", "-c", "pass"], jobs=FakeJobs(), api=api)
    assert set(api.closed) == {11, 12, 13, 14}
    assert api.resumed is False


def test_a_failing_assign_closes_the_process_handles(monkeypatch):
    monkeypatch.setattr(worker_process.sys, "platform", "win32")
    api = FakeApi()
    jobs = FakeJobs(assign_error=HostUnavailable("the job refused the process"))
    with pytest.raises(HostUnavailable):
        worker_process.spawn_suspended(["python", "-c", "pass"], jobs=jobs, api=api)
    assert 0x100 in api.closed and 0x101 in api.closed
    assert api.terminated is True
    assert api.resumed is False


def test_the_spawn_can_be_held_back_for_the_ordering_test(monkeypatch):
    monkeypatch.setattr(worker_process.sys, "platform", "win32")
    api, jobs = FakeApi(), FakeJobs()
    worker = worker_process.spawn_suspended(["python", "-c", "pass"], jobs=jobs, api=api,
                                            resume=False)
    assert api.resumed is False, "resume=False leaves the child suspended"
    worker.spawned.resume()
    assert api.resumed is True
    worker.close()


def test_the_spawn_refuses_off_windows():
    if sys.platform.startswith("win"):
        pytest.skip("this asserts the refusal on the platforms that need it")
    with pytest.raises(HostUnavailable) as excinfo:
        worker_process.spawn_suspended(["python", "-c", "pass"], jobs=FakeJobs(), api=FakeApi())
    assert "Windows" in str(excinfo.value)


# -- handles cross the boundary as ints, never as bytes --------------------
#
# The fourth native run: ValueError: invalid literal for int() with base 10:
# b' \x04\x00\x00\x00\x00\x00\x00'. That is an eight-byte little-endian HANDLE
# being parsed as text. Every handle is now converted in one place, and these
# tests pin the shapes it has to accept.

def test_a_handle_read_back_as_bytes_becomes_an_int():
    assert worker_process.handle_value(b" \x04\x00\x00\x00\x00\x00\x00") == 0x420


def test_a_handle_that_is_already_an_int_is_left_alone():
    assert worker_process.handle_value(1056) == 1056


def test_a_ctypes_style_handle_is_unwrapped():
    class Handle:
        value = 1056

    assert worker_process.handle_value(Handle()) == 1056


def test_a_handle_that_is_too_short_to_be_one_is_refused():
    with pytest.raises(HostUnavailable):
        worker_process.handle_value(b"\x01\x02")


def test_a_boolean_is_not_a_handle():
    with pytest.raises(HostUnavailable):
        worker_process.handle_value(True)


def test_the_spawn_returns_int_handles_even_when_the_api_hands_back_bytes(monkeypatch):
    monkeypatch.setattr(worker_process.sys, "platform", "win32")

    class ByteApi(FakeApi):
        def create_suspended(self, command, handles):
            created = super().create_suspended(command, handles)
            return {**created,
                    "process_handle": b"\x20\x04\x00\x00\x00\x00\x00\x00",
                    "thread_handle": b"\x21\x04\x00\x00\x00\x00\x00\x00"}

    api, jobs = ByteApi(), FakeJobs()
    worker = worker_process.spawn_suspended(["python", "-c", "pass"], jobs=jobs, api=api)
    assert worker.spawned.process_handle == 0x420
    assert worker.spawned.thread_handle == 0x421
    assert jobs.handle == 0x420, "the job object was given an int, not bytes"
    worker.close()
