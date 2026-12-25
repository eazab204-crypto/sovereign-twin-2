"""A controlled web page for the browser step.

The acceptance run needs a page whose content cannot change under it. A public
site is a moving target - `example.com` no longer contains the `<h1>` it used to,
which is exactly the kind of assumption a test must not make. So the run serves
its own page over HTTP on the loopback interface: a real navigation, a real
document, a real DOM, no network dependency.
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

PAGE = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Sovereign Twin acceptance page</title></head>
<body>
  <h1 id="title">Sovereign Twin acceptance</h1>
  <p id="body-text">This page is served by the acceptance harness over HTTP on the loopback interface.</p>
  <ul id="steps"><li>plan</li><li>authorize</li><li>execute</li><li>verify</li></ul>
</body>
</html>
"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server API
        payload = PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args):  # keep the test output clean
        return


class LocalSite:
    """Serve one fixed page on 127.0.0.1 for the duration of a block."""

    def __init__(self) -> None:
        self._server = HTTPServer(("127.0.0.1", 0), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self.port = self._server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/acceptance"

    def __enter__(self) -> "LocalSite":
        self._thread.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)
