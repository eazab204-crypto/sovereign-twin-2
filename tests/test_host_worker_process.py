"""The parent side of the worker pipe.

The child here is a real process with real pipes, not a fake object: what is
being tested is the line protocol, the deadline, and what a dead child looks
like from this side. The Windows-only suspension ordering is not tested here and
is refused explicitly rather than pretended.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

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
                               stdout=subprocess.PIPE, text=True, bufsize=1)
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


def test_the_suspended_spawn_is_refused_rather_than_half_implemented():
    if sys.platform == "win32":  # pragma: no cover - the refusal is platform-independent
        pass
    with pytest.raises(HostUnavailable) as excinfo:
        spawn_suspended([sys.executable, "-c", "pass"])
    assert "not implemented" in str(excinfo.value)
