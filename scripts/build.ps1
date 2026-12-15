<#
.SYNOPSIS
  Builds dist\PowerPointVoiceController.exe (single file, windowed).

.DESCRIPTION
  Used both locally (via build_exe.bat) and by the GitHub release workflow.
  Expects the Python dependencies from requirements.txt to be installed.
  The Vosk speech model is NOT bundled: the app downloads it on first run
  (see src\model_manager.py), which keeps the exe small.
#>
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$AppName   = "PowerPointVoiceController"
$Script    = "src\power_point_voice_gui.py"

# Prefer the active interpreter ("python"), fall back to the Windows launcher.
$py = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } else { "py" }

Write-Host "[1/4] Checking Python..."
& $py --version
if ($LASTEXITCODE -ne 0) { throw "Python was not found." }

Write-Host "[2/4] Checking assets..."
foreach ($p in "assets\icon.ico", "assets\icon.png") {
    if (-not (Test-Path $p)) { throw "Missing $p. Run python scripts\make_icon.py." }
}

# The pages (src\ui\pages\*.py) are imported by name, so each one is listed
# as a hidden import below (tests\test_release_scripts.py checks the list).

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
    --collect-data sv_ttk `
    --hidden-import sv_ttk `
    --hidden-import pywinstyles `
    --hidden-import ui.pages.home `
    --hidden-import ui.pages.commands `
    --hidden-import ui.pages.activity `
    --hidden-import ui.pages.settings `
    --hidden-import ui.pages.onboarding `
    --hidden-import win32gui `
    --hidden-import win32timezone `
    --hidden-import pythoncom `
    --hidden-import sounddevice `
    --hidden-import tkinter `
    --hidden-import pystray._win32 `
    --hidden-import PIL.Image `
    --add-data "THIRD_PARTY_NOTICES.md;." `
    --add-data "assets;assets" `
    $Script
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

if (-not (Test-Path "dist\$AppName.exe")) { throw "Executable was not generated." }
Write-Host "Build successful: $(Resolve-Path "dist\$AppName.exe")"
