"""The browser tools, end to end, against a real Chromium.

These are the tool handlers the kernel registers, driven through the same
ExecutionContext a workflow would use. The site is the controlled loopback server,
so nothing here depends on the network.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from sovereign_twin.acceptance.form_site import FormSite
from sovereign_twin.browser import tools as bt
from sovereign_twin.context import ExecutionContext


class StubTask:
    def __init__(self, task_id: str = "task-1") -> None:
        self.task_id = task_id
        self.tainted = False


class Artifacts:
    def __init__(self) -> None:
        self.written: list[dict] = []

    def write(self, *, name, data, task_id=None, media_type="application/octet-stream", **kwargs):
        self.written.append({"name": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        artifact_id = f"art-{len(self.written)}"

        class Artifact:
            def to_dict(self):
                return {"artifact_id": artifact_id, "name": name,
                        "sha256": hashlib.sha256(data).hexdigest(), "byte_size": len(data),
                        "media_type": media_type}

        return Artifact()


def context() -> ExecutionContext:
    return ExecutionContext(task=StubTask(), artifact_store=Artifacts())


@pytest.fixture(scope="module")
def site():
    with FormSite() as running:
        yield running


@pytest.fixture
def surface(tmp_path):
    browser_surface = bt.BrowserSurface(data_dir=tmp_path, headless=True, timeout_ms=15000)
    yield browser_surface
    browser_surface.sessions.close_all_best_effort()


@pytest.mark.integration
def test_a_session_opens_lists_and_closes(surface):
    opened = bt._handler_session(surface, context(), {"action": "open", "max_actions": 3})
    session = opened["session"]
    assert session["state"] == "OPEN"
    assert opened["bounds"]["actions"] == 3
    listed = bt._handler_session(surface, context(), {"action": "list"})
    assert [item["handle_id"] for item in listed["sessions"]] == [session["handle_id"]]
    closed = bt._handler_session(surface, context(),
                                 {"action": "close", "session_id": session["handle_id"]})
    assert closed["session"]["state"] == "CLOSED"
    assert closed["session"]["close_failures"] == []


@pytest.mark.integration
def test_one_shot_act_fills_a_field_and_reads_it_back(surface, site):
    result = bt._handler_act(surface, context(), {
        "action": "fill", "selector": "#field", "value": "written by the test",
        "url": site.url("/form?result=ok"),
    })
    assert result["after"]["value"] == "written by the test"
    assert result["changed"]["value"] is True


@pytest.mark.integration
def test_act_through_a_session_consumes_its_budget(surface, site):
    opened = bt._handler_session(surface, context(), {"action": "open", "max_actions": 2})
    session_id = opened["session"]["handle_id"]
    for _ in range(2):
        bt._handler_act(surface, context(), {"action": "fill", "selector": "#field",
                                             "value": "x", "session_id": session_id,
                                             "url": site.url("/form?result=ok")})
    from sovereign_twin.browser.sessions import SessionExpired
    with pytest.raises(SessionExpired):
        bt._handler_act(surface, context(), {"action": "fill", "selector": "#field",
                                             "value": "y", "session_id": session_id})


@pytest.mark.integration
def test_tabs_open_list_switch_and_close(surface, site):
    opened = bt._handler_session(surface, context(), {"action": "open"})
    session_id = opened["session"]["handle_id"]
    first = bt._handler_tabs(surface, context(), {"action": "list", "session_id": session_id})
    assert first["count"] == 1
    second = bt._handler_tabs(surface, context(), {"action": "open", "session_id": session_id,
                                                   "url": site.url("/download")})
    assert second["count"] == 2
    switched = bt._handler_tabs(surface, context(), {"action": "switch", "session_id": session_id,
                                                     "index": 0})
    assert switched["active"] == 0
    closed = bt._handler_tabs(surface, context(), {"action": "close", "session_id": session_id,
                                                   "index": 1})
    assert closed["count"] == 1


@pytest.mark.integration
def test_a_download_is_verified_and_written_as_an_artifact(surface, site):
    result = bt._handler_download(surface, context(), {
        "url": site.url("/download"), "selector": "#get",
    })
    assert result["stored_name"] == "report.txt"
    assert result["bytes"] == len(b"sovereign twin download fixture\n")
    assert result["sha256"] == hashlib.sha256(b"sovereign twin download fixture\n").hexdigest()
    assert Path(result["path"]).exists()
    assert result["artifact"]["sha256"] == result["sha256"]


@pytest.mark.integration
def test_a_forms_submit_through_the_tool_returns_the_correlation_receipt(surface, site):
    result = bt._handler_forms(surface, context(), {
        "url": site.url("/form?result=ok"),
        "form_selector": "#f", "success_selector": "#done", "submit_selector": "#go",
    })
    assert result["submitted"] is True
    assert result["evidence"] == "navigation_url_changed"
    assert result["nonce"]
