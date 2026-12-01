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
