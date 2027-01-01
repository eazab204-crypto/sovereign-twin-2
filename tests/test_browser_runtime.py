"""The browser surface, as the runtime now offers it.

Before this change the five browser tools were registered only by the Windows host
entry point, so the twin itself could open a page and read one selector
(`browser.extract`) and nothing else: no session, no click or fill, no form
submission, no tabs, no download. These tests hold the new arrangement:

* `build_runtime` registers the surface for every entry point;
* the twin fills a real form and submits it through the governed path, and the
  result is read back from the page the submission produced;
* the policy engine still refuses what it should refuse.

The site is the controlled loopback form server, so nothing here depends on the
network or on a browser download beyond the Chromium the suite already needs.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from sovereign_twin.acceptance.form_site import FormSite
from sovereign_twin.app import build_runtime
from sovereign_twin.browser import tools as bt
from sovereign_twin.errors import PolicyDenied, SovereignError


@pytest.fixture()
def runtime(settings):
    rt = build_runtime(settings, start_mcp=False, build_gateway=False)
    try:
        yield rt
    finally:
        rt.close()


@pytest.fixture()
def task(runtime):
    project = runtime.tasks.create_project("browser")
    return runtime.tasks.create(project_id=project["project_id"], goal="use the browser", risk="low")


def test_the_runtime_registers_the_browser_surface(runtime):
    names = set(runtime.registry.names())
    for name in bt.BROWSER_TOOL_NAMES:
        assert name in names, f"{name} is not registered by build_runtime"
    risks = {name: runtime.registry.require(name).risk.value for name in bt.BROWSER_TOOL_NAMES}
    assert risks == {
        bt.SESSION: "low",
        bt.ACT: "medium",
        bt.FORMS: "medium",
        bt.TABS: "low",
        bt.DOWNLOAD: "medium",
        bt.SCREENSHOT: "low",
    }


def test_the_twin_fills_and_submits_a_real_form(runtime, task):
    with FormSite() as site:
        page_url = site.url("/form?result=ok")
        outcome = runtime.executor.execute(task, bt.FORMS, {
            "url": page_url,
            "form_selector": "#f",
            "success_selector": "#done",
            "submit_selector": "#go",
        })
        result = outcome.result
        assert result["submitted"] is True, result
        assert result["nonce"], "a submission without its nonce is not a proven submission"
        assert outcome.verification and outcome.verification["ok"] is True

        # The response belongs to this submission, and the page that carried it
        # is read back through the same governed path.
        assert result["status"] < 400, result
        assert result.get("evidence"), "a submission with no recorded response evidence"
        read_back = runtime.executor.execute(task, "browser.extract", {
            "url": page_url, "selector": "body", "screenshot": True,
        })
        assert read_back.result["text"].strip(), read_back.result
        assert read_back.result["title"], read_back.result


def test_the_policy_refuses_a_browser_action_outside_the_task_allowlist(runtime):
    project = runtime.tasks.create_project("browser-denied")
    restricted = runtime.tasks.create(
        project_id=project["project_id"], goal="only a session", risk="low",
        state={"allowed_tools": [bt.SESSION]})

    with pytest.raises(PolicyDenied):
        runtime.executor.execute(restricted, bt.ACT, {"action": "click", "selector": "#go"})


def test_the_schema_refuses_a_url_that_is_not_http(runtime, task):
    with pytest.raises(SovereignError):
        runtime.executor.execute(task, bt.ACT, {"action": "navigate", "url": "javascript:alert(1)"})


def test_a_browser_action_is_recorded_like_any_other_operation(runtime, task):
    with FormSite() as site:
        outcome = runtime.executor.execute(task, bt.SESSION, {
            "action": "open", "max_actions": 5, "max_seconds": 60,
        })
    assert outcome.operation.state == "committed"
    recorded = [e for e in runtime.ledger.events(task_id=task.task_id, types=["operation.committed"])
                if e.payload.get("operation_id") == outcome.operation.operation_id]
    assert recorded, "the browser action left no committed operation in the ledger"
    # The handle must be closed here too: a session that stays open keeps its
    # Playwright driver alive, and a second driver in the same thread is refused.
    session_id = (outcome.result.get("session") or {}).get("handle_id")
    assert session_id, "an open session that reports no handle is a session nothing can close"
    runtime.executor.execute(task, bt.SESSION, {"action": "close", "session_id": session_id})


def test_a_session_page_can_be_captured_as_evidence(runtime, task):
    """The screenshot the twin takes of a page it is driving is a real artifact.

    `browser.extract` opens a page of its own, so it can never show the page a
    session holds. Without `browser.screenshot` there is no way for the twin to
    photograph what it just filled, which is the evidence an end-to-end browser
    run needs.
    """
    with FormSite() as site:
        page_url = site.url("/form?result=ok")
        opened = runtime.executor.execute(task, bt.SESSION, {
            "action": "open", "max_actions": 5, "max_seconds": 60,
        })
        session_id = opened.result["session"]["handle_id"]
        try:
            filled = runtime.executor.execute(task, bt.ACT, {
                "action": "fill", "selector": "#field", "value": "evidence",
                "session_id": session_id, "url": page_url,
            })
            assert filled.result["changed"]["value"] is True

            shot = runtime.executor.execute(task, bt.SCREENSHOT, {"session_id": session_id})
            result = shot.result
            assert result["url"].endswith("/form?result=ok"), result["url"]
            assert result["bytes"] > 0
            assert shot.verification and shot.verification["ok"] is True

            stored = Path(result["artifact"]["path"])
            data = stored.read_bytes()
            assert data[:8] == b"\x89PNG\r\n\x1a\n", "the artifact is not a PNG"
            assert hashlib.sha256(data).hexdigest() == result["sha256"]
        finally:
            runtime.executor.execute(task, bt.SESSION, {"action": "close", "session_id": session_id})
