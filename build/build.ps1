# Builds dist\PDF Toolkit\PDF Toolkit.exe, then the installer if Inno Setup is installed.
# Usage (from the project folder):  powershell -ExecutionPolicy Bypass -File build\build.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"

# keep temporary build files on this drive, not on C:
$env:TEMP = Join-Path $root ".cache\tmp"; $env:TMP = $env:TEMP
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
$env:PYINSTALLER_CONFIG_DIR = Join-Path $root ".cache\pyinstaller-config"

& $py (Join-Path $root "assets\make_icon.py")
& $py -m PyInstaller (Join-Path $root "build\pdftoolkit.spec") --noconfirm --clean `
    --distpath (Join-Path $root "dist") --workpath (Join-Path $root ".cache\pyinstaller")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
Write-Host "App folder: $root\dist\PDF Toolkit"

$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "D:\Apps\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($iscc) {
    & $iscc (Join-Path $root "build\installer.iss")
    Write-Host "Installer: $root\dist\PDF-Toolkit-Setup.exe"
} else {
    Write-Host "Inno Setup not found - skipped the installer. The app folder above works on its own."
}
