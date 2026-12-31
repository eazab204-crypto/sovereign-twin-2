"""A deterministic OpenAI-compatible endpoint on loopback, for engine runs.

A real OpenHands conversation needs a model endpoint. A paid provider costs
money and a free tier needs a key the owner has to hand over; neither is
required to prove that the engine's tool calls land on the kernel. This module
serves the chat-completions shape the SDK's LLM client speaks, from a fixed
script, on 127.0.0.1 only.

What it is: the engine, the SDK, its LLM client, its tool schemas, its action
parsing and its observation handling are all real. What it is not: a model. The
replies are a script, so nothing here proves how a model would behave - only
what the engine does with the actions it is handed. Every document that reports
a run against this endpoint says exactly that.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


@dataclass
class ScriptedModel:
    """A scripted endpoint, served on a loopback port until closed."""

    script: list[dict]
    requests: list[dict] = field(default_factory=list)
    _server: ThreadingHTTPServer | None = None
    _thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        if self._server is None:
            raise RuntimeError("the scripted model is not started")
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/v1"

    def start(self) -> "ScriptedModel":
        model = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # noqa: D102 - silence the request log
                pass

            def do_POST(self):  # noqa: N802 - http.server API
                length = int(self.headers.get("content-length", 0) or 0)
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    body = json.loads(raw or b"{}")
                except json.JSONDecodeError:
                    body = {}
                model.requests.append(body)
                # The script advances by the number of tool results already in
                # the conversation, so the same script works at any iteration
                # count the run is allowed.
                step = sum(1 for message in body.get("messages", []) if message.get("role") == "tool")
                reply = model.script[min(step, len(model.script) - 1)]
                payload = {
                    "id": "chatcmpl-scripted",
                    "object": "chat.completion",
                    "created": 0,
                    "model": body.get("model", "scripted"),
                    "choices": [
                        {
                            "index": 0,
                            "message": reply,
                            "finish_reason": "tool_calls" if reply.get("tool_calls") else "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }
                data = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self._server = server
        self._thread = thread
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._server = None
        self._thread = None

    def __enter__(self) -> "ScriptedModel":
        return self.start()

    def __exit__(self, *exc_info) -> None:
        self.stop()


def tool_call(call_id: str, name: str, arguments: dict[str, Any]) -> dict:
    """One assistant message that asks the engine to call a tool."""
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)},
            }
        ],
    }


def final_message(text: str) -> dict:
    """One assistant message that ends the turn."""
    return {"role": "assistant", "content": text}
