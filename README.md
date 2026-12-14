# PowerPoint Voice Controller

Control a PowerPoint slideshow with your voice on Windows. Speech recognition
runs **offline** using [Vosk](https://alphacephei.com/vosk/), so nothing you
say leaves your computer. The only download is the speech model itself, once,
on first run (see [Speech model](#speech-model-first-run-and-offline-use)).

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
- Remembers your microphone and reconnects to it on launch; if it is not
  connected yet the app waits for it instead of switching to another device.
- System tray icon (status colour, pause/resume, start/stop, quit) so the app
  can run out of sight during a presentation.
- Confirmation sound and a small on-screen flash when a command runs.
- Live microphone level meter to check your input sensitivity.
- "Unrecognised" tab: turn a mis-heard phrase into an alias with one click.
- Light, dark or system theme, and an optional update check.

## Voice commands

| Say | Action |
|---|---|
| "next slide" (please) | Next slide |
| "previous slide" (please) | Previous slide |
| "go to the beginning" | First slide |
| "first slide" / "last slide" | Jump to the first / last slide |
| "go to slide five" / "slide twenty one" / "slide 7" (1 to 999) | Jump to that slide number |
| "go to the roadmap slide" | Jump to the slide whose title best matches "roadmap" (needs a running slideshow) |
| "go back" | Return to the slide you jumped from |
| "black screen" / "white screen" | Black or white out the screen |
| "resume" | Leave the black or white screen |
| "start presentation" | Start the slideshow of the open presentation from slide 1 |
| "end presentation" / "stop presentation" | Exit the slideshow |

While a slideshow is running, commands are sent to PowerPoint directly, so they
work even when another window has the focus. Otherwise they are sent as key
presses, and only when PowerPoint is the foreground application.

## Settings

Settings and aliases are stored per user in
`%APPDATA%\PowerPointVoiceController` (`settings.json` and
`user_aliases.json`). Everything below is on the **Settings** tab and is saved
as soon as you change it.

| Option | What it does |
|---|---|
| Start listening on launch | Starts capture automatically with the last microphone (default on) |
| Start minimized | Hides the window to the tray at launch |
| Minimize to tray on close | The close button hides the window; use the tray menu to quit. Off = close quits |
| Confirmation sound | Short beep when a command runs |
| On-screen flash | Briefly shows the command name at the top right. It never takes focus from PowerPoint |
| Theme | System (follows Windows), light or dark |
| Check for updates | Looks for a newer release once at startup and shows a banner; "Check for updates now" does it on demand |

**Microphone:** the chosen device (name and host API) is remembered, including
"Windows default". If it is unplugged at launch the list shows
"<name> (not connected)", the status light stays grey/red and listening begins
as soon as it returns.

**Aliases:** phrases that were heard but not understood appear on the
**Unrecognised** tab (newest first, with a count). Select one, pick the command
it should trigger and press **Add alias**. Saved aliases are listed below and
can be removed with **Remove**.

**Tray:** the tray icon carries a coloured dot (grey = no device, red = not
ready, green = listening) and a tooltip with the state. Its menu offers
Show/Hide window, Pause/Resume voice (same as F8), Start/Stop listening and
Quit. F8 keeps working while the window is hidden.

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
describing every change and new feature. The release is a single small exe;
the speech model is not included and is downloaded on first run.

## Speech model, first run and offline use

On first run the app downloads the Vosk speech model
(`vosk-model-small-en-us-0.15`, about 40 MB) **once** from
[alphacephei.com](https://alphacephei.com/vosk/models), checks its SHA-256
checksum and stores it in:

```
%APPDATA%\PowerPointVoiceController\models\vosk-model-small-en-us-0.15
```

After that the app works completely offline. The download sends no personal
data, only a plain request for the model file.

**Machine without internet:** download
[vosk-model-small-en-us-0.15.zip](https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip)
on another computer, copy it over and extract it into
`%APPDATA%\PowerPointVoiceController\models`, so that the folder above
contains `am\final.mdl` and `conf\model.conf`. The app finds it there on the
next start. Optionally compare the zip's SHA-256 (`Get-FileHash <zip>`) with
`MODEL_SHA256` in [src/model_manager.py](src/model_manager.py).

When running from source, a model in the repository's `models` folder (from
`scripts\download_model.ps1`) is used first.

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

The result is `dist\PowerPointVoiceController.exe`. The speech model is not
bundled (the exe downloads it on first run), so the build does not need it.
All dependencies and build steps are listed in
[requirements.txt](requirements.txt) and [docs/BUILDING.md](docs/BUILDING.md).

## Project layout

```
src/        Application code (GUI, tray, settings and recognition engine)
tests/      Unit tests (pytest)
scripts/    Build and model-download helpers
docs/       Additional documentation
models/     Vosk model for running from source (downloaded, not tracked in git)
```

## Development and releases

```powershell
pip install -r requirements-dev.txt
pytest
```

A push to `main` that changes the app itself (source, assets, dependencies
or build scripts) is built on GitHub Actions and published as a new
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
