#!/usr/bin/env python3
"""One real browser run, through the runtime, against a public page.

What it proves: the twin can open a public page, fill a real HTML form, submit it
so that the response is provably the response to its own request, read the result
back, and take a screenshot of it - all through the governed path
(build_runtime -> PolicyEngine -> ToolExecutor -> browser tool), with an operation
record, ledger events and an artifact behind every step.

The page is httpbin.org/forms/post: a public, free, no-login form that echoes what
it received, so the proof is in the response and nothing of the owner's is sent.

    python tools/browser_e2e_probe.py --out /tmp/browser-e2e

Writes evidence.json and the screenshot into --out, and prints the summary.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sovereign_twin.app import build_runtime  # noqa: E402
from sovereign_twin.config import Settings  # noqa: E402

PAGE = "https://httpbin.org/forms/post"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--data-dir", default=None)
    args = parser.parse_args()

    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    data = Path(args.data_dir).resolve() if args.data_dir else out / "data"
    env = {
        "ST_DATA_DIR": str(data),
        "ST_DB_PATH": str(data / "e2e.db"),
        "ST_CHECKPOINT_PATH": str(data / "checkpoints.db"),
        "ST_ARTIFACTS_DIR": str(out / "artifacts"),
        "ST_PROVIDER_ORDER": "ollama",
        "ST_LOG_LEVEL": "CRITICAL",
    }
    runtime = build_runtime(Settings.from_env(env), start_mcp=False, build_gateway=False)
    evidence: dict = {"page": PAGE, "steps": []}
    try:
        project = runtime.tasks.create_project("browser-e2e")
        task = runtime.tasks.create(project_id=project["project_id"],
                                    goal="fill and submit the public form", risk="low")

        def run(tool: str, arguments: dict) -> dict:
            result = runtime.executor.execute(task, tool, arguments)
            evidence["steps"].append({
                "tool": tool,
                "operation_id": result.operation.operation_id,
                "state": result.operation.state,
                "verification": result.verification,
                "result": {k: v for k, v in result.result.items()
                           if k not in {"screenshot_bytes"}},
            })
            return result.result

        # 1. Open one bounded session, so the page the twin fills is the page it
        #    submits and the page it photographs.
        opened = run("browser.session", {"action": "open", "max_actions": 10, "max_seconds": 120})
        session_id = (opened.get("session") or {}).get("handle_id")
        evidence["session_id"] = session_id

        # 2. Fill two fields on the page through the governed action tool. The page
        #    is loaded by the first call only; a second navigation would discard the
        #    field already filled.
        steps = [('input[name="custname"]', "Sovereign Twin", PAGE),
                 ('input[name="custemail"]', "twin@example.invalid", None)]
        for selector, value, url in steps:
            arguments = {"action": "fill", "selector": selector, "value": value,
                         "session_id": session_id}
            if url:
                arguments["url"] = url
            run("browser.act", arguments)

        # 3. Photograph the filled form from the session's own page.
        form_shot = run("browser.screenshot", {"session_id": session_id, "full_page": True})
        evidence["form_screenshot"] = form_shot.get("artifact")

        # 4. Submit the form; the response must belong to this submission.
        submitted = run("browser.forms_submit", {
            "session_id": session_id, "form_selector": "form",
            "submit_selector": "form button",
        })
        evidence["submitted"] = submitted.get("submitted")
        evidence["nonce_present"] = bool(submitted.get("nonce"))
        evidence["response_status"] = submitted.get("status")
        evidence["response_url"] = submitted.get("page_url")
        evidence["response_path"] = submitted.get("path")

        # 5. Photograph the page the submission produced, from the same page object.
        #    A viewport capture rather than a full-page one: two calls with identical
        #    arguments share one idempotency key, so the second would return the first.
        response_shot = run("browser.screenshot", {"session_id": session_id, "full_page": False})
        evidence["response_screenshot"] = response_shot.get("artifact")
        evidence["response_title"] = response_shot.get("title")

        if session_id:
            run("browser.session", {"action": "close", "session_id": session_id})

        evidence["ledger"] = runtime.ledger.verify()
        receipts = [r["receipt_id"] for r in runtime.db.query(
            "SELECT receipt_id FROM receipts WHERE task_id = ?", (task.task_id,))]
        evidence["receipts"] = receipts
        evidence["operations"] = [dict(r) for r in runtime.db.query(
            "SELECT operation_id, tool_name, state FROM operations WHERE task_id = ?",
            (task.task_id,))]
    finally:
        runtime.close()

    path = out / "evidence.json"
    path.write_text(json.dumps(evidence, indent=2, sort_keys=True, default=str), encoding="utf-8")
    print(json.dumps({
        "submitted": evidence.get("submitted"),
        "nonce_present": evidence.get("nonce_present"),
        "response_status": evidence.get("response_status"),
        "response_url": evidence.get("response_url"),
        "response_title": evidence.get("response_title"),
        "form_screenshot": (evidence.get("form_screenshot") or {}).get("path"),
        "response_screenshot": (evidence.get("response_screenshot") or {}).get("path"),
        "operations": len(evidence.get("operations", [])),
        "ledger_ok": (evidence.get("ledger") or {}).get("ok"),
        "evidence": str(path),
    }, indent=2))
    return 0 if evidence.get("submitted") else 3


if __name__ == "__main__":
    raise SystemExit(main())
