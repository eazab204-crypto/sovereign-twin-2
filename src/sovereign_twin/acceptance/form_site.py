"""A controlled site for the browser form tests.

The capability-completion work has to prove things about correlation, and those
proofs need pages that misbehave on purpose: a form whose own request fails while
something else on the page succeeds, a timer that mutates the document on its own,
a request that was already in flight before the submit, and a page that talks to
the submission endpoint behind the submit's back.

So this is the same idea as ``local_site``: a real HTTP server on the loopback
interface, real documents, real requests, no network dependency. The behaviour is
chosen by query string, so one server serves every case and a test names the one
it needs.
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

#: The ports Chromium refuses to navigate to (``net::ERR_UNSAFE_PORT``), from its
#: own restricted list. A free bind can land on one of them: on 2026-12-28 the
#: owner's laptop handed out 1723 for a loopback bind, and every form-submission
#: test failed at the first navigation because the browser would not open the
#: page. The port is the environment's choice, so the site asks for another one.
RESTRICTED_PORTS = frozenset({
    1, 7, 9, 11, 13, 15, 17, 19, 20, 21, 22, 23, 25, 37, 42, 43, 53, 69, 77, 79, 87,
    95, 101, 102, 103, 104, 109, 110, 111, 113, 115, 117, 119, 123, 135, 137, 139,
    143, 161, 179, 389, 427, 465, 512, 513, 514, 515, 526, 530, 531, 532, 540, 548,
    554, 556, 563, 587, 601, 636, 989, 990, 993, 995, 1719, 1720, 1723, 2049, 3659,
    4045, 5060, 5061, 6000, 6566, 6665, 6666, 6667, 6668, 6669, 6697, 10080,
})


def bind_usable_port(handler, attempts: int = 32) -> HTTPServer:
    """A loopback server on a free port the browser will actually open.

    A restricted port is closed and another one asked for. The loop is bounded so a
    machine that can only hand out restricted ports fails with a sentence rather
    than hanging the suite.
    """
    for _ in range(attempts):
        server = HTTPServer(("127.0.0.1", 0), handler)
        if server.server_address[1] not in RESTRICTED_PORTS:
            return server
        server.server_close()
    raise RuntimeError(
        f"no free loopback port outside Chromium's restricted list after {attempts} "
        f"attempts")

FORM_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>form</title></head>
<body>
  <h1 id="title">Submission</h1>
  <form id="f" method="POST" action="{action}">
    <input id="field" name="field" value="value">
    <button id="go" type="submit">Send</button>
  </form>
  {extra}
</body></html>
"""

FETCH_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>fetch form</title></head>
<body>
  <h1 id="title">Submission</h1>
  <form id="f">
    <input id="field" name="field" value="value">
    <button id="go" type="submit">Send</button>
  </form>
  <div id="out"></div>
  <script>
    document.getElementById('f').addEventListener('submit', async (event) => {{
      event.preventDefault();
      try {{
        const response = await fetch('{endpoint}', {{
          method: 'POST',
          headers: {{'content-type': 'application/x-www-form-urlencoded'}},
          body: 'field=value',
        }});
        const body = await response.json();
        const node = document.createElement('div');
        node.id = body.ok ? 'done' : 'error';
        node.textContent = body.ok ? 'Saved' : 'Failed';
        document.getElementById('out').appendChild(node);
      }} catch (error) {{
        const node = document.createElement('div');
        node.id = 'error';
        node.textContent = 'Threw';
        document.getElementById('out').appendChild(node);
      }}
    }});
  </script>
  {extra}
</body></html>
"""

POLL_SCRIPT = """<div id="poll">idle</div>
<script>
  setInterval(async () => {
    const response = await fetch('/api/poll', {method: 'POST'});
    const body = await response.json();
    document.getElementById('poll').textContent = body.message;
  }, 200);
</script>
"""

HEARTBEAT_SCRIPT = """<script>
  const beat = () => fetch('{endpoint}', {{method: 'POST', body: 'field=beat'}});
  setInterval(beat, 100);
  document.getElementById('f').addEventListener('submit', beat, true);
</script>
"""

PREFIRE_SCRIPT = """<script>
  fetch('/api/submit', {method: 'POST', body: 'field=early'});
  document.getElementById('go').addEventListener('click', (event) => { event.preventDefault(); });
  document.getElementById('go').setAttribute('type', 'button');
</script>
"""

DOWNLOAD_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>download</title></head>
<body><a id="get" href="/file">Get the file</a></body></html>
"""

SUCCESS_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>saved</title></head>
<body><h1>Thank you</h1><div id="done">Saved</div></body></html>
"""

FAILURE_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>failed</title></head>
<body><h1>Not saved</h1><div id="error">Failed</div></body></html>
"""


class _Handler(BaseHTTPRequestHandler):
    site: "FormSite"

    def _send(self, status: int, body: str, content_type: str = "text/html; charset=utf-8") -> None:
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", content_type)
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):  # noqa: N802 - http.server API
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        result = (query.get("result") or ["ok"])[0]
        extra = ""
        if (query.get("poll") or [""])[0] == "1":
            extra += POLL_SCRIPT
        if (query.get("heartbeat") or [""])[0] == "1":
            extra += HEARTBEAT_SCRIPT.format(endpoint=f"/api/submit?result={result}")
        if (query.get("prefire") or [""])[0] == "1":
            extra += PREFIRE_SCRIPT
        if parsed.path == "/download":
            self._send(200, DOWNLOAD_PAGE)
            return
        if parsed.path == "/file":
            payload = b"sovereign twin download fixture\n"
            self.send_response(200)
            self.send_header("content-type", "application/octet-stream")
            self.send_header("content-disposition", 'attachment; filename="report.txt"')
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if parsed.path == "/form":
            action = f"/submit?result={result}"
            self._send(200, FORM_PAGE.format(action=action, extra=extra))
            return
        if parsed.path == "/fetch":
            endpoint = f"/api/submit?result={result}"
            self._send(200, FETCH_PAGE.format(endpoint=endpoint, extra=extra))
            return
        self._send(404, "<html><body>not found</body></html>")

    def do_POST(self):  # noqa: N802 - http.server API
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        result = (query.get("result") or ["ok"])[0]
        length = int(self.headers.get("content-length") or 0)
        self.rfile.read(length)
        self.site.requests.append({
            "path": parsed.path,
            "nonce_header": self.headers.get("x-instinct-submit"),
            "content_type": self.headers.get("content-type"),
        })
        if parsed.path == "/api/poll":
            self._send(200, '{"ok": true, "message": "Saved"}', "application/json")
            return
        if parsed.path == "/api/submit":
            if result == "ok":
                self._send(200, '{"ok": true, "message": "Saved"}', "application/json")
            else:
                self._send(500, '{"ok": false, "message": "Failed"}', "application/json")
            return
        if parsed.path == "/submit":
            if result == "ok":
                self._send(200, SUCCESS_PAGE)
            else:
                self._send(500, FAILURE_PAGE)
            return
        self._send(404, "<html><body>not found</body></html>")

    def log_message(self, *_args):  # keep the test output clean
        return


class FormSite:
    """Serve the form pages on 127.0.0.1 for the duration of a block."""

    def __init__(self) -> None:
        handler = type("BoundHandler", (_Handler,), {"site": self})
        self._server = bind_usable_port(handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self.port = self._server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.requests: list[dict] = []

    def url(self, path: str) -> str:
        return f"{self.base}{path}"

    def __enter__(self) -> "FormSite":
        self._thread.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)
