"""Desktop launcher: one process that serves the API and the built UI in the app's own window, with a
tray icon.

Run from source:   python desktop.py            (needs frontend/out, see scripts/build_exe.ps1)
Packaged EXE:      Harvionyx Marketing Assistant.exe

What a double-click does:
1. Only one copy runs (a named Windows mutex). A second double-click brings the open window to the
   front.
2. The packaged EXE installs itself into %LOCALAPPDATA%\\Programs\\Harvionyx Marketing Assistant, adds
   Start-menu and desktop shortcuts, starts the installed copy and exits (HARVIONYX_NO_INSTALL=1 skips).
3. The server starts on http://127.0.0.1:8765 (or the port saved last time) and the app opens in its own
   window (Edge WebView2, app/window.py; the browser is the fallback). Closing the window keeps the app
   running next to the clock. The tray icon offers Open / Get password reset code / Open data folder /
   Start with Windows / Quit.

Data (database, .env, secret key, logs) lives in %LOCALAPPDATA%\\Harvionyx Marketing Assistant when
packaged, or in the folder named by HARVIONYX_HOME. Other switches: HARVIONYX_NO_BROWSER=1 (open no window
or browser at all), HARVIONYX_NO_WINDOW=1 (use the browser instead of the app window), PORT=<n>,
HARVIONYX_NO_TRAY=1. ``--reset-code`` shows a one-time password reset code and exits.
"""

from __future__ import annotations

import filecmp
import hmac
import json
import logging
import os
import secrets
import shutil
import socket
import subprocess  # nosec B404 - fixed commands only (PowerShell shortcut helper, starting our own EXE)
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from app.version import APP_NAME, __version__  # tiny module: no heavy imports before the mutex
from app.window import AppWindow, WindowUnavailable  # stdlib only; pywebview loads when the window opens

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
FALLBACK_PORTS = tuple(range(8766, 8771))
MUTEX_NAME = "Local\\HarvionyxMarketingAssistant"
EXE_NAME = f"{APP_NAME}.exe"
CONTROL_PATH = "/__harvionyx/quit"
SHOW_PATH = "/__harvionyx/show"
CONTROL_HEADER = "x-harvionyx-control"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
IS_WINDOWS = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200

log = logging.getLogger("harvionyx.desktop")


class StartupError(RuntimeError):
    """The server did not come up."""


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _ensure_std_streams() -> None:
    """A windowed EXE has no console: sys.stdout/stderr are None, and any print() would crash."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115


def say(message: str) -> None:
    log.info(message)
    try:
        print(message)
    except (OSError, ValueError, AttributeError):
        pass


# --------------------------------------------------------------------------- Windows helpers


MB_OK, MB_YESNO = 0x0, 0x4
MB_ICONERROR, MB_ICONQUESTION, MB_ICONINFO = 0x10, 0x20, 0x40
MB_SETFOREGROUND, MB_TOPMOST = 0x10000, 0x40000
IDOK, IDYES = 1, 6


def message_box(text: str, title: str = APP_NAME, kind: str = "info", secret: bool = False) -> bool:
    """Windows message box. kind: info | error | question (Yes/No). Returns True for OK/Yes.
    ``secret`` keeps the text out of the log file (e.g. a password reset code)."""
    log.info("Message to the owner (%s): %s", kind, f"[{title}, not logged]" if secret else text.replace("\n", " "))
    if not IS_WINDOWS:
        return False
    import ctypes

    flags = {"info": MB_OK | MB_ICONINFO, "error": MB_OK | MB_ICONERROR,
             "question": MB_YESNO | MB_ICONQUESTION}[kind]
    try:
        result = ctypes.windll.user32.MessageBoxW(None, text, title, flags | MB_SETFOREGROUND | MB_TOPMOST)
    except (AttributeError, OSError):
        return False
    return result in (IDOK, IDYES) if kind != "question" else result == IDYES


class SingleInstance:
    """Named mutex. ``owned`` is False when another copy already runs; wait() takes over once it quits."""

    ERROR_ALREADY_EXISTS = 183
    WAIT_OBJECT_0, WAIT_ABANDONED = 0x0, 0x80

    def __init__(self, name: str = MUTEX_NAME) -> None:
        self.handle = None
        self.owned = True
        if not IS_WINDOWS:
            return
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
        k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        k32.WaitForSingleObject.restype = wintypes.DWORD
        k32.ReleaseMutex.argtypes = k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        self._k32 = k32
        self.handle = k32.CreateMutexW(None, True, name)
        if not self.handle:  # cannot tell: run anyway rather than refuse to start
            log.warning("Could not create the single-instance lock (error %s)", ctypes.get_last_error())
            return
        self.owned = ctypes.get_last_error() != self.ERROR_ALREADY_EXISTS

    def wait(self, timeout_ms: int) -> bool:
        """Wait for the other copy to exit, then own the lock."""
        if self.owned or not self.handle:
            self.owned = True
            return True
        result = self._k32.WaitForSingleObject(self.handle, timeout_ms)
        self.owned = result in (self.WAIT_OBJECT_0, self.WAIT_ABANDONED)
        return self.owned

    def release(self) -> None:
        if self.handle:
            if self.owned:
                self._k32.ReleaseMutex(self.handle)
            self._k32.CloseHandle(self.handle)
        self.handle, self.owned = None, False


def open_path(path: Path) -> None:
    try:
        if IS_WINDOWS:
            os.startfile(str(path))  # noqa: S606  # nosec B606 - our own data folder / log file
        else:
            webbrowser.open(path.as_uri())
    except OSError:
        log.exception("Could not open %s", path)


def startup_enabled() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, APP_NAME)
    except OSError:
        return False
    return Path(str(value).strip('"')).resolve() == Path(sys.executable).resolve()


def set_startup(enabled: bool) -> None:
    """Start with Windows: a per-user Run entry (no admin rights needed)."""
    import winreg

    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if enabled:
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, f'"{Path(sys.executable).resolve()}"')
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
    except OSError:
        log.exception("Could not change 'Start with Windows'")
        message_box("Harvionyx could not change the 'Start with Windows' setting.", kind="error")


# --------------------------------------------------------------------------- folders and files


def bundle_dir() -> Path:
    """Folder holding bundled read-only files (PyInstaller's _MEIPASS, or the repo when run from source)."""
    meipass = getattr(sys, "_MEIPASS", None)
    return Path(meipass) if meipass else Path(__file__).resolve().parent.parent


def web_dir() -> Path:
    base = bundle_dir()
    return base / "web" if getattr(sys, "_MEIPASS", None) else base / "frontend" / "out"


def icon_path() -> Path:
    base = bundle_dir()
    return base / "harvionyx.ico" if getattr(sys, "_MEIPASS", None) else base / "frontend" / "public" / "harvionyx.ico"


def data_folder() -> Path:
    from app.config import DATA_DIR

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR


def setup_logging(data: Path) -> Path:
    from app.logsetup import configure_file_logging

    return configure_file_logging(data / "logs")


def ensure_secret(data: Path) -> None:
    """Desktop users never set SECRET_KEY by hand: create one on first run and keep it."""
    if os.environ.get("SECRET_KEY", "").strip():
        return
    from app.config import DEFAULT_SECRET, get_settings

    if get_settings().secret_key != DEFAULT_SECRET:  # set in a .env file
        return
    path = data / "secret.key"
    if not path.is_file() or len(path.read_text(encoding="utf-8").strip()) < 32:
        path.write_text(secrets.token_urlsafe(48), encoding="utf-8")
    os.environ["SECRET_KEY"] = path.read_text(encoding="utf-8").strip()
    get_settings.cache_clear()


def prepare_environment() -> Path:
    """Data folder, secret, UI folder. Must run before app.main is imported."""
    from app.config import get_settings

    data = data_folder()
    example = bundle_dir() / ".env.example"
    if example.is_file():  # reference only, so refresh it on every start
        try:
            shutil.copyfile(example, data / ".env.example")
        except OSError:
            log.warning("Could not refresh .env.example in %s", data)
    os.environ.setdefault("WEB_DIR", str(web_dir()))
    get_settings.cache_clear()
    ensure_secret(data)
    return data


def cleanup_old_unpack_folders(max_age_s: float = 86400) -> int:
    """A one-file EXE unpacks into %TEMP%\\_MEIxxxx and removes it on a clean exit. If Windows killed it
    instead, the folder stays. Remove our own leftovers (they hold harvionyx.marker), never other apps'."""
    current = getattr(sys, "_MEIPASS", None)
    removed = 0
    try:
        for folder in Path(tempfile.gettempdir()).glob("_MEI*"):
            if current and folder.resolve() == Path(current).resolve():
                continue
            if not (folder / "harvionyx.marker").is_file():
                continue
            if time.time() - folder.stat().st_mtime < max_age_s:
                continue
            shutil.rmtree(folder, ignore_errors=True)
            removed += 1
    except OSError:
        pass
    return removed


# --------------------------------------------------------------------------- ports


def is_ours(port: int, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/health", timeout=timeout) as r:  # nosec B310
            return json.load(r).get("app") == "harvionyx"
    except (OSError, ValueError):
        return False


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((HOST, port))
        except OSError:
            return False
    return True


def read_saved_port(data: Path) -> int | None:
    try:
        port = int((data / "port.txt").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    return port if 1024 <= port <= 65535 else None


def save_port(data: Path, port: int) -> None:
    try:
        (data / "port.txt").write_text(str(port), encoding="utf-8")
    except OSError:
        log.warning("Could not save the port number in %s", data)


def choose_port(preferred: int, saved: int | None = None) -> tuple[int, bool]:
    """(port, already_running). Tries the port used last time first, so the address (and with it the
    login, which the browser keeps per address) stays the same; then 8765, then 8766-8770."""
    candidates = []
    for p in (saved, preferred, *FALLBACK_PORTS):
        if p and p not in candidates:
            candidates.append(p)
    for p in candidates:
        if port_free(p):
            return p, False
        if is_ours(p):  # e.g. an older version without the single-instance lock
            return p, True
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((HOST, 0))
        return s.getsockname()[1], False


def wait_for_running(data: Path, timeout: float = 60.0) -> str | None:
    """Second launch: wait until the first copy answers, return its address."""
    deadline = time.monotonic() + timeout
    while True:
        for port in dict.fromkeys(p for p in (read_saved_port(data), DEFAULT_PORT) if p):
            if is_ours(port, timeout=1.0):
                return f"http://{HOST}:{port}/"
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.5)


# --------------------------------------------------------------------------- quit from another copy


def write_control_token(data: Path) -> str:
    token = secrets.token_urlsafe(32)
    (data / "control.token").write_text(token, encoding="utf-8")
    return token


def request_quit(data: Path) -> bool:
    """Ask the running copy to quit (used when installing a new version over a running one)."""
    return _control(data, CONTROL_PATH)


def request_show(data: Path) -> bool:
    """Ask the running copy to bring its window to the front. False when it has no window."""
    return _control(data, SHOW_PATH)


def _control(data: Path, path: str) -> bool:
    try:
        token = (data / "control.token").read_text(encoding="utf-8").strip()
    except OSError:
        return False
    for port in dict.fromkeys(p for p in (read_saved_port(data), DEFAULT_PORT) if p):
        req = urllib.request.Request(f"http://{HOST}:{port}{path}", method="POST",  # noqa: S310
                                     headers={CONTROL_HEADER: token})
        try:
            with urllib.request.urlopen(req, timeout=3) as r:  # noqa: S310  # nosec B310 - fixed local address
                if r.status == 200:
                    return True
        except OSError:
            continue
    return False


class ControlMiddleware:
    """POST /__harvionyx/quit (stop the app) and /__harvionyx/show (bring the window to the front), each
    with the secret from <data>/control.token. Only programs on this PC that can read the data folder
    know the secret; web pages cannot. ``on_show`` returns False when there is no window to show."""

    def __init__(self, app, token: str, on_quit, on_show=None) -> None:
        self.app, self.token, self.on_quit, self.on_show = app, token, on_quit, on_show

    async def __call__(self, scope, receive, send):
        path = scope.get("path")
        if scope["type"] == "http" and path in (CONTROL_PATH, SHOW_PATH):
            given = dict(scope.get("headers") or []).get(CONTROL_HEADER.encode(), b"").decode("latin-1")
            ok = scope.get("method") == "POST" and bool(given) and hmac.compare_digest(given, self.token)
            status, body = (200, b"ok") if ok else (403, b"forbidden")
            if ok and path == SHOW_PATH and not (self.on_show and self.on_show()):
                status, body = 404, b"no window"
            await send({"type": "http.response.start", "status": status,
                        "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": body})
            if ok and path == CONTROL_PATH:
                self.on_quit()
            return
        await self.app(scope, receive, send)


# --------------------------------------------------------------------------- self-install


def install_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Programs" / APP_NAME


def running_exe() -> Path:
    return Path(sys.executable).resolve()


def should_self_install() -> bool:
    if not (frozen() and IS_WINDOWS) or _flag("HARVIONYX_NO_INSTALL"):
        return False
    here = os.path.normcase(str(running_exe().parent))
    return here != os.path.normcase(str(install_dir().resolve()))


def same_contents(a: Path, b: Path) -> bool:
    try:
        return a.is_file() and b.is_file() and filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def _powershell(script: str, env: dict[str, str]) -> bool:
    system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    exe = system_root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    try:
        result = subprocess.run(  # noqa: S603  # nosec B603 - fixed script, values passed as env vars
            [str(exe), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            env={**os.environ, **env}, capture_output=True, timeout=60, creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        log.exception("PowerShell could not run")
        return False
    if result.returncode:
        log.warning("PowerShell failed: %s", result.stderr.decode(errors="replace")[:500])
    return result.returncode == 0


_SHORTCUT_PS = r"""
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
$targets = @([IO.Path]::Combine([Environment]::GetFolderPath('Programs'), $env:HX_NAME + '.lnk'))
if ($env:HX_DESKTOP -eq '1') {
  $targets += [IO.Path]::Combine([Environment]::GetFolderPath('Desktop'), $env:HX_NAME + '.lnk')
}
foreach ($lnk in $targets) {
  $s = $shell.CreateShortcut($lnk)
  $s.TargetPath = $env:HX_EXE
  $s.WorkingDirectory = $env:HX_DIR
  $s.IconLocation = $env:HX_EXE + ',0'
  $s.Description = 'Open ' + $env:HX_NAME
  $s.Save()
}
"""


def _url_shortcut(folder: Path, target: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{APP_NAME}.url").write_text(
        f"[InternetShortcut]\nURL={target.as_uri()}\nIconFile={target}\nIconIndex=0\n", encoding="utf-8")


def create_shortcuts(target: Path, desktop: bool) -> bool:
    """Start-menu shortcut (always) and desktop shortcut (first install only, so a deleted one stays deleted)."""
    env = {"HX_EXE": str(target), "HX_DIR": str(target.parent), "HX_NAME": APP_NAME,
           "HX_DESKTOP": "1" if desktop else "0"}
    if _powershell(_SHORTCUT_PS, env):
        return True
    try:  # fallback: internet shortcuts work without PowerShell
        appdata = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        _url_shortcut(appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs", target)
        if desktop:
            _url_shortcut(Path.home() / "Desktop", target)
        return True
    except OSError:
        log.exception("Could not create shortcuts")
        return False


def _replace_with_retry(src: Path, dst: Path, seconds: float = 5.0) -> None:
    deadline = time.monotonic() + seconds
    while True:
        try:
            os.replace(src, dst)
            return
        except PermissionError:  # the old copy is still closing
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.3)


def self_install() -> Path | None:
    """Copy this EXE to the Programs folder and add shortcuts. Returns the installed EXE, or None to run
    in place (any failure). Data is not touched: it lives in the separate data folder."""
    try:
        source, target = running_exe(), install_dir() / EXE_NAME
        first_install = not target.exists()
        target.parent.mkdir(parents=True, exist_ok=True)
        if not same_contents(source, target):
            temp = target.with_name(target.name + ".new")
            shutil.copy2(source, temp)
            _replace_with_retry(temp, target)
            log.info("Installed version %s to %s", __version__, target)
        create_shortcuts(target, desktop=first_install)
        return target
    except Exception:
        log.exception("Self-install failed; running from %s instead", sys.executable)
        return None


def launch_detached(exe: Path) -> None:
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}  # a fresh, independent PyInstaller app
    subprocess.Popen(  # noqa: S603  # nosec B603 - our own installed EXE
        [str(exe)], cwd=str(exe.parent), env=env, close_fds=True,
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP if IS_WINDOWS else 0,
    )


# --------------------------------------------------------------------------- owner-facing actions


def open_browser(url: str) -> None:
    if not _flag("HARVIONYX_NO_BROWSER"):
        webbrowser.open(url)


RESET_CODE_HOWTO = ("On the login page click 'Forgot password?' and enter this code. "
                    "It works once, for 30 minutes.")


def show_reset_code() -> bool:
    try:
        from app.services.recovery import issue_reset_code

        code = issue_reset_code()
    except Exception:
        log.exception("Could not create a password reset code")
        message_box("Harvionyx could not create a reset code. Details were saved in the log file "
                    "(tray icon > Open log file).", kind="error")
        return False
    log.info("A password reset code was issued from this PC")
    message_box(f"Your password reset code:\n\n        {code}\n\n{RESET_CODE_HOWTO}", title="Password reset code",
                secret=True)
    return True


def report_startup_failure(log_path: Path | None) -> None:
    where = f"Details were saved to:\n{log_path}" if log_path else "No log file could be written."
    message_box(f"Harvionyx could not start.\n\n{where}\n\nWait a minute and open it again. If it keeps "
                "happening, send that file to the person who set up the app for you.", kind="error")


def handle_second_launch(instance: SingleInstance, data: Path) -> bool:
    """Another copy holds the lock. Returns True when it closed and this copy should start instead."""
    target = install_dir() / EXE_NAME
    if should_self_install() and target.is_file() and not same_contents(running_exe(), target):
        if not message_box("Harvionyx is already running.\n\nClose it and install this version? "
                           "Your data is kept.", kind="question"):
            return False
        request_quit(data)
        if instance.wait(30_000):
            return True
        message_box("Harvionyx did not close. Right-click its icon next to the clock (you may need to click "
                    "the ^ arrow first), click Quit, then open this file again.", kind="error")
        return False
    url = wait_for_running(data)
    if url:
        if not request_show(data):  # no app window (browser mode): open a browser tab instead
            open_browser(url)
        return False
    message_box("Harvionyx is already open but is not answering yet. Wait a minute and try again. If it still "
                "does not open, right-click its icon next to the clock, click Quit, and start it again.",
                kind="error")
    return False


# --------------------------------------------------------------------------- run


def _tip_once(data: Path) -> bool:
    marker = data / ".tray-tip"
    try:
        if marker.read_text(encoding="utf-8").strip() == __version__:
            return False
    except OSError:
        pass
    try:
        marker.write_text(__version__, encoding="utf-8")
    except OSError:
        pass
    return True


def run_app(data: Path, log_path: Path) -> int:
    env_port = os.environ.get("PORT", "").strip()
    preferred = int(env_port) if env_port.isdigit() else DEFAULT_PORT
    saved = None if env_port else read_saved_port(data)
    port, running = choose_port(preferred, saved)
    url = f"http://{HOST}:{port}/"
    if running:
        say(f"Harvionyx Marketing Assistant is already running: {url}")
        if not request_show(data):
            open_browser(url)
        return 0
    if port not in (saved, preferred):
        say(f"Port {saved or preferred} is used by another program, so Harvionyx is using {port}.")
    if not Path(os.environ["WEB_DIR"], "index.html").is_file():
        log.warning("UI files not found in %s. Only the API will be available.", os.environ["WEB_DIR"])

    import uvicorn

    from app.main import app as api

    server: uvicorn.Server | None = None
    tray = None
    window = make_window(data)
    use_browser = threading.Event()  # set when the app window cannot open
    browser_lock = threading.Lock()
    browser_opened: list[bool] = []

    def request_exit() -> None:
        if server is not None:
            server.should_exit = True

    def open_browser_once() -> None:
        with browser_lock:
            if browser_opened:
                return
            browser_opened.append(True)
        open_browser(url)

    def show_window() -> bool:
        if window is None or use_browser.is_set() or not window.is_open:
            return False
        window.show()
        return True

    def open_app() -> None:  # tray click
        if not show_window():
            webbrowser.open(url)

    def quit_app() -> None:
        request_exit()
        if window is not None:
            window.close()
        if tray is not None:
            tray.stop()

    token = write_control_token(data)
    config = uvicorn.Config(ControlMiddleware(api, token, request_exit, show_window), host=HOST, port=port,
                            log_level="warning", log_config=None, access_log=False)
    server = uvicorn.Server(config)
    failure: list[BaseException] = []

    def serve() -> None:
        try:
            server.run()
        except BaseException as exc:  # SystemExit from a failed bind ends up here too
            failure.append(exc)
        finally:
            if window is not None:
                window.close()
            if tray is not None:
                tray.stop()

    def when_ready() -> None:
        while not server.started:
            if not thread.is_alive():
                return
            time.sleep(0.1)
        save_port(data, port)
        say(f"{APP_NAME} {__version__} is running at {url} (data: {data})")
        if window is not None and not use_browser.is_set():
            window.load(url)
        else:
            open_browser_once()
            if tray is not None and _tip_once(data):
                tray.notify("Harvionyx is running. Click this icon to open it, or right-click for more. "
                            "Add API keys in the app: Settings > API keys.", APP_NAME)

    thread = threading.Thread(target=serve, name="harvionyx-server")
    thread.start()
    threading.Thread(target=when_ready, name="harvionyx-ready", daemon=True).start()
    if frozen():
        threading.Thread(target=cleanup_old_unpack_folders, daemon=True).start()

    if not _flag("HARVIONYX_NO_TRAY"):
        tray = make_tray(data, log_path, open_app, quit_app)
    if window is not None:
        window.hide_on_close = tray is not None
        if tray is not None:
            window.on_first_hide = lambda: tray.notify(
                "Harvionyx is still running here, so idea searches keep going. Click this icon to open it "
                "again, or right-click it and choose Quit to close it.", APP_NAME)
    try:
        if window is not None:
            _run_with_window(window, tray, thread, request_exit, use_browser, open_browser_once, server)
        elif tray is not None:
            try:
                # Blocks until Quit, or until the server stops on its own (serve() stops the tray then;
                # the check covers a server that stopped before the tray was up).
                tray.run(on_ready=lambda: None if thread.is_alive() else tray.stop())
                request_exit()
            except Exception:  # keep serving without a tray icon
                log.exception("The tray icon stopped unexpectedly")
        thread.join()
    except KeyboardInterrupt:  # Ctrl+C when run from a terminal
        request_exit()
        thread.join()
    finally:
        if tray is not None:
            tray.stop()
    if not server.started:
        raise StartupError("The server stopped before it was ready") from (failure[0] if failure else None)
    say("Harvionyx stopped.")
    return 0


def _run_with_window(window, tray, thread, request_exit, use_browser, open_browser_once, server) -> None:
    """The window owns the main thread; the tray icon runs beside it. Returns when the app should stop."""
    if tray is not None:
        try:
            tray.run_detached(on_ready=lambda: None if thread.is_alive() else tray.stop())
        except Exception:
            log.exception("The tray icon could not start; closing the window will quit the app")
            window.hide_on_close = False
    try:
        window.run()  # blocks until the window is closed for good (Quit, or X without a tray icon)
    except WindowUnavailable as exc:
        log.warning("%s. Opening Harvionyx in the browser instead.", exc)
        use_browser.set()
        if server.started:
            open_browser_once()  # otherwise when_ready opens it
        return  # keep serving; Quit in the tray (or Ctrl+C) ends it, as in browser mode
    request_exit()


def make_window(data: Path):
    """The app's own window, or None when it should not open one (headless runs, or HARVIONYX_NO_WINDOW)."""
    if _flag("HARVIONYX_NO_BROWSER") or _flag("HARVIONYX_NO_WINDOW"):
        return None
    return AppWindow(APP_NAME, storage=data / "webview", icon=icon_path())


def make_tray(data: Path, log_path: Path, open_app, quit_app):
    try:
        from app.tray import Tray, TrayActions

        def in_thread(fn):
            return lambda: threading.Thread(target=fn, daemon=True).start()

        actions = TrayActions(
            open_app=open_app,
            reset_code=in_thread(show_reset_code),
            open_data=lambda: open_path(data),
            open_log=lambda: open_path(log_path if log_path.is_file() else log_path.parent),
            quit=quit_app,
            startup_enabled=startup_enabled if frozen() and IS_WINDOWS else None,
            set_startup=set_startup if frozen() and IS_WINDOWS else None,
        )
        return Tray(actions, f"{APP_NAME} {__version__}", icon_path())
    except Exception:
        log.exception("Tray icon unavailable; the app keeps running without it")
        return None


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    _ensure_std_streams()
    instance = None if "--reset-code" in argv else SingleInstance()  # first, before heavy imports
    log_path: Path | None = None
    try:
        data = data_folder()
        log_path = setup_logging(data)
        if instance is None:
            return 0 if show_reset_code() else 1
        if not instance.owned and not handle_second_launch(instance, data):
            return 0
        log.info("Starting %s %s from %s", APP_NAME, __version__, sys.executable)
        if should_self_install():
            installed = self_install()
            if installed is not None:
                instance.release()  # let the installed copy take the lock
                launch_detached(installed)
                return 0
        prepare_environment()
        return run_app(data, log_path)
    except KeyboardInterrupt:
        return 0
    except BaseException:
        log.exception("Harvionyx could not start")
        report_startup_failure(log_path)
        return 1
    finally:
        if instance is not None:
            instance.release()


if __name__ == "__main__":
    sys.exit(main())
