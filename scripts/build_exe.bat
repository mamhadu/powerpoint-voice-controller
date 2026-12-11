@echo off
rem Local build entry point. The real work is in build.ps1 (shared with CI).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build.ps1"
if errorlevel 1 (
    echo.
    echo BUILD FAILED
    pause
    exit /b 1
)
echo.
echo BUILD SUCCESSFUL: dist\PowerPointVoiceController.exe
pause
