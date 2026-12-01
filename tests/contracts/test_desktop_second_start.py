"""A second click on the icon waits for a copy that is still starting, instead of opening the browser."""

from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from desktop.__main__ import _ask_running_copy


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _serve_later(port: int, delay: float, ok: bool) -> HTTPServer:
    class Show(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            body = json.dumps({"ok": ok}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a): ...

    holder: dict = {}

    def start():
        time.sleep(delay)
        holder["s"] = HTTPServer(("127.0.0.1", port), Show)
        holder["s"].serve_forever()

    threading.Thread(target=start, daemon=True).start()
    return holder


def test_waits_for_a_copy_still_starting():
    port = _free_port()
    holder = _serve_later(port, 2.0, ok=True)
    try:
        assert _ask_running_copy(port, wait_s=15) is True
    finally:
        holder["s"].shutdown()


def test_a_copy_without_a_window_and_one_that_never_answers():
    port = _free_port()
    holder = _serve_later(port, 0, ok=False)
    time.sleep(0.3)
    try:
        assert _ask_running_copy(port) is False  # runs in the browser: the caller opens the page there
    finally:
        holder["s"].shutdown()
    started = time.monotonic()
    assert _ask_running_copy(_free_port(), wait_s=1.5) is None
    assert time.monotonic() - started < 10


def test_attention_reaches_the_window(tmp_path, monkeypatch):
    """A new question while the window is in the background: the route passes it to the window."""
    from fastapi.testclient import TestClient

    import desktop.server as srv

    monkeypatch.setattr(srv, "auth_status", lambda *a, **k: {"loggedIn": True})
    got: list = []

    class FakeWorker:
        current, claude = None, ["claude"]
        def refresh_tools(self): ...
        def apply_settings(self, **kw): ...
        def busy(self, _): return None
        def shutdown(self): ...

    app = srv.create_app(tmp_path, worker=FakeWorker(), attention=lambda title, text: got.append((title, text)))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        r = client.post("/api/window/attention", headers={"X-OpenMontage": "1"},
                        json={"title": "AI Director needs you", "text": "Coffee ad: the agent is waiting." + "x" * 500})
        assert r.json() == {"ok": True}
        assert client.post("/api/window/attention", json={}).status_code == 403  # only the app's own page
    assert got[0][0] == "AI Director needs you" and len(got[0][1]) == 200
