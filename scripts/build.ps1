<#
.SYNOPSIS
  Builds dist\PowerPointVoiceController.exe (single file, windowed).

.DESCRIPTION
  Used both locally (via build_exe.bat) and by the GitHub release workflow.
  Expects the Python dependencies from requirements.txt to be installed and the
  Vosk model to be present (run scripts\download_model.ps1 first).
#>
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$AppName   = "PowerPointVoiceController"
$ModelName = "vosk-model-small-en-us-0.15"
$ModelDir  = "models\$ModelName"
$Script    = "src\power_point_voice_gui.py"

# Prefer the active interpreter ("python"), fall back to the Windows launcher.
$py = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } else { "py" }

Write-Host "[1/4] Checking Python..."
& $py --version
if ($LASTEXITCODE -ne 0) { throw "Python was not found." }

Write-Host "[2/4] Checking the Vosk model..."
foreach ($p in "assets\icon.ico", "assets\icon.png") {
    if (-not (Test-Path $p)) { throw "Missing $p. Run python scripts\make_icon.py." }
}
foreach ($p in "$ModelDir\am\final.mdl", "$ModelDir\conf\model.conf", "$ModelDir\graph") {
    if (-not (Test-Path $p)) {
        throw "Missing $p. Run scripts\download_model.ps1 first."
    }
}

# A virtual environment can fail to locate Tcl/Tk; point at the base install.
$base = (& $py -c "import sys; print(sys.base_prefix)").Trim()
if (Test-Path "$base\tcl\tcl8.6") {
    $env:TCL_LIBRARY = "$base\tcl\tcl8.6"
    $env:TK_LIBRARY  = "$base\tcl\tk8.6"
}

Write-Host "[3/4] Cleaning previous build..."
Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue
Remove-Item -Force "$AppName.spec" -ErrorAction SilentlyContinue

Write-Host "[4/4] Building the executable..."
& $py -m PyInstaller `
    --noconfirm --clean --onefile --windowed `
    --name $AppName `
    --icon assets\icon.ico `
    --collect-all vosk `
    --collect-all sounddevice `
    --collect-all pynput `
    --collect-all pyautogui `
    --collect-submodules pystray `
    --collect-all win32 `
    --hidden-import win32gui `
    --hidden-import win32timezone `
    --hidden-import pythoncom `
    --hidden-import sounddevice `
    --hidden-import tkinter `
    --hidden-import pystray._win32 `
    --hidden-import PIL.Image `
    --add-data "$ModelDir;models/$ModelName" `
    --add-data "THIRD_PARTY_NOTICES.md;." `
    --add-data "assets;assets" `
    $Script
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

if (-not (Test-Path "dist\$AppName.exe")) { throw "Executable was not generated." }
Write-Host "Build successful: $(Resolve-Path "dist\$AppName.exe")"
