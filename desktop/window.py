"""The app window (the system's WebView2 through pywebview) and a tray icon (pystray).

Closing the window **hides** it when there is a tray icon: the server keeps running, so a video
that is being made carries on, and the tray icon opens the window again. Quit (in the tray menu)
stops everything; if a turn is running it asks first, because quitting interrupts it. Without
pystray, closing the window quits, with the same question.

Both libraries are imported only in ``run``, so the rest of the app works (and is tested) without
them. Install them with ``pip install -r requirements-desktop.txt``.
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Callable

TITLE = "AI Director"
QUIT_WHILE_BUSY = "A video is being made. Quitting stops it. Quit anyway?"


ICON = Path(__file__).resolve().parent / "assets" / "icon.ico"
APP_ID = "AIDirector.Desktop"  # groups the window under its own taskbar button and icon


def _icon_image():
    from PIL import Image

    return Image.open(ICON).resize((64, 64))


def use_own_taskbar_identity() -> None:
    """Without this, Windows shows the window as python.exe (its icon, grouped with other Python)."""
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:  # noqa: BLE001 - cosmetic
            pass


def set_window_icon(title: str = TITLE) -> None:
    """Put the app icon on the window's title bar and taskbar button (Windows)."""
    if sys.platform != "win32" or not ICON.is_file():
        return
    try:
        import ctypes

        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = ctypes.c_void_p
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return
        for which, size in ((0, 16), (1, 32)):  # ICON_SMALL, ICON_BIG
            icon = user32.LoadImageW(None, str(ICON), 1, size * 2 if which else size, size * 2 if which else size, 0x10)
            if icon:
                user32.SendMessageW(hwnd, 0x0080, which, ctypes.c_void_p(icon))  # WM_SETICON
    except Exception:  # noqa: BLE001 - cosmetic
        pass


def flash_window(title: str = TITLE) -> None:
    """Flash the window's taskbar button until it comes to the front (Windows)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        class FLASHWINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                        ("uCount", wintypes.UINT), ("dwTimeout", wintypes.DWORD)]

        hwnd = ctypes.windll.user32.FindWindowW(None, title)
        if hwnd:
            info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 0x3 | 0xC, 0, 0)  # FLASHW_ALL | FLASHW_TIMERNOFG
            ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))
    except Exception:  # noqa: BLE001 - cosmetic
        pass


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

    def attention(self, title: str, text: str) -> None:
        """A notification by the clock (from the tray icon) and the taskbar button flashing until the
        window comes to the front."""
        if self.tray is not None:
            try:
                self.tray.notify(text or title, title)
            except Exception:  # noqa: BLE001 - the flash still shows it
                pass
        flash_window()

    def run(self, busy: Callable[[], bool]) -> None:
        import webview

        use_own_taskbar_identity()
        # downloads (the video player's Download, saving a film) ask where to save; pywebview blocks them by default
        webview.settings["ALLOW_DOWNLOADS"] = True
        self.window = webview.create_window(TITLE, self.url, width=1320, height=860, min_size=(720, 520),
                                            background_color="#0f0f0f")
        self.window.events.shown += lambda: set_window_icon(TITLE)
        try:
            import pystray

            self.tray = pystray.Icon("aidirector", _icon_image(), TITLE, menu=pystray.Menu(
                pystray.MenuItem("Open AI Director", lambda: self.show(), default=True),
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
