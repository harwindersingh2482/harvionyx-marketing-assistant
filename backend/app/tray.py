"""System-tray icon for the desktop app (Windows notification area, next to the clock).

pystray and Pillow are imported only when the tray starts, so the server and the tests never need them.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

OPEN = "Open Harvionyx"
RESET_CODE = "Get password reset code"
OPEN_DATA = "Open data folder"
OPEN_LOG = "Open log file"
START_WITH_WINDOWS = "Start with Windows"
QUIT = "Quit"


@dataclass
class TrayActions:
    open_app: Callable[[], None]
    reset_code: Callable[[], None]
    open_data: Callable[[], None]
    open_log: Callable[[], None]
    quit: Callable[[], None]
    # Both None hides "Start with Windows" (e.g. when running from source).
    startup_enabled: Callable[[], bool] | None = None
    set_startup: Callable[[bool], None] | None = None


def menu_items(actions: TrayActions) -> list[tuple[str, Callable[[], None], bool]]:
    """(label, action, is_default) in menu order; the default runs on a click of the icon."""
    items = [
        (OPEN, actions.open_app, True),
        (RESET_CODE, actions.reset_code, False),
        (OPEN_DATA, actions.open_data, False),
        (OPEN_LOG, actions.open_log, False),
    ]
    if actions.startup_enabled and actions.set_startup:
        enabled, setter = actions.startup_enabled, actions.set_startup
        items.append((START_WITH_WINDOWS, lambda: setter(not enabled()), False))
    items.append((QUIT, actions.quit, False))
    return items


def load_image(icon_path: Path | None):
    from PIL import Image, ImageDraw

    if icon_path and icon_path.is_file():
        try:
            return Image.open(icon_path).convert("RGBA")
        except OSError:
            pass
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))  # plain indigo tile if the icon file is missing
    ImageDraw.Draw(img).rounded_rectangle((0, 0, 63, 63), radius=14, fill=(79, 70, 229, 255))
    return img


class Tray:
    def __init__(self, actions: TrayActions, tooltip: str, icon_path: Path | None) -> None:
        import pystray

        def entry(label: str, fn: Callable[[], None], default: bool):
            kwargs = {}
            if label == START_WITH_WINDOWS and actions.startup_enabled:
                is_on = actions.startup_enabled
                kwargs["checked"] = lambda _item: is_on()
            return pystray.MenuItem(label, lambda _icon, _item: fn(), default=default, **kwargs)

        entries = [entry(*item) for item in menu_items(actions)]
        entries.insert(len(entries) - 1, pystray.Menu.SEPARATOR)
        self.icon = pystray.Icon("harvionyx", load_image(icon_path), tooltip[:127], pystray.Menu(*entries))

    def run(self, on_ready: Callable[[], None] | None = None) -> None:
        """Blocks (main thread) until stop() is called."""

        def setup(icon) -> None:
            icon.visible = True
            if on_ready:
                on_ready()

        self.icon.run(setup=setup)

    def run_detached(self, on_ready: Callable[[], None] | None = None) -> None:
        """Starts the icon on its own thread and returns (used while the app window owns the main thread)."""

        def setup(icon) -> None:
            icon.visible = True
            if on_ready:
                on_ready()

        self.icon.run_detached(setup=setup)

    def notify(self, message: str, title: str = "") -> None:
        try:
            self.icon.notify(message, title)
        except Exception:  # noqa: S110  # nosec B110 - a missing balloon tip is not worth failing over
            pass

    def stop(self) -> None:
        self.icon.stop()
