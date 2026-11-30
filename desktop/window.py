"""The app window (the system's WebView2 through pywebview) and a tray icon (pystray).

Closing the window **hides** it when there is a tray icon: the server keeps running, so a video
that is being made carries on, and the tray icon opens the window again. Quit (in the tray menu)
stops everything; if a turn is running it asks first, because quitting interrupts it. Without
pystray, closing the window quits, with the same question.

Both libraries are imported only in ``run``, so the rest of the app works (and is tested) without
them. Install them with ``pip install -r requirements-desktop.txt``.
"""

from __future__ import annotations

import threading
from typing import Callable

TITLE = "OpenMontage"
QUIT_WHILE_BUSY = "A video is being made. Quitting stops it. Quit anyway?"


def _icon_image():
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((4, 4, 60, 60), radius=14, fill=(194, 84, 27, 255))
    draw.polygon([(24, 18), (24, 46), (46, 32)], fill=(255, 255, 255, 255))  # a play mark
    return image


class Window:
    def __init__(self, url: str):
        self.url = url
        self.window = None
        self.tray = None
        self._quitting = False
        self._ready = threading.Event()

    def show(self) -> None:
        if self.window is not None:
            self.window.show()
            self.window.restore()

    def run(self, busy: Callable[[], bool]) -> None:
        import webview

        self.window = webview.create_window(TITLE, self.url, width=1320, height=860, min_size=(720, 520))
        try:
            import pystray

            self.tray = pystray.Icon("openmontage", _icon_image(), TITLE, menu=pystray.Menu(
                pystray.MenuItem("Open OpenMontage", lambda: self.show(), default=True),
                pystray.MenuItem("Quit", lambda: self.quit(busy))))
            self.tray.run_detached()
        except Exception:  # noqa: BLE001 - no tray: closing the window quits
            self.tray = None

        def closing() -> bool:
            if self._quitting:
                return True
            if self.tray is not None:
                self.window.hide()  # keeps running in the tray
                return False
            return not busy() or self.window.create_confirmation_dialog(TITLE, QUIT_WHILE_BUSY)

        self.window.events.closing += closing
        webview.start()
        if self.tray is not None:
            self.tray.stop()

    def quit(self, busy: Callable[[], bool]) -> None:
        if busy():
            self.show()
            if not self.window.create_confirmation_dialog(TITLE, QUIT_WHILE_BUSY):
                return
        self._quitting = True
        self.window.destroy()
