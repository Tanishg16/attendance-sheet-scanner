$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$VenvPython = Join-Path $BackendDir "venv\Scripts\python.exe"

Write-Host "==> 1/4 Preparing Python virtual environment and PyInstaller..." -ForegroundColor Cyan
if (-not (Test-Path $VenvPython)) {
    python -m venv (Join-Path $BackendDir "venv")
}
& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -r (Join-Path $BackendDir "requirements.txt") pyinstaller

Write-Host "==> 2/4 Building standalone RapidOCR/FastAPI sidecar..." -ForegroundColor Cyan
Push-Location $BackendDir
try {
    & $VenvPython build_sidecar.py
} finally {
    Pop-Location
}

Write-Host "==> 3/4 Installing frontend dependencies..." -ForegroundColor Cyan
Push-Location $FrontendDir
try {
    npm ci
} finally {
    Pop-Location
}

Write-Host "==> 4/4 Building Tauri Windows desktop installer (.exe)..." -ForegroundColor Cyan
Push-Location $RepoRoot
try {
    npx --yes @tauri-apps/cli@2 build --target x86_64-pc-windows-msvc
} finally {
    Pop-Location
}

Write-Host "`nDone! Look for the NSIS installer under:" -ForegroundColor Green
Write-Host "  $RepoRoot\src-tauri\target\x86_64-pc-windows-msvc\release\bundle\nsis\" -ForegroundColor Green
