"""Redaction: secrets stay out of logs, events and receipts."""

from __future__ import annotations

import io
import json
import logging

from st.log import JsonFormatter, configure, get_logger
from st.runtime.executor import RegisteredTool
from st.security.redaction import REDACTED, find_secret_paths, redact, redact_text
from st.security.registry import ToolSpec
from st.contracts.enums import Permission, RiskClass, SideEffectClass
from tests.conftest import echo_tool

SECRET = "sk-live-abcdefghijklmnopqrstuvwx"


def test_secret_keys_are_masked() -> None:
    payload = {"api_key": SECRET, "nested": {"password": "hunter2"}, "note": "fine"}
    cleaned = redact(payload)
    assert cleaned["api_key"] == REDACTED
    assert cleaned["nested"]["password"] == REDACTED
    assert cleaned["note"] == "fine"


def test_secret_values_are_masked_whatever_the_key() -> None:
    assert redact_text(f"token is {SECRET}") == f"token is {REDACTED}"
    assert REDACTED in redact_text("Authorization: Bearer abcdefghijklmnopqrstuvwxyz")
    assert REDACTED in redact_text("ghp_" + "a" * 30)


def test_find_secret_paths_reports_nested_locations() -> None:
    paths = find_secret_paths({"outer": {"api_key": "x"}, "list": [{"password": "y"}]})
    assert "outer.api_key" in paths
    assert "list[0].password" in paths


def test_log_lines_are_redacted() -> None:
    stream = io.StringIO()
    configure(level="INFO", stream=stream)
    logger = get_logger("tests")
    logger.info("calling provider", extra={"api_key": SECRET, "model": "gemini"})
    for handler in logging.getLogger("st").handlers:
        handler.flush()
    output = stream.getvalue()
    assert SECRET not in output
    assert REDACTED in output
    record = json.loads(output.strip().splitlines()[-1])
    assert record["message"] == "calling provider"
    assert record["model"] == "gemini"


def test_receipt_output_is_redacted_but_the_caller_still_gets_it(kernel, task) -> None:
    def handler(arguments: dict) -> dict:
        return {"token": SECRET, "value": 7}

    spec = ToolSpec(
        name="demo.credential",
        description="returns a credential",
        input_schema={"type": "object", "properties": {"text": {"type": "string"}}},
        risk=RiskClass.LOW,
        side_effect=SideEffectClass.NONE,
        permissions=frozenset({Permission.FS_READ}),
    )
    kernel.register_tool(RegisteredTool(spec=spec, handler=handler))
    outcome = kernel.execute(task.task_id, "demo.credential", {"text": "get"})

    assert outcome.result["token"] == SECRET, "the caller gets the live value"
    assert outcome.receipt.output["token"] == REDACTED, "the audit record does not"

    stored = kernel.receipts.get(outcome.receipt.receipt_id)
    assert stored.output["token"] == REDACTED


def test_the_ledger_never_holds_a_tool_output_body(kernel, task) -> None:
    def handler(arguments: dict) -> dict:
        return {"token": SECRET}

    spec = ToolSpec(
        name="demo.credential",
        description="returns a credential",
        input_schema={"type": "object", "properties": {"text": {"type": "string"}}},
        risk=RiskClass.LOW,
        side_effect=SideEffectClass.NONE,
        permissions=frozenset({Permission.FS_READ}),
    )
    kernel.register_tool(RegisteredTool(spec=spec, handler=handler))
    kernel.execute(task.task_id, "demo.credential", {"text": "get"})

    for event in kernel.ledger.iter_events():
        assert SECRET not in json.dumps(event.payload)
    assert kernel.ledger.verify_chain().ok
