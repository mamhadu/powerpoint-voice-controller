# Building the executable

Build on native Windows (not WSL/Linux) with 64-bit Python 3.10+
(releases use 3.13). The complete list of dependencies, with exact versions,
and the build steps are also in the header of [requirements.txt](../requirements.txt).

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt     # Python packages (vosk, sounddevice, ...)
.\scripts\download_model.ps1        # Vosk speech model (not a pip package)
.\scripts\build_exe.bat             # -> dist\PowerPointVoiceController.exe
```

The model is bundled inside the executable, so nothing else needs to be
copied. Windows SmartScreen or antivirus may warn about unsigned
self-built executables.

## Dependencies

| Dependency | Why |
|---|---|
| `vosk` + model `vosk-model-small-en-us-0.15` | Offline speech recognition |
| `sounddevice` | Microphone capture |
| `PyAutoGUI` | Sends the slide-control key presses |
| `pywin32` | Foreground window detection, COM initialisation |
| `pynput` | F8 pause/resume hotkey |
| `pyinstaller` | Builds the single-file exe |
| Tcl/Tk | Tkinter GUI (included with python.org Python) |

## Notes

- `scripts/build.ps1` does the real work and is shared with the release
  workflow. If a virtual environment cannot find Tcl/Tk, it points
  `TCL_LIBRARY`/`TK_LIBRARY` at the base Python install automatically.
- `pythoncom` is a hidden import: the capture thread initialises COM, which
  is required for the recording stream to open from a worker thread.

## Releases

Pushing to `main` triggers `.github/workflows/release.yml`, which runs the
tests, builds the exe on a Windows runner, bumps the version, and publishes a
GitHub release with the exe, a SHA-256 checksum and generated release notes.
See [CONTRIBUTING.md](../CONTRIBUTING.md) for the versioning rules.
