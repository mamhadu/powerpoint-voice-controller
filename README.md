# PowerPoint Voice Controller

Control a PowerPoint slideshow with your voice on Windows. Speech recognition
runs **offline** using [Vosk](https://alphacephei.com/vosk/), so nothing you
say leaves your computer.

## Features

- Desktop GUI with a **Control** tab and a **Live Capture** tab (a live log of
  what is heard and which commands run, with save/clear).
- Recording-device status light: grey = no device, red = not ready,
  green = listening. The app keeps waiting for the chosen device, which suits
  Bluetooth headsets that take a moment to switch to microphone mode.
- Tolerant phrase matching: recognition slips such as "next life" or
  "go to beginnings" still work, while ordinary sentences that merely contain
  a command are ignored.
- Commands only run while a PowerPoint window is in the foreground.
- F8 pauses and resumes voice control.

## Voice commands

| Say | Action |
|---|---|
| "next slide" (please) | Next slide |
| "previous slide" (please) | Previous slide |
| "go to the beginning" | First slide |
| "first slide" / "last slide" | Jump to the first / last slide |
| "go to slide five" / "slide twenty one" / "slide 7" (1 to 999) | Jump to that slide number |
| "black screen" | Black out the screen |
| "resume" | Leave the black screen (only after "black screen") |
| "start presentation" | Start the slideshow (F5) |
| "end presentation" / "stop presentation" | Exit the slideshow |

## Quick start (from source)

Requires Windows and 64-bit Python 3.10+.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
.\scripts\download_model.ps1
python src\power_point_voice_gui.py
```

## Download

Ready-made executables are published on the
[Releases page](../../releases). Each release has generated release notes
describing every change and new feature.

## Windows security notice

> **Windows may warn that this app is from an unknown publisher.**
> The executables published here are not yet digitally signed (code signing
> requires a paid certificate), so Windows SmartScreen can show "Windows
> protected your PC" or "Unknown publisher" when you first run the file. This is
> expected for unsigned software and does not by itself indicate a problem.
>
> To run the app anyway, choose **More info** and then **Run anyway**. To
> confirm the download is authentic, compare its SHA-256 checksum with the
> `.sha256` file attached to the same release, or build the app yourself from
> source (see below). The complete source code is public for review.

## Build a standalone executable

```powershell
.\scripts\build_exe.bat
```

The result is `dist\PowerPointVoiceController.exe` with the speech model
bundled. All dependencies and build steps are listed in
[requirements.txt](requirements.txt) and [docs/BUILDING.md](docs/BUILDING.md).

## Project layout

```
src/        Application code (GUI and recognition engine)
tests/      Unit tests (pytest)
scripts/    Build and model-download helpers
docs/       Additional documentation
models/     Vosk models (downloaded, not tracked in git)
```

## Development and releases

```powershell
pip install -r requirements-dev.txt
pytest
```

Every push to `main` is built on GitHub Actions and published as a new
release (`0.0.1`, `0.0.2`, ...) with release notes generated from the commit
messages. See [CONTRIBUTING.md](CONTRIBUTING.md) for the commit convention
and versioning rules.

New recognition variants are added to `WORD_ALIASES` in
`src/power_point_voice_controller.py`; add a matching test case in
`tests/test_matching.py`.

## Troubleshooting

- **Light stays red:** the device is found but its audio stream will not
  open yet. Bluetooth headsets can take a while; save the log from the Live
  Capture tab if it never turns green.
- **Commands ignored:** make sure the PowerPoint slideshow window is active.

## License

[MIT](LICENSE) - Copyright (c) 2026 Bruno Anjos

Third-party components (Vosk, its speech model and others) keep their own
licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The same file
is bundled in the executable and attached to every release.
