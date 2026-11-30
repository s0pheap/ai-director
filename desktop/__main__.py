"""OpenMontage Desktop (prototype).

    python -m desktop                 # start the app (and Backlot) and open the browser
    python -m desktop --port 4760     # choose the port
    python -m desktop --model sonnet  # pass a model to every Claude Code turn
    python -m desktop --no-browser
"""

from __future__ import annotations

import argparse
import threading
import time
import webbrowser

from desktop import DEFAULT_PORT


def _ensure_backlot() -> str | None:
    try:
        from backlot import DEFAULT_PORT as BACKLOT_PORT
        from backlot.__main__ import _server_alive, _spawn_server
    except Exception:  # noqa: BLE001 - the board is optional for the prototype
        return None
    if not _server_alive(BACKLOT_PORT):
        try:
            _spawn_server(BACKLOT_PORT)
        except Exception:  # noqa: BLE001
            return None
        for _ in range(40):
            if _server_alive(BACKLOT_PORT):
                break
            time.sleep(0.25)
    return f"http://127.0.0.1:{BACKLOT_PORT}"


def main() -> None:
    parser = argparse.ArgumentParser(description="OpenMontage Desktop (prototype)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--model", help="Claude Code model alias or id for every turn")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-backlot", action="store_true")
    parser.add_argument("--budget", type=float, default=5.0, help="max USD per turn (Claude Code --max-budget-usd); 0 = none")
    args = parser.parse_args()

    import uvicorn

    from desktop.runner import Limits
    from desktop.server import create_app

    backlot_url = None if args.no_backlot else _ensure_backlot()
    try:
        app = create_app(backlot_url=backlot_url, model=args.model, limits=Limits(budget_usd=args.budget or None))
    except RuntimeError as exc:  # another copy already runs this state folder
        print(exc)
        if not args.no_browser:
            webbrowser.open(f"http://127.0.0.1:{args.port}/")
        raise SystemExit(1) from exc
    url = f"http://127.0.0.1:{args.port}/"
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    print(f"OpenMontage Desktop on {url}" + (f"  (board: {backlot_url})" if backlot_url else ""))
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
