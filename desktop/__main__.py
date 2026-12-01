"""AI Director (the OpenMontage desktop app).

    python -m desktop --window        # the app in its own window, with a tray icon (Start AI Director)
    python -m desktop                 # the app in your browser
    python -m desktop --port 4760     # choose the port
    python -m desktop --model sonnet  # this run only; Settings keeps the saved choice
    python -m desktop --budget 2      # this run only: max USD per turn (0 = none)
    python -m desktop --no-browser
    python -m desktop --window --wait-pid 1234   # after an update: start once the old copy has exited

A second start does not open a second copy: it asks the running one to show its window (or opens
the page in the browser).
"""

from __future__ import annotations

import argparse
import json
import threading
import time
import urllib.request
import webbrowser

from desktop import DEFAULT_PORT, STATE_DIR


def _ask_running_copy(port: int) -> bool:
    """Another copy runs: ask it to show its window. True when it answered."""
    try:
        request = urllib.request.Request(f"http://127.0.0.1:{port}/api/window/show", data=b"{}", method="POST",
                                         headers={"Content-Type": "application/json", "X-OpenMontage": "1"})
        return bool(json.loads(urllib.request.urlopen(request, timeout=5).read()).get("ok"))
    except (OSError, ValueError):
        return False


def _wait_for_exit(pid: int, timeout_s: float = 60) -> None:
    """Wait until process ``pid`` has exited (the old copy, after an update), at most ``timeout_s``."""
    import os

    if os.name == "nt":
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if handle:
            kernel.WaitForSingleObject(handle, int(timeout_s * 1000))
            kernel.CloseHandle(handle)
        return
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.2)


def _start_missing() -> None:
    """A fresh install: Lemo-Opuscar (and the Remotion packages, if missing) install in the background."""
    try:
        from desktop import setup

        setup.start_missing(STATE_DIR)
    except Exception as exc:  # noqa: BLE001 - the Setup page offers the same fixes
        print(f"Background setup did not start: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Director")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--window", action="store_true", help="open in its own window with a tray icon")
    parser.add_argument("--model", help="Claude model for this run (Settings keeps the saved one)")
    parser.add_argument("--budget", type=float, default=None, help="max USD per turn for this run; 0 = none")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--wait-pid", type=int, default=0, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.wait_pid:
        _wait_for_exit(args.wait_pid)

    import uvicorn

    from desktop import appsettings
    from desktop.runner import Limits
    from desktop.server import create_app

    url = f"http://127.0.0.1:{args.port}/"
    saved = appsettings.load(STATE_DIR)
    limits = None
    if args.budget is not None:
        limits = appsettings.limits(saved)
        limits.budget_usd = args.budget or None
    window = None
    if args.window:
        try:
            import webview  # noqa: F401 - optional (requirements-desktop.txt)

            from desktop.window import Window

            window = Window(url)
        except ImportError:
            print("pywebview is not installed: opening in the browser (pip install -r requirements-desktop.txt)")
    try:
        app = create_app(model=args.model, limits=limits,
                         show_window=window.show if window else None)
    except RuntimeError as exc:  # another copy already runs this state folder
        if not _ask_running_copy(args.port) and not args.no_browser:
            webbrowser.open(url)
        print(exc)
        raise SystemExit(0) from exc
    print(f"AI Director on {url}")
    threading.Thread(target=_start_missing, name="setup-start", daemon=True).start()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=args.port, log_level="warning"))
    if window is None:
        if not args.no_browser:
            threading.Timer(1.0, lambda: webbrowser.open(url)).start()
        server.run()
        return
    thread = threading.Thread(target=server.run, name="desktop-server", daemon=True)
    thread.start()
    for _ in range(80):  # the window opens once the page answers
        if server.started:
            break
        time.sleep(0.1)
    window.run(busy=lambda: app.state.worker.current is not None)  # blocks until Quit
    server.should_exit = True
    thread.join(40)


if __name__ == "__main__":
    main()
