# PyInstaller spec for the desktop EXE. Build with scripts/build_exe.ps1 (it builds the UI first).
# Output: backend/dist/Harvionyx Marketing Assistant.exe (one file, windowed, with a tray icon).
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

HERE = Path(SPECPATH)
REPO = HERE.parent
WEB = REPO / "frontend" / "out"
ICON = REPO / "frontend" / "public" / "harvionyx.ico"
BUILD = HERE / "build"

if not (WEB / "index.html").is_file():
    raise SystemExit("frontend/out is missing. Run scripts/build_exe.ps1, or build the UI with NEXT_PUBLIC_API_URL=/ first.")
if not ICON.is_file():
    raise SystemExit("frontend/public/harvionyx.ico is missing. Run: backend\\.venv\\Scripts\\python scripts\\make_icon.py")

# Name and version come from backend/app/version.py (the single source).
_src = (HERE / "app" / "version.py").read_text(encoding="utf-8")
VERSION = re.search(r'__version__\s*=\s*"([^"]+)"', _src).group(1)
APP_NAME = re.search(r'APP_NAME\s*=\s*"([^"]+)"', _src).group(1)
_nums = tuple((int(n) for n in re.findall(r"\d+", VERSION)[:4]))
_nums = _nums + (0,) * (4 - len(_nums))

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=_nums, prodvers=_nums, mask=0x3F, flags=0x0, OS=0x40004, fileType=0x1,
                      subtype=0x0, date=(0, 0)),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("CompanyName", "Harvionyx"),
            StringStruct("FileDescription", APP_NAME),
            StringStruct("FileVersion", VERSION),
            StringStruct("InternalName", APP_NAME),
            StringStruct("OriginalFilename", f"{APP_NAME}.exe"),
            StringStruct("ProductName", APP_NAME),
            StringStruct("ProductVersion", VERSION),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

# Marks our own %TEMP%\_MEIxxxx unpack folders, so desktop.py only ever cleans up its own leftovers.
BUILD.mkdir(exist_ok=True)
MARKER = BUILD / "harvionyx.marker"
MARKER.write_text(VERSION, encoding="utf-8")

datas = [(str(WEB), "web"), (str(REPO / ".env.example"), "."), (str(ICON), "."), (str(MARKER), ".")]
binaries = []
hiddenimports = collect_submodules("app") + collect_submodules("uvicorn") + ["pystray._win32"]
# The app window: pywebview on Edge WebView2 through WinForms (pythonnet). Its own hook adds the DLLs.
hiddenimports += ["webview.platforms.winforms", "webview.platforms.edgechromium", "clr"]
# APScheduler finds its "interval" trigger through package metadata (entry points).
for pkg in ("apscheduler", "feedparser"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    [str(HERE / "desktop.py")],
    pathex=[str(HERE)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["fastembed", "onnxruntime", "pytest", "respx", "tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=APP_NAME,
    console=False,  # no black window: the app lives in the tray (Quit is there); logs go to <data>\logs
    upx=False,
    icon=str(ICON),
    version=version_info,
)
