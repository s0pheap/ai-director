"""Screenshots of the page in mock mode, for checking a screen by eye.

    python desktop/web/tests/shots.py                      # every route, desktop + narrow widths
    python desktop/web/tests/shots.py "#/p/coffee-ad/studio" "#/look"
    (from Git Bash, prefix MSYS_NO_PATHCONV=1 so the routes are not rewritten as paths)

Serves desktop/ui/dist (run `npm run build` in desktop/web first) on a free port, opens each route
with ?mock in headless Chromium, and writes PNGs to desktop/web/shots/. Prints any console errors
and fails if there are some.
"""

from __future__ import annotations

import functools
import http.server
import socketserver
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

WEB = Path(__file__).resolve().parents[1]
DIST = WEB.parent / "ui" / "dist"
OUT = WEB / "shots"
ROUTES = ["#/", "#/look", "#/library", "#/p/coffee-ad/studio", "#/p/coffee-ad/storyboard", "#/p/coffee-ad/script",
          "#/p/coffee-ad/media", "#/p/coffee-ad/timeline", "#/p/angkor-60s/timeline",
          "#/p/angkor-60s/studio", "#/p/brand-new/studio", "#/setup", "&firstrun#/setup", "#/settings"]
SIZES = {"wide": (1440, 900), "narrow": (760, 900), "phone": (400, 860)}


def main(routes: list[str]) -> int:
    if not (DIST / "index.html").is_file():
        print("Build first: cd desktop/web && npm run build")
        return 2
    OUT.mkdir(exist_ok=True)
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):  # noqa: D401 - silence request logs
            pass

    handler = functools.partial(Quiet, directory=str(DIST))
    with socketserver.TCPServer(("127.0.0.1", 0), handler) as httpd:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}/index.html?mock"
        errors: list[str] = []
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for size, (w, h) in SIZES.items():
                page = browser.new_page(viewport={"width": w, "height": h})
                page.on("console", lambda m: m.type == "error" and errors.append(f"{m.text}"))
                page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
                for route in routes:
                    page.goto(base + route)
                    page.wait_for_timeout(700)
                    name = route.replace("&", "").replace("#", "_").strip("_/").replace("/", "_").replace(":", "") or "home"
                    page.screenshot(path=str(OUT / f"{name}.{size}.png"))
                    overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
                    if overflow:
                        errors.append(f"{route} at {size}: the page scrolls sideways")
                page.close()
            browser.close()
        httpd.shutdown()
    print(f"{len(routes) * len(SIZES)} screenshots in {OUT}")
    for e in sorted(set(errors)):
        print("ERROR", e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ROUTES))
