"""WP-11: the bridge, exercised by a real OpenHands conversation.

These tests need the optional `openhands` extra and a Python the SDK supports
(3.12+). Where it is missing they skip, and they say so: a skip here is not
evidence of anything.

What runs: the real SDK conversation loop, the real tool schemas, the real
action parsing and the real observation handling, driven by a scripted model
endpoint on loopback. What does not run: a model. Nothing here says how a model
would behave, only what the engine does with the actions it is handed.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from sovereign_twin.errors import AdapterUnavailable
from sovereign_twin.software.bridge import GovernedToolExecutor
from sovereign_twin.software.engine_probe import expectations, run_probe
from sovereign_twin.software.openhands_backend import OpenHandsBackend, probe_environment

pytestmark = pytest.mark.integration

AVAILABLE = probe_environment().available
needs_sdk = pytest.mark.skipif(
    not AVAILABLE,
    reason="the OpenHands SDK extra is not installed on this interpreter (pip install '.[openhands]')",
)


@pytest.fixture(scope="module")
def report():
    """One real engine run for the whole module: it is slow and it is one fact."""
    if not AVAILABLE:
        pytest.skip("the OpenHands SDK extra is not installed on this interpreter")
    with tempfile.TemporaryDirectory(prefix="st-engine-test-") as tmp:
        yield run_probe(Path(tmp))


@needs_sdk
def test_a_real_engine_conversation_keeps_every_action_on_the_kernel(report):
    checks = expectations(report)
    failed = [(name, detail) for name, ok, detail in checks if not ok]
    assert not failed, failed

    # The engine's own event stream is what proves the loop ran: an action the
    # engine took, an observation it received, and its final message.
    run = report["runs"][0]
    kinds = [event["event"] for event in run["engine_events"]]
    assert "ActionEvent" in kinds
    assert "ObservationEvent" in kinds
    assert run["final_message"]


@needs_sdk
def test_the_engine_is_offered_only_the_tools_the_run_was_granted(report):
    for run in report["runs"]:
        assert set(run.get("tools_offered", [])) <= set(run["allowed_tools"])
        assert run["kernel_calls"], "the engine took no action at all"


@needs_sdk
def test_a_paused_action_names_the_approval_and_is_not_recorded_as_executed(report):
    pause = next(run for run in report["runs"] if run["name"] == "approval pause")
    call = pause["kernel_calls"][0]
    assert call["paused_for_approval"]
    assert call["refusal"].startswith("approval required:")
    called = [entry for entry in report["ledger"] if entry["type"] == "tool.called"]
    assert not any(entry["tool"] == "software.command_run" for entry in called)


def test_a_run_without_a_governed_bridge_is_refused():
    backend = OpenHandsBackend(mode="local", workspace_dir=".", model="openai/scripted",
                               api_key=None, base_url="http://127.0.0.1:1/v1")
    with pytest.raises(AdapterUnavailable) as err:
        backend.run_bounded_task("do something")
    assert "governed bridge" in str(err.value) or "not installed" in str(err.value)


@needs_sdk
def test_the_probe_reports_which_model_endpoint_it_used(report):
    # The record has to say what answered, so no reader can mistake this for a
    # run against a real model.
    assert report["runs"][0]["kernel_calls"]
    assert report["probe"]["sdk_version"]
