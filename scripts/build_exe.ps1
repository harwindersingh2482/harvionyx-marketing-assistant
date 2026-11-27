# Build the Windows desktop EXE: UI (static, same-origin) + API in one file, then test it.
# Run from the repo root in PowerShell:   .\scripts\build_exe.ps1
# Needs: Node 22+ (nodejs.org), Python 3.11+ with backend\.venv created (see README).
# Result: release\Harvionyx Marketing Assistant.exe
#
# Not "Stop": npm and PyInstaller print progress on stderr, which Windows PowerShell would treat
# as a failure. Each step checks $LASTEXITCODE (and the files it should produce) instead.
$ErrorActionPreference = "Continue"
$repo = Split-Path -Parent $PSScriptRoot
$appName = "Harvionyx Marketing Assistant"
$py = "$repo\backend\.venv\Scripts\python.exe"
$distExe = "$repo\backend\dist\$appName.exe"
$releaseDir = "$repo\release"
$releaseExe = "$releaseDir\$appName.exe"

function Fail($message) {
    Write-Host ""
    Write-Host "BUILD FAILED: $message" -ForegroundColor Red
    exit 1
}

# ---------------------------------------------------------------- 0. checks
Write-Host "0/5 Checking tools..."
foreach ($tool in "node", "npm", "npx") {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        Fail "$tool was not found. Install Node.js 22 or newer from https://nodejs.org, then open a new PowerShell window and run this again."
    }
}
if (-not (Test-Path $py)) {
    Fail "backend\.venv not found. Create it first: python -m venv backend\.venv; backend\.venv\Scripts\pip install -r backend\requirements-build.txt"
}
$running = Get-Process -Name $appName -ErrorAction SilentlyContinue
if ($running) {
    Fail "$appName is running. Right-click its icon next to the clock and click Quit, then run this again."
}
foreach ($exe in $distExe, $releaseExe) {
    if (Test-Path $exe) {
        try { [IO.File]::Open($exe, 'Open', 'ReadWrite', 'None').Close() }
        catch { Fail "$exe is in use (is the app or a folder preview using it?). Close it and run this again." }
    }
}

# ---------------------------------------------------------------- 1. UI
Write-Host "1/5 Building the UI..."
Push-Location "$repo\frontend"
try {
    $stamp = "node_modules\.package-lock.json"
    if (-not (Test-Path $stamp) -or ((Get-Item package-lock.json).LastWriteTime -gt (Get-Item $stamp).LastWriteTime)) {
        Write-Host "    Installing UI packages (npm ci)..."
        npm ci
        if ($LASTEXITCODE) { Fail "npm ci failed (see the messages above)." }
    }
    if (Test-Path out) { Remove-Item -Recurse -Force out }
    if (Test-Path out) { Fail "Could not delete frontend\out. Close any program using it and try again." }
    $env:NEXT_PUBLIC_API_URL = "/"   # "/" means: call the API on the same address as the page
    npx next build
    if ($LASTEXITCODE) { Fail "UI build failed (see the messages above)." }
    if (-not (Test-Path "out\index.html")) { Fail "UI build did not produce frontend\out\index.html." }
    $wrongApi = Select-String -Path "out\_next\static\chunks\*.js" -Pattern "127.0.0.1:8100", "localhost:8000" -SimpleMatch -List -ErrorAction SilentlyContinue
    if ($wrongApi) { Fail "The UI was built for a development server ($($wrongApi[0].Pattern)), not for the EXE." }
} finally {
    Remove-Item Env:NEXT_PUBLIC_API_URL -ErrorAction SilentlyContinue
    Pop-Location
}

# ---------------------------------------------------------------- 2. Python packages
Write-Host "2/5 Installing pinned Python packages into backend\.venv..."
& $py -m pip install --quiet --disable-pip-version-check -r "$repo\backend\requirements-build.txt"
if ($LASTEXITCODE) { Fail "pip install failed (see the messages above)." }

if (-not (Test-Path "$repo\frontend\public\harvionyx.ico")) {
    Write-Host "    No app icon yet: drawing frontend\public\harvionyx.ico from the app mark."
    & $py "$repo\scripts\make_icon.py"
    if ($LASTEXITCODE) { Fail "Could not create the app icon." }
}

# ---------------------------------------------------------------- 3. package
Write-Host "3/5 Packaging..."
Push-Location "$repo\backend"
try {
    & $py -m PyInstaller --noconfirm --clean harvionyx.spec
    if ($LASTEXITCODE) { Fail "PyInstaller failed (see the messages above)." }
} finally { Pop-Location }
if (-not (Test-Path $distExe)) { Fail "PyInstaller finished but $distExe is missing." }

# ---------------------------------------------------------------- 4. smoke test
Write-Host "4/5 Testing the EXE (starts it with a temporary data folder)..."
$home_ = Join-Path ([IO.Path]::GetTempPath()) ("harvionyx-smoke-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $home_ | Out-Null
$port = 8797
$saved = @{}
foreach ($name in "HARVIONYX_HOME", "HARVIONYX_NO_INSTALL", "HARVIONYX_NO_BROWSER", "HARVIONYX_NO_WINDOW", "HARVIONYX_NO_TRAY", "PORT") {
    $saved[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
}
$env:HARVIONYX_HOME = $home_
$env:HARVIONYX_NO_INSTALL = "1"
$env:HARVIONYX_NO_BROWSER = "1"
$env:HARVIONYX_NO_TRAY = "1"
$env:PORT = "$port"
$proc = $null
$problem = $null
try {
    $proc = Start-Process -FilePath $distExe -PassThru
    $ok = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 1
        if ($proc.HasExited) { break }
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:$port/health" -TimeoutSec 2
            if ($health.app -eq "harvionyx") { $ok = $true; break }
        } catch { }
    }
    if (-not $ok) {
        $problem = "The EXE did not answer on http://127.0.0.1:$port/health within 60 seconds."
    } else {
        $page = Invoke-WebRequest -Uri "http://127.0.0.1:$port/" -UseBasicParsing -TimeoutSec 5
        if ($page.StatusCode -ne 200 -or $page.Content -notmatch "<html") { $problem = "The EXE started but did not serve the UI." }
    }
    # Ask it to quit cleanly (so it removes its temporary files); force-stop only if it does not.
    $tokenFile = Join-Path $home_ "control.token"
    if ($proc -and -not $proc.HasExited -and (Test-Path $tokenFile)) {
        try {
            Invoke-WebRequest -Uri "http://127.0.0.1:$port/__harvionyx/quit" -Method Post -UseBasicParsing -TimeoutSec 5 `
                -Headers @{ "x-harvionyx-control" = (Get-Content $tokenFile -Raw).Trim() } | Out-Null
        } catch { }
        $null = $proc.WaitForExit(20000)
    }
} finally {
    if ($proc -and -not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
    foreach ($name in $saved.Keys) { [Environment]::SetEnvironmentVariable($name, $saved[$name], "Process") }
}
$log = Join-Path $home_ "logs\harvionyx.log"
if ($problem) {
    if (Test-Path $log) { Write-Host "---- last lines of the EXE log ----"; Get-Content $log -Tail 40 }
    Fail $problem
}
Start-Sleep -Milliseconds 500
Remove-Item -Recurse -Force $home_ -ErrorAction SilentlyContinue
Write-Host "    OK: /health and the UI answered."

# ---------------------------------------------------------------- 5. release folder
Write-Host "5/5 Copying to the release folder..."
New-Item -ItemType Directory -Force -Path $releaseDir | Out-Null
try { Copy-Item -Force $distExe $releaseExe -ErrorAction Stop }
catch { Fail "Could not copy the EXE to $releaseDir ($($_.Exception.Message))." }
$size = [math]::Round((Get-Item $releaseExe).Length / 1MB, 1)

Write-Host ""
Write-Host "Done. Hand over this file ($size MB):" -ForegroundColor Green
Write-Host "    $releaseExe"
Write-Host "Double-clicking it installs the app (Start menu + desktop shortcut) and opens it in its own window."
