"""The app's own window: the same screens, shown in a normal Windows window instead of a browser tab.

It uses Microsoft Edge WebView2, which is part of Windows 10/11. pywebview is imported only when the
window opens, so the server and the tests never need it. If the window cannot open (WebView2 missing,
or pywebview not installed), ``AppWindow.run`` raises ``WindowUnavailable`` and the launcher falls back
to the browser.

Closing the window hides it while a tray icon exists: the app keeps running next to the clock, so the
scheduled idea searches carry on. "Quit" in the tray really ends it.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger("harvionyx.window")

WIDTH, HEIGHT = 1280, 860
MIN_SIZE = (900, 600)
BACKGROUND = "#0d0f13"  # the app's dark background, so opening does not flash white

STARTING_HTML = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{height:100%;margin:0;background:#0d0f13;color:#c9ced8;
font:15px/1.5 "Segoe UI",system-ui,sans-serif;display:flex;align-items:center;justify-content:center}
@media (prefers-color-scheme: light){html,body{background:#f6f7f9;color:#3b4252}}
.box{text-align:center}.dot{display:inline-block;width:8px;height:8px;margin:0 3px;border-radius:50%;
background:#6366f1;animation:b 1.2s infinite ease-in-out}.dot:nth-child(2){animation-delay:.15s}
.dot:nth-child(3){animation-delay:.3s}@keyframes b{0%,80%,100%{opacity:.25}40%{opacity:1}}
</style></head><body><div class="box"><div><span class="dot"></span><span class="dot"></span>
<span class="dot"></span></div><p>Starting Harvionyx Marketing Assistant&hellip;</p></div></body></html>"""


class WindowUnavailable(RuntimeError):
    """The app window could not be opened; use the browser instead."""


class AppWindow:
    """One main window. ``run`` blocks the main thread; the other methods are safe from any thread."""

    def __init__(self, title: str, storage: Path, icon: Path | None = None, *,
                 hide_on_close: bool = True, on_first_hide: Callable[[], None] | None = None,
                 webview_module=None) -> None:
        self.title, self.storage, self.icon = title, storage, icon
        self.hide_on_close, self.on_first_hide = hide_on_close, on_first_hide
        self._webview = webview_module
        self._window = None
        self._pending_url: str | None = None
        self._quitting = False
        self._hidden_once = False
        self._minimized = False
        self._lock = threading.Lock()

    @property
    def is_open(self) -> bool:
        return self._window is not None

    # ------------------------------------------------------------------ setup

    def _load(self):
        if self._webview is None:
            try:
                import webview
            except Exception as exc:  # not installed, or its .NET bridge failed to load
                raise WindowUnavailable(f"pywebview is not available: {exc}") from exc
            self._webview = webview
        return self._webview

    def run(self, on_started: Callable[[], None] | None = None) -> None:
        """Open the window (showing "Starting...") and block until it is closed for good."""
        webview = self._load()
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True  # news links open in the normal browser
        webview.settings["ALLOW_DOWNLOADS"] = True
        try:
            with self._lock:
                if self._quitting:  # the app was told to stop before the window opened
                    return
                page = {"url": self._pending_url} if self._pending_url else {"html": STARTING_HTML}
                self._window = window = webview.create_window(
                    self.title, width=WIDTH, height=HEIGHT, min_size=MIN_SIZE,
                    background_color=BACKGROUND, text_select=True, zoomable=True, **page,
                )
            window.events.closing += self._on_closing
            window.events.minimized += self._on_minimized
            window.events.restored += self._on_restored
            window.events.maximized += self._on_restored
            self.storage.mkdir(parents=True, exist_ok=True)
            icon = str(self.icon) if self.icon and self.icon.is_file() else None
            # private_mode=False + storage_path keeps the login between starts.
            webview.start(on_started, gui="edgechromium", private_mode=False,
                          storage_path=str(self.storage), icon=icon)
        except WindowUnavailable:
            raise
        except Exception as exc:
            raise WindowUnavailable(f"the app window could not open: {exc}") from exc
        finally:
            with self._lock:
                self._window = None

    # ------------------------------------------------------------------ events

    def _on_closing(self) -> bool:
        """The owner clicked X. Hide instead of quitting while a tray icon can bring it back."""
        window = self._window
        if self._quitting or not self.hide_on_close or window is None:
            return True
        # Hide from another thread: this handler runs inside the window's own close event.
        threading.Thread(target=self._hide, args=(window,), name="harvionyx-hide", daemon=True).start()
        if not self._hidden_once:
            self._hidden_once = True
            if self.on_first_hide:
                try:
                    self.on_first_hide()
                except Exception:  # noqa: S110  # nosec B110 - a missing hint is not worth failing over
                    pass
        return False  # cancel the close

    @staticmethod
    def _hide(window) -> None:
        try:
            window.hide()
        except Exception:
            log.exception("Could not hide the window")

    def _on_minimized(self) -> None:
        self._minimized = True

    def _on_restored(self) -> None:
        self._minimized = False

    # ------------------------------------------------------------------ actions (any thread)

    def load(self, url: str) -> None:
        """Show this address (the app, once the server is ready). Before the window exists, it opens
        straight on it."""
        with self._lock:
            w = self._window
            if w is None:
                self._pending_url = url
                return
        w.load_url(url)

    def show(self) -> None:
        """Bring the window back (from the tray, or when Harvionyx is opened a second time)."""
        w = self._window
        if w is None:
            return
        try:
            w.show()
            if self._minimized:  # restore only a minimized window, so a maximized one stays maximized
                w.restore()
        except Exception:
            log.exception("Could not bring the window to the front")

    def close(self) -> None:
        """Close for good (Quit, or the server stopped)."""
        with self._lock:
            self._quitting = True
            w = self._window
        if w is not None:
            try:
                w.destroy()
            except Exception:
                log.exception("Could not close the window")
