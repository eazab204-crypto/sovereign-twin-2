"""T5: the worker protocol, and the authority the worker does not have.

These tests run the real `serve()` loop over pipes with a stub provider. What
they prove is the protocol: one request at a time, one answer per request, a
failure answered rather than crashed, and a worker that holds no policy.
"""

from __future__ import annotations

import inspect
import io
import json

import pytest

from sovereign_twin.host.errors import HostUnavailable, StaleRef
from sovereign_twin.host.windows_backend import ElementIdentity, Rect
from sovereign_twin.host.windows_worker import (
    WorkerRequest,
    handle,
    serve,
)


def _identity(name: str = "Save") -> ElementIdentity:
    return ElementIdentity(window_handle=7, control_type="Button", automation_id="save",
                           name=name, class_name="Button", rect=Rect(1, 2, 3, 4))


def _request(request_id: str = "r1", action: str = "click", **extra) -> str:
    payload = {"id": request_id, "action": action, "window_handle": 7,
               "identity": {"window_handle": 7, "control_type": "Button",
                            "automation_id": "save", "name": "Save",
                            "class_name": "Button",
                            "rect": {"left": 1, "top": 2, "right": 3, "bottom": 4}}}
    payload.update(extra)
    return json.dumps(payload)


class Recorder:
    def __init__(self, *, raises: Exception | None = None) -> None:
        self.calls: list[tuple[int, ElementIdentity, str, dict]] = []
        self.raises = raises

    def invoke(self, window_handle, identity, action, **kwargs):
        self.calls.append((window_handle, identity, action, kwargs))
        if self.raises:
            raise self.raises
        return {"action": action, "performed": True}


def run(lines: list[str], backend) -> list[dict]:
    out = io.StringIO()
    served = serve(io.StringIO("\n".join(lines) + "\n"), out, backend)
    responses = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
    assert len(responses) == served
    return responses


# -- the happy path -------------------------------------------------------

def test_one_request_produces_one_answer():
    backend = Recorder()
    responses = run([_request()], backend)
    assert len(responses) == 1
    assert responses[0]["id"] == "r1"
    assert responses[0]["ok"] is True
    assert responses[0]["result"]["performed"] is True
    assert len(backend.calls) == 1


def test_the_identity_crosses_the_pipe_intact():
    backend = Recorder()
    run([_request()], backend)
    handle_value, identity, action, kwargs = backend.calls[0]
    assert handle_value == 7
    assert identity == _identity()
    assert action == "click"
    assert kwargs == {}


def test_action_arguments_cross_the_pipe():
    backend = Recorder()
    run([_request(action="type_text", text="hello")], backend)
    assert backend.calls[0][3] == {"text": "hello"}


# -- failures are answers, not crashes -----------------------------------

def test_a_stale_reference_is_answered_and_the_worker_keeps_serving():
    backend = Recorder(raises=StaleRef("the element is gone"))
    responses = run([_request("r1"), _request("r2")], backend)
    assert [r["ok"] for r in responses] == [False, False]
    assert responses[0]["error"] == "StaleRef"
    assert len(backend.calls) == 2, "the worker must keep serving after a refusal"


def test_an_unclassified_failure_is_still_answered():
    backend = Recorder(raises=RuntimeError("provider exploded"))
    responses = run([_request()], backend)
    assert responses[0]["ok"] is False
    assert responses[0]["error"] == "WorkerFailure"
    assert "provider exploded" in responses[0]["message"]


def test_an_unknown_action_is_refused_before_the_provider_sees_it():
    backend = Recorder()
    responses = run([_request(action="format_disk")], backend)
    assert responses[0]["ok"] is False
    assert responses[0]["error"] == "HostUnavailable"
    assert backend.calls == []


def test_malformed_json_is_answered_and_the_worker_keeps_serving():
    backend = Recorder()
    responses = run(["{not json", _request("r2")], backend)
    assert responses[0]["error"] == "BadRequest"
    assert responses[1]["ok"] is True


def test_blank_lines_are_ignored():
    backend = Recorder()
    responses = run(["", "   ", _request()], backend)
    assert len(responses) == 1


def test_max_requests_stops_the_loop():
    backend = Recorder()
    out = io.StringIO()
    served = serve(io.StringIO((_request("r1") + "\n") * 5), out, backend, max_requests=2)
    assert served == 2
    assert len(backend.calls) == 2


# -- the worker has no authority -----------------------------------------

def test_the_worker_is_given_no_policy_to_consult():
    parameters = set(inspect.signature(serve).parameters)
    assert parameters == {"reader", "writer", "backend", "max_requests"}
    for forbidden in ("availability", "lease", "ledger", "policy", "approvals"):
        assert forbidden not in parameters


def test_handle_turns_a_provider_failure_into_an_answer():
    class Exploding:
        def invoke(self, *args, **kwargs):
            raise RuntimeError("no session")

    response = handle(WorkerRequest("r1", "click", 7, _identity(), {}), Exploding())
    assert response.ok is False
    assert response.error == "WorkerFailure"
    assert "no session" in (response.message or "")


def test_handle_lets_a_shutdown_through():
    """A worker answers failures; it does not swallow a real shutdown."""
    class ShuttingDown:
        def invoke(self, *args, **kwargs):
            raise SystemExit(3)

    with pytest.raises(SystemExit):
        handle(WorkerRequest("r1", "click", 7, _identity(), {}), ShuttingDown())


def test_an_empty_request_id_is_preserved_so_the_parent_can_match_it():
    backend = Recorder()
    responses = run([json.dumps({"action": "click", "window_handle": 7,
                                 "identity": {"window_handle": 7}}) ], backend)
    assert responses[0]["id"] == ""
    assert responses[0]["ok"] is True
