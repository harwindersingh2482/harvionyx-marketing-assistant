"""The app's own window (app/window.py) and how the launcher uses it: closing hides it while the tray
icon is there, Quit closes it, a second launch brings it back, and the browser is the fallback."""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from types import SimpleNamespace

import pytest

import desktop
from app.version import APP_NAME
from app.window import STARTING_HTML, AppWindow, WindowUnavailable

# --------------------------------------------------------------------------- a fake pywebview


class FakeEvent:
    def __init__(self) -> None:
        self.handlers: list = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def fire(self) -> list:
        return [h() for h in self.handlers]


class FakeWin:
    def __init__(self, title: str, kw: dict) -> None:
        self.title, self.kw, self.calls = title, kw, []
        self.events = SimpleNamespace(closing=FakeEvent(), minimized=FakeEvent(), restored=FakeEvent(),
                                      maximized=FakeEvent())

    def __getattr__(self, name):
        if name in ("hide", "show", "restore", "destroy"):
            return lambda: self.calls.append(name)
        raise AttributeError(name)

    def load_url(self, url: str) -> None:
        self.calls.append(("load", url))


class FakeWebview:
    def __init__(self, scenario=None, fail_start: bool = False) -> None:
        self.settings: dict = {}
        self.windows: list[FakeWin] = []
        self.scenario, self.fail_start, self.start_kw = scenario, fail_start, {}

    def create_window(self, title, **kw):
        self.windows.append(FakeWin(title, kw))
        return self.windows[-1]

    def start(self, func=None, **kw):
        self.start_kw = kw
        if self.fail_start:
            raise RuntimeError("WebView2 runtime not found")
        if func:
            func()
        if self.scenario:
            self.scenario(self.windows[-1])


def _wait_for(check, timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


def _window(tmp_path, fake, **kw) -> AppWindow:
    return AppWindow(APP_NAME, storage=tmp_path / "webview", webview_module=fake, **kw)


# --------------------------------------------------------------------------- AppWindow


def test_window_opens_on_the_starting_page_and_keeps_its_login(tmp_path):
    fake = FakeWebview()
    _window(tmp_path, fake).run()
    win = fake.windows[0]
    assert win.title == APP_NAME and win.kw["html"] == STARTING_HTML
    assert fake.start_kw["gui"] == "edgechromium"
    assert fake.start_kw["private_mode"] is False  # the login survives a restart
    assert fake.start_kw["storage_path"] == str(tmp_path / "webview")
    assert (tmp_path / "webview").is_dir()
    assert fake.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] is True


def test_closing_hides_and_tells_the_owner_once(tmp_path):
    hints: list[bool] = []

    def scenario(win):
        assert win.events.closing.fire() == [False]  # close cancelled...
        assert _wait_for(lambda: "hide" in win.calls)  # ...window hidden instead
        assert win.events.closing.fire() == [False]

    window = _window(tmp_path, FakeWebview(scenario), on_first_hide=lambda: hints.append(True))
    window.run()
    assert hints == [True]


def test_closing_really_closes_without_a_tray_or_after_quit(tmp_path):
    def scenario(win):
        assert win.events.closing.fire() == [True]

    _window(tmp_path, FakeWebview(scenario), hide_on_close=False).run()

    window = None

    def quit_then_close(win):
        window.close()
        assert "destroy" in win.calls
        assert win.events.closing.fire() == [True]

    window = _window(tmp_path, FakeWebview(quit_then_close))
    window.run()


def test_load_before_and_after_the_window_exists(tmp_path):
    def scenario(win):
        window.load("http://127.0.0.1:8765/again")
        assert ("load", "http://127.0.0.1:8765/again") in win.calls

    fake = FakeWebview(scenario)
    window = _window(tmp_path, fake)
    window.load("http://127.0.0.1:8765/")  # the server was ready before the window
    window.run()
    assert fake.windows[0].kw["url"] == "http://127.0.0.1:8765/" and "html" not in fake.windows[0].kw
    assert not window.is_open


def test_show_restores_only_a_minimized_window(tmp_path):
    def scenario(win):
        assert window.is_open
        window.show()
        assert win.calls == ["show"]  # a maximized window stays maximized
        win.events.minimized.fire()
        window.show()
        assert win.calls[-2:] == ["show", "restore"]
        win.events.restored.fire()
        window.show()
        assert win.calls[-1] == "show"

    window = _window(tmp_path, FakeWebview(scenario))
    window.run()
    window.show()  # after the window is gone: nothing to do, no error


def test_close_before_run_opens_nothing(tmp_path):
    fake = FakeWebview()
    window = _window(tmp_path, fake)
    window.close()
    window.run()
    assert fake.windows == []


def test_missing_webview2_is_reported_as_unavailable(tmp_path):
    with pytest.raises(WindowUnavailable, match="WebView2"):
        _window(tmp_path, FakeWebview(fail_start=True)).run()


def test_missing_pywebview_is_reported_as_unavailable(tmp_path, monkeypatch):
    import builtins

    real_import = builtins.__import__

    def no_webview(name, *args, **kwargs):
        if name == "webview":
            raise ImportError("No module named 'webview'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_webview)
    with pytest.raises(WindowUnavailable, match="pywebview"):
        AppWindow(APP_NAME, storage=tmp_path / "webview").run()


# --------------------------------------------------------------------------- launcher


def test_show_endpoint_needs_the_secret_and_a_window():
    shown: list[bool] = []
    has_window = [True]

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    def on_show() -> bool:
        shown.append(True)
        return has_window[0]

    app = desktop.ControlMiddleware(inner, "s3cret-token", lambda: pytest.fail("must not quit"), on_show)

    def call(token: str | None) -> int:
        headers = [(b"x-harvionyx-control", token.encode())] if token else []
        sent: list[dict] = []

        async def send(msg):
            sent.append(msg)

        async def receive():
            return {"type": "http.request", "body": b""}

        scope = {"type": "http", "path": desktop.SHOW_PATH, "method": "POST", "headers": headers}
        asyncio.run(app(scope, receive, send))
        return sent[0]["status"]

    assert call("wrong") == 403 and call(None) == 403
    assert shown == []
    assert call("s3cret-token") == 200 and shown == [True]
    has_window[0] = False
    assert call("s3cret-token") == 404  # browser mode: the second launch opens a tab instead


def test_window_mode_is_skipped_when_headless(monkeypatch, tmp_path):
    monkeypatch.delenv("HARVIONYX_NO_BROWSER", raising=False)
    monkeypatch.delenv("HARVIONYX_NO_WINDOW", raising=False)
    assert isinstance(desktop.make_window(tmp_path), AppWindow)
    monkeypatch.setenv("HARVIONYX_NO_WINDOW", "1")
    assert desktop.make_window(tmp_path) is None
    monkeypatch.delenv("HARVIONYX_NO_WINDOW")
    monkeypatch.setenv("HARVIONYX_NO_BROWSER", "1")
    assert desktop.make_window(tmp_path) is None


class FakeAppWindow:
    """Stands in for AppWindow inside run_app (no real window in tests)."""

    def __init__(self, fail: bool = False, on_load=None) -> None:
        self.fail, self.loaded, self.shown, self.on_load = fail, [], 0, on_load
        self.hide_on_close, self.on_first_hide = True, None
        self.is_open = False
        self._closed = threading.Event()

    def run(self) -> None:
        if self.fail:
            raise WindowUnavailable("the app window could not open: WebView2 runtime not found")
        self.is_open = True
        self._closed.wait(30)
        self.is_open = False

    def load(self, url: str) -> None:
        self.loaded.append(url)
        if self.on_load:
            self.on_load()
        self._closed.set()  # the owner closes the window

    def show(self) -> None:
        self.shown += 1

    def close(self) -> None:
        self._closed.set()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((desktop.HOST, 0))
        return s.getsockname()[1]


def _start_env(monkeypatch, data, window) -> str:
    port = _free_port()
    monkeypatch.setenv("HARVIONYX_NO_TRAY", "1")
    monkeypatch.delenv("HARVIONYX_NO_BROWSER", raising=False)
    monkeypatch.setenv("WEB_DIR", str(data))
    monkeypatch.setattr(desktop, "choose_port", lambda preferred, saved=None: (port, False))
    monkeypatch.setattr(desktop, "make_window", lambda _data: window)
    return f"http://{desktop.HOST}:{port}/"


def test_app_opens_in_its_window_not_the_browser(monkeypatch, tmp_path):
    data = tmp_path / "home"
    data.mkdir()
    window = FakeAppWindow()
    opened: list[str] = []
    monkeypatch.setattr(desktop.webbrowser, "open", lambda url, *a, **k: opened.append(url))
    url = _start_env(monkeypatch, data, window)
    assert desktop.run_app(data, data / "logs" / "harvionyx.log") == 0  # closing the window ended it
    assert window.loaded == [url]
    assert opened == []
    assert window.hide_on_close is False  # no tray icon here, so X really quits


def test_browser_is_the_fallback_when_the_window_cannot_open(monkeypatch, tmp_path):
    data = tmp_path / "home"
    data.mkdir()
    window = FakeAppWindow(fail=True)
    opened: list[str] = []

    def browser(url, *_a, **_k):
        opened.append(url)
        # Then the owner quits (as Quit in the tray would); a second launch must not find a window.
        def later():
            _wait_for(lambda: desktop.read_saved_port(data) is not None)
            assert desktop.request_show(data) is False
            desktop.request_quit(data)

        threading.Thread(target=later, daemon=True).start()
        return True

    monkeypatch.setattr(desktop.webbrowser, "open", browser)
    url = _start_env(monkeypatch, data, window)
    assert desktop.run_app(data, data / "logs" / "harvionyx.log") == 0
    assert opened == [url]  # exactly once
    assert window.loaded == []


def test_second_launch_brings_the_window_back(monkeypatch, tmp_path):
    data = tmp_path / "home"
    data.mkdir()
    answers: list[bool] = []
    window = FakeAppWindow(on_load=lambda: answers.append(desktop.request_show(data)))
    _start_env(monkeypatch, data, window)
    assert desktop.run_app(data, data / "logs" / "harvionyx.log") == 0
    assert answers == [True] and window.shown == 1
