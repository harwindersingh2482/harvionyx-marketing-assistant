"""Desktop (single EXE) mode: data folder, secret key, same-origin UI, ports, single instance, startup
failures, self-install, Host-header protection, log redaction, tray menu."""

from __future__ import annotations

import asyncio
import io
import logging
import socket
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import desktop
from app import config, logsetup, tray
from app.main import create_app, host_name
from app.version import APP_NAME, __version__

_REAL_MESSAGE_BOX = desktop.message_box  # the autouse fixture below replaces it

LOCAL = "http://127.0.0.1:8765"


@pytest.fixture(autouse=True)
def _desktop_env(monkeypatch, tmp_path):
    """Keep every test away from the real data folder, browser, message boxes and root log handlers."""
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(config, "DATA_DIR", data)
    for name in ("HARVIONYX_NO_INSTALL", "HARVIONYX_NO_BROWSER", "HARVIONYX_NO_TRAY", "HARVIONYX_NO_WINDOW",
                 "PORT", "WEB_DIR",
                 "ALLOWED_HOSTS", "PUBLIC_API_URL"):
        monkeypatch.delenv(name, raising=False)
    opened: list[str] = []
    boxes: list[tuple[str, str]] = []
    monkeypatch.setattr(desktop.webbrowser, "open", lambda url, *a, **k: opened.append(url) or True)
    monkeypatch.setattr(desktop, "message_box",
                        lambda text, title=APP_NAME, kind="info", **_kw: boxes.append((kind, text))
                        or kind == "question")
    root = logging.getLogger()
    before, level = list(root.handlers), root.level
    yield {"data": data, "opened": opened, "boxes": boxes}
    for h in list(root.handlers):
        if h not in before:
            root.removeHandler(h)
            h.close()
    root.setLevel(level)


class FakeInstance:
    def __init__(self, owned: bool) -> None:
        self.owned, self.released, self.waited = owned, False, False

    def wait(self, _ms: int) -> bool:
        self.waited = True
        return False

    def release(self) -> None:
        self.released = True


# --------------------------------------------------------------------------- data folder and secret


def test_data_dir_choices(monkeypatch, tmp_path):
    monkeypatch.delenv("HARVIONYX_HOME", raising=False)
    monkeypatch.setattr(config, "FROZEN", False)
    assert config.data_dir() == config.BACKEND_DIR / "data"

    monkeypatch.setattr(config, "FROZEN", True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    # A packaged EXE must keep data outside its temporary unpack folder.
    assert config.data_dir() == tmp_path / "Harvionyx Marketing Assistant"

    monkeypatch.setenv("HARVIONYX_HOME", str(tmp_path / "custom"))
    assert config.data_dir() == tmp_path / "custom"


def test_frozen_exe_reads_only_the_data_folder_env():
    # In the EXE, REPO_DIR/BACKEND_DIR point into %TEMP%: a stray .env there must not apply.
    assert config.env_files(frozen=True) == (config.DATA_DIR / ".env",)
    assert config.env_files(frozen=False)[-1] == config.DATA_DIR / ".env"
    assert config.REPO_DIR / ".env" in config.env_files(frozen=False)


def test_secret_created_once_and_reused(monkeypatch, tmp_path):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.setattr(config.Settings, "model_config", {**config.Settings.model_config, "env_file": ()})
    config.get_settings.cache_clear()
    desktop.ensure_secret(tmp_path)
    first = (tmp_path / "secret.key").read_text(encoding="utf-8")
    assert len(first) >= 32
    assert config.get_settings().secret_key == first

    monkeypatch.delenv("SECRET_KEY")
    config.get_settings.cache_clear()
    desktop.ensure_secret(tmp_path)
    assert config.get_settings().secret_key == first  # same key after restart: sessions stay valid


def test_secret_from_env_is_kept(monkeypatch, tmp_path):
    monkeypatch.setenv("SECRET_KEY", "x" * 40)
    desktop.ensure_secret(tmp_path)
    assert not (tmp_path / "secret.key").exists()


def test_env_example_is_refreshed_every_start(monkeypatch, tmp_path, _desktop_env):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / ".env.example").write_text("NEW=1\n", encoding="utf-8")
    (_desktop_env["data"] / ".env.example").write_text("OLD=1\n", encoding="utf-8")
    monkeypatch.setattr(desktop, "bundle_dir", lambda: bundle)
    monkeypatch.setenv("SECRET_KEY", "y" * 40)
    desktop.prepare_environment()
    assert (_desktop_env["data"] / ".env.example").read_text(encoding="utf-8") == "NEW=1\n"


# --------------------------------------------------------------------------- UI + Host header


def _web(tmp_path: Path) -> Path:
    web = tmp_path / "web"
    (web / "top").mkdir(parents=True)
    (web / "index.html").write_text("<h1>home</h1>", encoding="utf-8")
    (web / "top" / "index.html").write_text("<h1>top</h1>", encoding="utf-8")
    (web / "404.html").write_text("<h1>missing</h1>", encoding="utf-8")
    return web


def test_serves_ui_and_api_on_one_origin(monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_DIR", str(_web(tmp_path)))
    config.get_settings.cache_clear()
    with TestClient(create_app(), base_url=LOCAL) as c:
        assert "home" in c.get("/").text
        assert "top" in c.get("/top/").text
        assert c.get("/health").json()["app"] == "harvionyx"
        assert c.get("/api/auth/setup").json()["needs_setup"] is True
        missing = c.get("/no-such-page/")
        assert missing.status_code == 404 and "missing" in missing.text


def test_no_ui_mount_without_web_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_DIR", str(tmp_path / "absent"))
    config.get_settings.cache_clear()
    with TestClient(create_app()) as c:
        assert c.get("/").status_code == 404
        assert c.get("/health").status_code == 200


def test_app_reports_its_version():
    config.get_settings.cache_clear()
    app = create_app()
    assert app.version == __version__ and app.title == APP_NAME


@pytest.mark.parametrize(("raw", "expected"), [
    ("127.0.0.1:8765", "127.0.0.1"), ("LOCALHOST", "localhost"), ("[::1]:8765", "::1"), ("::1", "::1"),
    ("evil.example.", "evil.example"), ("", ""),
])
def test_host_name_parsing(raw, expected):
    assert host_name(raw) == expected


def test_desktop_mode_rejects_foreign_host(monkeypatch, tmp_path):
    """DNS rebinding: a web page pointing its own name at 127.0.0.1 must not reach the app."""
    monkeypatch.setenv("WEB_DIR", str(_web(tmp_path)))
    config.get_settings.cache_clear()
    with TestClient(create_app(), base_url=LOCAL) as c:
        for host in ("127.0.0.1:8765", "localhost:8767", "[::1]:8765", "127.0.0.1"):
            assert c.get("/health", headers={"Host": host}).status_code == 200, host
        for host in ("evil.example", "evil.example:8765", "127.0.0.1.evil.example", ""):
            r = c.get("/api/auth/setup", headers={"Host": host})
            assert r.status_code == 400 and "not allowed" in r.text, host
        r = c.post("/api/auth/register", headers={"Host": "attacker.test:8765"},
                   json={"email": "a@b.co", "password": "password123", "name": "x"})
        assert r.status_code == 400
        assert c.get("/", headers={"Host": "attacker.test"}).status_code == 400  # static UI too


def test_allowed_hosts_setting_and_tracking_endpoint(monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_DIR", str(_web(tmp_path)))
    monkeypatch.setenv("ALLOWED_HOSTS", "app.example.com, *.tunnel.example")
    monkeypatch.setenv("PUBLIC_API_URL", "https://api.example.com")
    config.get_settings.cache_clear()
    with TestClient(create_app(), base_url=LOCAL) as c:
        for host in ("app.example.com", "x.tunnel.example", "api.example.com", "127.0.0.1:8765"):
            assert c.get("/health", headers={"Host": host}).status_code == 200, host
        assert c.get("/health", headers={"Host": "tunnel.example.evil"}).status_code == 400
        # The website snippet keeps reaching /t/event on a configured host.
        r = c.post("/t/event", headers={"Host": "api.example.com"}, content="{}")
        assert "not allowed" not in r.text


def test_server_mode_without_setting_does_not_check_host(monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_DIR", str(tmp_path / "absent"))
    monkeypatch.setattr(config, "FROZEN", False)
    config.get_settings.cache_clear()
    with TestClient(create_app()) as c:  # Host: testserver
        assert c.get("/health").status_code == 200
    monkeypatch.setenv("ALLOWED_HOSTS", "api.example.com")
    config.get_settings.cache_clear()
    with TestClient(create_app()) as c:
        assert c.get("/health").status_code == 400
        assert c.get("/health", headers={"Host": "api.example.com"}).status_code == 200


def test_star_turns_host_check_off(monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_DIR", str(_web(tmp_path)))
    monkeypatch.setenv("ALLOWED_HOSTS", "*")
    config.get_settings.cache_clear()
    with TestClient(create_app()) as c:
        assert c.get("/health").status_code == 200


# --------------------------------------------------------------------------- ports


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((desktop.HOST, 0))
        return s.getsockname()[1]


def test_choose_port_skips_busy_port(monkeypatch):
    monkeypatch.setattr(desktop, "FALLBACK_PORTS", ())
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((desktop.HOST, 0))
        s.listen()
        busy = s.getsockname()[1]
        port, running = desktop.choose_port(busy)
        assert port != busy and running is False  # another program holds it: not ours


def test_choose_port_tries_fixed_fallbacks_before_random(monkeypatch):
    fallback = _free_port()
    monkeypatch.setattr(desktop, "FALLBACK_PORTS", (fallback,))
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((desktop.HOST, 0))
        s.listen()
        assert desktop.choose_port(s.getsockname()[1]) == (fallback, False)


def test_saved_port_wins_so_the_address_stays_the_same(monkeypatch):
    saved, preferred = _free_port(), _free_port()
    assert desktop.choose_port(preferred, saved) == (saved, False)


def test_running_copy_found_on_busy_port(monkeypatch):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((desktop.HOST, 0))
        s.listen()
        busy = s.getsockname()[1]
        monkeypatch.setattr(desktop, "is_ours", lambda p, timeout=1.5: p == busy)
        assert desktop.choose_port(busy) == (busy, True)


def test_port_file_round_trip(tmp_path):
    assert desktop.read_saved_port(tmp_path) is None
    desktop.save_port(tmp_path, 8767)
    assert desktop.read_saved_port(tmp_path) == 8767
    (tmp_path / "port.txt").write_text("garbage", encoding="utf-8")
    assert desktop.read_saved_port(tmp_path) is None
    (tmp_path / "port.txt").write_text("80", encoding="utf-8")
    assert desktop.read_saved_port(tmp_path) is None


def test_wait_for_running_uses_saved_port(monkeypatch, tmp_path):
    desktop.save_port(tmp_path, 8790)
    monkeypatch.setattr(desktop, "is_ours", lambda p, timeout=1.5: p == 8790)
    assert desktop.wait_for_running(tmp_path, timeout=1) == "http://127.0.0.1:8790/"
    monkeypatch.setattr(desktop, "is_ours", lambda p, timeout=1.5: False)
    monkeypatch.setattr(desktop.time, "sleep", lambda _s: None)
    assert desktop.wait_for_running(tmp_path, timeout=0) is None


# --------------------------------------------------------------------------- single instance


def test_second_launch_opens_browser_and_never_builds_a_server(monkeypatch, _desktop_env):
    import uvicorn

    monkeypatch.setattr(desktop, "SingleInstance", lambda: FakeInstance(owned=False))
    monkeypatch.setattr(desktop, "wait_for_running", lambda data, timeout=60.0: "http://127.0.0.1:8767/")

    def no_server(*_a, **_k):
        raise AssertionError("a second copy must not start a server")

    monkeypatch.setattr(uvicorn, "Server", no_server)
    monkeypatch.setattr(desktop, "run_app", no_server)
    assert desktop.main([]) == 0
    assert _desktop_env["opened"] == ["http://127.0.0.1:8767/"]
    assert _desktop_env["boxes"] == []


def test_second_launch_explains_when_first_copy_never_answers(monkeypatch, _desktop_env):
    monkeypatch.setattr(desktop, "SingleInstance", lambda: FakeInstance(owned=False))
    monkeypatch.setattr(desktop, "wait_for_running", lambda data, timeout=60.0: None)
    assert desktop.main([]) == 0
    assert _desktop_env["opened"] == []
    assert "not answering" in _desktop_env["boxes"][0][1]


def test_single_instance_lock_on_windows():
    if sys.platform != "win32":
        pytest.skip("Windows mutex")
    name = f"Local\\HarvionyxTest-{id(object())}"
    first = desktop.SingleInstance(name)
    second = desktop.SingleInstance(name)
    try:
        assert first.owned and not second.owned  # the second launch sees the first copy
    finally:
        second.release()
        first.release()
    third = desktop.SingleInstance(name)
    assert third.owned  # once the first copy quits, the next launch is the main one again
    third.release()


# --------------------------------------------------------------------------- startup failures


def test_startup_failure_is_logged_and_shown(monkeypatch, _desktop_env):
    monkeypatch.setattr(desktop, "SingleInstance", lambda: FakeInstance(owned=True))

    def boom(*_a, **_k):
        raise RuntimeError("database is locked (test)")

    monkeypatch.setattr(desktop, "run_app", boom)
    assert desktop.main([]) == 1
    log_file = _desktop_env["data"] / "logs" / "harvionyx.log"
    for h in logging.getLogger().handlers:
        h.flush()
    text = log_file.read_text(encoding="utf-8")
    assert "database is locked (test)" in text and "Traceback" in text
    kind, message = _desktop_env["boxes"][-1]
    assert kind == "error" and "could not start" in message and str(log_file) in message


def test_port_bind_failure_becomes_startup_error(monkeypatch, _desktop_env):
    """uvicorn exits its thread when it cannot bind: that must be reported, not silently ignored."""
    monkeypatch.setenv("HARVIONYX_NO_TRAY", "1")
    monkeypatch.setenv("HARVIONYX_NO_BROWSER", "1")
    monkeypatch.setenv("WEB_DIR", str(_desktop_env["data"]))
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((desktop.HOST, 0))
        s.listen()
        busy = s.getsockname()[1]
        monkeypatch.setattr(desktop, "choose_port", lambda preferred, saved=None: (busy, False))
        with pytest.raises(desktop.StartupError):
            desktop.run_app(_desktop_env["data"], _desktop_env["data"] / "logs" / "harvionyx.log")
    assert desktop.read_saved_port(_desktop_env["data"]) is None  # only saved once really started


def test_std_streams_are_never_none(monkeypatch):
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    desktop._ensure_std_streams()
    assert sys.stdout is not None and sys.stderr is not None
    desktop.say("printing in a windowed EXE must not crash")
    sys.stdout.close()
    sys.stderr.close()


# --------------------------------------------------------------------------- self-install


def test_self_install_skipped_when_not_frozen_or_opted_out(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert desktop.should_self_install() is False

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(desktop, "IS_WINDOWS", True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Downloads" / desktop.EXE_NAME))
    assert desktop.should_self_install() is True

    monkeypatch.setenv("HARVIONYX_NO_INSTALL", "1")
    assert desktop.should_self_install() is False

    monkeypatch.delenv("HARVIONYX_NO_INSTALL")
    monkeypatch.setattr(sys, "executable", str(desktop.install_dir() / desktop.EXE_NAME))
    assert desktop.should_self_install() is False  # already running the installed copy


def test_self_install_copies_once_and_falls_back_on_error(monkeypatch, tmp_path):
    src = tmp_path / "Downloads" / desktop.EXE_NAME
    src.parent.mkdir()
    src.write_bytes(b"MZ new build")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(desktop, "running_exe", lambda: src)
    shortcuts: list[bool] = []
    monkeypatch.setattr(desktop, "create_shortcuts", lambda target, desktop: shortcuts.append(desktop) or True)

    target = desktop.self_install()
    assert target == desktop.install_dir() / desktop.EXE_NAME
    assert target.read_bytes() == b"MZ new build"
    assert shortcuts == [True]  # desktop shortcut on first install only

    assert desktop.self_install() == target
    assert shortcuts == [True, False]

    monkeypatch.setattr(desktop, "running_exe", lambda: tmp_path / "missing.exe")
    (target).unlink()
    assert desktop.self_install() is None  # any failure: just run in place


def test_frozen_launch_installs_then_hands_over(monkeypatch, tmp_path, _desktop_env):
    instance = FakeInstance(owned=True)
    monkeypatch.setattr(desktop, "SingleInstance", lambda: instance)
    monkeypatch.setattr(desktop, "should_self_install", lambda: True)
    installed = tmp_path / "Programs" / desktop.EXE_NAME
    monkeypatch.setattr(desktop, "self_install", lambda: installed)
    launched: list[Path] = []
    monkeypatch.setattr(desktop, "launch_detached", launched.append)
    monkeypatch.setattr(desktop, "run_app", lambda *_a: pytest.fail("must not run in place"))
    assert desktop.main([]) == 0
    assert launched == [installed] and instance.released


def test_new_version_offers_to_close_the_running_copy(monkeypatch, tmp_path, _desktop_env):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    target = desktop.install_dir() / desktop.EXE_NAME
    target.parent.mkdir(parents=True)
    target.write_bytes(b"old")
    new = tmp_path / "new.exe"
    new.write_bytes(b"new")
    monkeypatch.setattr(desktop, "running_exe", lambda: new)
    monkeypatch.setattr(desktop, "should_self_install", lambda: True)
    asked: list[bool] = []
    monkeypatch.setattr(desktop, "request_quit", lambda data: asked.append(True) or True)
    instance = FakeInstance(owned=False)
    assert desktop.handle_second_launch(instance, _desktop_env["data"]) is False  # it did not close in time
    assert asked == [True] and instance.waited
    assert "did not close" in _desktop_env["boxes"][-1][1]


def test_control_endpoint_needs_the_secret():
    calls: list[bool] = []

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    app = desktop.ControlMiddleware(inner, "s3cret-token", lambda: calls.append(True))

    def call(path: str, method: str, token: str | None) -> int:
        headers = [(b"x-harvionyx-control", token.encode())] if token else []
        sent: list[dict] = []

        async def send(msg):
            sent.append(msg)

        async def receive():
            return {"type": "http.request", "body": b""}

        asyncio.run(app({"type": "http", "path": path, "method": method, "headers": headers}, receive, send))
        return sent[0]["status"]

    assert call(desktop.CONTROL_PATH, "POST", "wrong") == 403
    assert call(desktop.CONTROL_PATH, "GET", "s3cret-token") == 403
    assert call(desktop.CONTROL_PATH, "POST", None) == 403
    assert calls == []
    assert call(desktop.CONTROL_PATH, "POST", "s3cret-token") == 200
    assert calls == [True]
    assert call("/health", "GET", None) == 204  # everything else passes through


# --------------------------------------------------------------------------- logging


def _capture(logger_name: str = "httpx") -> tuple[logging.Logger, io.StringIO, logging.Handler]:
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    handler.setFormatter(logging.Formatter(logsetup.FORMAT))
    handler.addFilter(logsetup.RedactSecretsFilter())
    handler.addFilter(logsetup.DropConnectionResetFilter())
    logger = logging.getLogger(logger_name)
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    return logger, buf, handler


def test_log_redaction_filter():
    logger, buf, handler = _capture("test.redaction")
    try:
        logger.info('HTTP Request: %s %s "%s"', "GET",
                    "https://www.googleapis.com/youtube/v3/search?part=snippet&key=AIzaFAKEKEY123&q=x", "200 OK")
        logger.info("graph https://graph.facebook.com/v23.0/me?access_token=EAAFAKE&fields=id token=abc")
        logger.info("Authorization: Bearer sk-fake-123.456")
        try:
            raise ValueError("Client error for url 'https://x.test/a?api_key=SECRET999'")
        except ValueError:
            logger.exception("request failed")
    finally:
        logger.removeHandler(handler)
    out = buf.getvalue()
    for secret in ("AIzaFAKEKEY123", "EAAFAKE", "sk-fake-123.456", "SECRET999", "=abc"):
        assert secret not in out, secret
    assert "key=***&q=x" in out and "access_token=***" in out and "Bearer ***" in out
    assert "part=snippet" in out  # ordinary parameters stay readable


def test_noisy_loggers_quiet_and_connection_resets_dropped(tmp_path):
    path = logsetup.configure_file_logging(tmp_path / "logs")
    assert path == tmp_path / "logs" / "harvionyx.log"
    assert logsetup.configure_file_logging(tmp_path / "logs") == path  # idempotent
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
    assert logging.getLogger("apscheduler").getEffectiveLevel() >= logging.WARNING
    logger, buf, handler = _capture("asyncio")
    try:
        try:
            raise ConnectionResetError(10054, "An existing connection was forcibly closed")
        except ConnectionResetError:
            logger.exception("Exception in callback")
        logger.error("a real asyncio problem")
    finally:
        logger.removeHandler(handler)
    assert "forcibly closed" not in buf.getvalue() and "a real asyncio problem" in buf.getvalue()


# --------------------------------------------------------------------------- tray and reset code


def test_tray_menu_items():
    noop = lambda: None  # noqa: E731
    actions = tray.TrayActions(open_app=noop, reset_code=noop, open_data=noop, open_log=noop, quit=noop)
    labels = [label for label, _fn, _default in tray.menu_items(actions)]
    assert labels == [tray.OPEN, tray.RESET_CODE, tray.OPEN_DATA, tray.OPEN_LOG, tray.QUIT]
    assert [d for _l, _f, d in tray.menu_items(actions)] == [True, False, False, False, False]

    state = {"on": False}
    actions.startup_enabled = lambda: state["on"]
    actions.set_startup = lambda v: state.update(on=v)
    items = {label: fn for label, fn, _d in tray.menu_items(actions)}
    assert list(items)[-2:] == [tray.START_WITH_WINDOWS, tray.QUIT]
    items[tray.START_WITH_WINDOWS]()
    assert state["on"] is True
    items[tray.START_WITH_WINDOWS]()
    assert state["on"] is False


def test_tray_image_falls_back_without_icon(tmp_path):
    pytest.importorskip("PIL")
    assert tray.load_image(tmp_path / "missing.ico").size == (64, 64)
    assert tray.load_image(desktop.icon_path()).size[0] >= 16


def test_reset_code_from_tray(monkeypatch, _desktop_env):
    from app.services import recovery

    monkeypatch.setattr(recovery, "issue_reset_code", lambda: "K7Q4-M2XD")
    assert desktop.show_reset_code() is True
    kind, text = _desktop_env["boxes"][-1]
    assert kind == "info" and "K7Q4-M2XD" in text and "Forgot password?" in text and "30 minutes" in text


def test_reset_code_never_reaches_the_log(monkeypatch, caplog, _desktop_env):
    from app.services import recovery

    monkeypatch.setattr(recovery, "issue_reset_code", lambda: "K7Q4-M2XD")
    monkeypatch.setattr(desktop, "message_box", _REAL_MESSAGE_BOX)
    monkeypatch.setattr(desktop, "IS_WINDOWS", False)  # no real dialog in tests
    with caplog.at_level(logging.INFO, logger="harvionyx.desktop"):
        desktop.show_reset_code()
        desktop.message_box("ordinary text", kind="error")
    assert "K7Q4" not in caplog.text and "M2XD" not in caplog.text
    assert "ordinary text" in caplog.text  # other messages are still logged for support


def test_reset_code_cli_flag(monkeypatch, _desktop_env):
    from app.services import recovery

    monkeypatch.setattr(recovery, "issue_reset_code", lambda: "ABCD-EFGH")
    monkeypatch.setattr(desktop, "SingleInstance", lambda: pytest.fail("no lock needed for --reset-code"))
    assert desktop.main(["--reset-code"]) == 0
    assert "ABCD-EFGH" in _desktop_env["boxes"][-1][1]


def test_reset_code_failure_is_explained(monkeypatch, _desktop_env):
    from app.services import recovery

    def broken():
        raise OSError("disk full")

    monkeypatch.setattr(recovery, "issue_reset_code", broken)
    assert desktop.show_reset_code() is False
    assert _desktop_env["boxes"][-1][0] == "error"


def test_web_dir_from_source():
    assert desktop.web_dir() == config.REPO_DIR / "frontend" / "out"


def test_old_unpack_folders_only_ours_are_removed(monkeypatch, tmp_path):
    import os

    monkeypatch.setattr(desktop.tempfile, "gettempdir", lambda: str(tmp_path))
    ours, other, fresh = tmp_path / "_MEI111", tmp_path / "_MEI222", tmp_path / "_MEI333"
    for folder in (ours, other, fresh):
        folder.mkdir()
    (ours / "harvionyx.marker").write_text("1", encoding="utf-8")
    (fresh / "harvionyx.marker").write_text("1", encoding="utf-8")
    old = desktop.time.time() - 3 * 86400
    os.utime(ours, (old, old))
    os.utime(other, (old, old))
    assert desktop.cleanup_old_unpack_folders() == 1
    assert not ours.exists() and other.exists() and fresh.exists()
