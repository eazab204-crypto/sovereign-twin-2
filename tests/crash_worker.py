"""A child process that dies between the side effect and the record.

Invoked as ``python -m tests.crash_worker <db> <marker> <task_id> <tool> <mode>``.
The process writes its side effect, then calls ``os._exit`` so the kernel never
records the result. That is the exact window the recovery logic exists for.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from st.contracts.enums import Permission, PermissionMode, RiskClass, SideEffectClass
from st.runtime.executor import RegisteredTool
from st.runtime.kernel import Kernel
from st.security.registry import ToolSpec

TRANSFER_SCHEMA = {
    "type": "object",
    "properties": {"amount": {"type": "integer", "minimum": 1}},
    "required": ["amount"],
    "additionalProperties": False,
}


def _verifier(marker: Path, verdict: str):
    def verify(arguments: dict) -> bool | None:
        executed = marker.exists() and marker.read_text(encoding="utf-8").strip() != ""
        if verdict == "true":
            return executed
        if verdict == "false":
            return False
        return None

    return verify


def build(mode: str, marker: Path, *, crashing: bool = True) -> tuple[str, RegisteredTool]:
    def handler(arguments: dict) -> dict:
        with marker.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(arguments, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        if crashing:
            os._exit(9)  # the side effect landed, the record did not
        return {"transferred": arguments.get("amount", 0)}

    if mode == "idempotent":
        spec = ToolSpec(
            name="demo.transfer",
            description="simulated idempotent transfer",
            input_schema=TRANSFER_SCHEMA,
            risk=RiskClass.HIGH,
            side_effect=SideEffectClass.IDEMPOTENT,
            permissions=frozenset({Permission.SPEND}),
        )
        return "demo.transfer", RegisteredTool(spec=spec, handler=handler)

    if mode.startswith("verified"):
        spec = ToolSpec(
            name="demo.transfer",
            description="simulated transfer with external verification",
            input_schema=TRANSFER_SCHEMA,
            risk=RiskClass.HIGH,
            side_effect=SideEffectClass.IRREVERSIBLE,
            permissions=frozenset({Permission.SPEND}),
            supports_side_effect_verification=True,
        )
        verdict = mode.split("_", 1)[1] if "_" in mode else "true"
        return "demo.transfer", RegisteredTool(
            spec=spec, handler=handler, verifier=_verifier(marker, verdict)
        )

    spec = ToolSpec(
        name="demo.transfer",
        description="simulated irreversible transfer",
        input_schema=TRANSFER_SCHEMA,
        risk=RiskClass.HIGH,
        side_effect=SideEffectClass.IRREVERSIBLE,
        permissions=frozenset({Permission.SPEND}),
    )
    return "demo.transfer", RegisteredTool(spec=spec, handler=handler)


def main(argv: list[str]) -> int:
    if len(argv) < 5:
        print("usage: crash_worker <db> <marker> <task_id> <mode>", file=sys.stderr)
        return 2
    db_path, marker_path, task_id, mode = argv[1], argv[2], argv[3], argv[4]
    marker = Path(marker_path)
    kernel = Kernel.open(db_path, local_tz="Africa/Cairo", mode=PermissionMode.FULL)
    tool_name, tool = build(mode, marker)
    kernel.register_tool(tool)
    kernel.execute(task_id, tool_name, {"amount": 25})
    print("worker did not crash", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
