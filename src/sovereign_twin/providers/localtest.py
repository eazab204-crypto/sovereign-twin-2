"""A controlled provider that speaks the real protocol over real HTTP.

This is not a fake provider and not a mock: it is a local HTTP server that
implements the OpenAI-compatible endpoints, and the gateway talks to it through
the same `OpenAICompatibleProvider` code path used for a real vendor. That means
provider selection, request serialisation, response normalisation, streaming,
timeouts, 429 handling and fallback are all exercised for real, with no
credential and no network.

It exists because a Windows runner has no cloud credential and no local model, so
without it the acceptance run cannot exercise the model gateway at all - which is
what produced the failure this provider replaces. It never stands in for a real
cloud provider in evidence: a run that used it reports `localtest`, and a cloud
provider stays a separate, optional capability that needs a credential.

Modes let one server exercise the failure paths deterministically:

    normal   answer normally, including SSE streaming
    quota    answer every request with 429, to prove fallback and quota handling
    slow     sleep past the client timeout, to prove timeout handling
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .openai_compat import OpenAICompatibleProvider

NORMAL = "normal"
QUOTA = "quota"
SLOW = "slow"
MODES = (NORMAL, QUOTA, SLOW)

MODEL_ID = "localtest-1"


def _response_body(model: str, text: str) -> dict:
    return {
        "id": "chatcmpl-localtest",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


class _Handler(BaseHTTPRequestHandler):
    server_version = "SovereignTwinLocalTest/1.0"

    def log_message(self, *_args):  # keep CI output readable
        return

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 - http.server API
        if self.path.rstrip("/") in ("/models", "/v1/models"):
            self._json(200, {"object": "list", "data": [{"id": MODEL_ID, "object": "model"}]})
            return
        self._json(404, {"error": {"message": "not found"}})

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            request = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            self._json(400, {"error": {"message": "invalid JSON"}})
            return
        mode = getattr(self.server, "mode", NORMAL)
        if mode == QUOTA:
            self._json(429, {"error": {"message": "quota exhausted (localtest mode=quota)"}})
            return
        if mode == SLOW:
            time.sleep(getattr(self.server, "slow_seconds", 30))
        model = request.get("model", MODEL_ID)
        messages = request.get("messages") or []
        last_user = ""
        for message in messages:
            if message.get("role") == "user":
                last_user = str(message.get("content", ""))
        text = f"localtest answer to: {last_user[:120]}" if last_user else "localtest answer"
        if request.get("stream"):
            self._stream(model, text)
            return
        self._json(200, _response_body(model, text))

    def _stream(self, model: str, text: str) -> None:
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("cache-control", "no-cache")
        self.end_headers()
        words = text.split(" ")
        for index, word in enumerate(words):
            chunk = {
                "id": "chatcmpl-localtest",
                "object": "chat.completion.chunk",
                "model": model,
                "choices": [{"index": 0, "delta": {"content": word + (" " if index < len(words) - 1 else "")}}],
            }
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode("utf-8"))
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


class LocalTestServer:
    """Start a real HTTP server on the loopback interface for one block."""

    def __init__(self, mode: str = NORMAL, *, slow_seconds: float = 30.0):
        if mode not in MODES:
            raise ValueError(f"unknown localtest mode: {mode}")
        self.mode = mode
        self.slow_seconds = slow_seconds
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._server.mode = mode
        self._server.slow_seconds = slow_seconds
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self.port = self._server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/v1"

    def __enter__(self) -> "LocalTestServer":
        self._thread.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self.stop()

    def stop(self) -> None:
        try:
            self._server.shutdown()
            self._server.server_close()
        finally:
            self._thread.join(timeout=5)


class LocalTestProvider(OpenAICompatibleProvider):
    """The real OpenAI-compatible adapter, pointed at a controlled local server.

    With `url` omitted the provider starts its own server, so a CI job needs only
    `ST_PROVIDER_ORDER=localtest` to exercise the whole gateway path.
    """

    name = "localtest"
    kind = "local-http"

    def __init__(self, *, model: str = MODEL_ID, url: str | None = None,
                 mode: str = NORMAL, timeout_s: float = 20.0):
        self._server: LocalTestServer | None = None
        if url is None:
            self._server = LocalTestServer(mode).__enter__()
            url = self._server.url
        super().__init__(api_key="localtest-no-credential", model=model, base_url=url,
                         timeout_s=timeout_s)

    def close(self) -> None:
        if self._server is not None:
            self._server.stop()
            self._server = None
