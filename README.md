# PowerPoint Voice Controller

Control a PowerPoint slideshow with your voice on Windows. Speech recognition
runs **offline** using [Vosk](https://alphacephei.com/vosk/), so nothing you
say leaves your computer. The only download is the speech model itself, once,
on first run (see [Speech model](#speech-model-first-run-and-offline-use)).

## Features

- Windows 11 style desktop GUI (Sun Valley theme, Fluent icons, Mica title
  bar, light/dark) with a sidebar (Ctrl+1..4 switch pages):
  - **Home**: a status ring (green listening, amber paused, grey/red when
    the microphone is missing or not ready), one main button (Start
    listening / Pause / Resume, F8) with Stop next to it, the last command
    with what was heard, the slideshow position ("Slide 4 of 12", the
    current title and "Next: Pricing"), the microphone picker with a level
    bar, and the read-only speaker notes of the current slide.
  - **Commands**: one search box over the built-in commands (grouped), your
    own commands (add, edit, delete), aliases (add, remove) and profile
    import/export.
  - **Activity**: one row per utterance, newest first: what was heard and
    which command ran (or "Not understood"), filter and search, "Map to..."
    to turn a mis-heard phrase into an alias, and the raw engine log in a
    collapsible panel. A badge in the sidebar counts new phrases that were
    not understood.
  - **Settings**: grouped options with a search box, saved immediately.
  - **First-run setup**: three steps (welcome and speech model, microphone
    with a live level bar, try "next slide"); it can be skipped and run
    again from Settings.
- Slide readout while a slideshow runs, read directly from PowerPoint. The
  slide position also appears in the tray tooltip and in the on-screen
  toast after a command ("Next slide 8/24").
- Fast, accurate recognition: the recogniser only listens for the app's own
  vocabulary, and short commands fire as soon as they are recognised.
- Recording-device status light: grey = no device, red = not ready,
  green = listening. The app keeps waiting for the chosen device, which suits
  Bluetooth headsets that take a moment to switch to microphone mode.
- Tolerant phrase matching: recognition slips such as "next life" or
  "go to beginnings" still work, while ordinary sentences that merely contain
  a command are ignored.
- While a slideshow runs, commands are sent to PowerPoint directly, so they
  work even when another window is in front; otherwise they are sent as key
  presses, only while PowerPoint is in the foreground.
- **Custom commands**: your own phrases that run slideshow actions, key
  presses or typed text.
- **Import/export profiles** to back up settings, aliases and custom commands
  or to move them to another computer.
- The speech model is downloaded once on first run, with progress, cancel and
  retry, and checked against a pinned SHA-256 checksum.
- F8 pauses and resumes voice control.
- Remembers your microphone and reconnects to it on launch; if it is not
  connected yet the app waits for it instead of switching to another device.
- System tray icon (status colour, pause/resume, start/stop, quit) so the app
  can run out of sight during a presentation.
- Confirmation sound and a small Windows 11 style toast when a command
  runs, in the screen corner or edge you choose (top or bottom; left,
  centre or right). It never takes the focus from PowerPoint.
- Live microphone level meter to check your input sensitivity.
- Activity page: turn a mis-heard phrase into an alias with one click.
- Light, dark or system theme, and an optional update check.

## Voice commands

| Say | Action |
|---|---|
| "next slide" (please) | Next slide |
| "previous slide" (please) | Previous slide |
| "go to the beginning" | First slide |
| "first slide" / "last slide" | Jump to the first / last slide |
| "go to slide five" / "slide twenty one" / "slide 7" (1 to 999) | Jump to that slide number |
| "go back" | Return to the slide you jumped from |
| "black screen" / "white screen" | Black or white out the screen |
| "resume" | Leave the black or white screen |
| "start presentation" | Start the slideshow of the open presentation from slide 1 |
| "end presentation" / "stop presentation" | Exit the slideshow |

Filler words such as "please", "the" or "now" are ignored.

### Speaking another language

Choose **Settings > Speech model > Speech language** to give commands in
another language. Each language has its own offline model, downloaded once
the first time you pick it; the window and messages stay in English. The
languages are English (US), the default, and **Português (Portugal)**.

Vosk has no model trained specifically on Portugal Portuguese: the
Portuguese option uses `vosk-model-small-pt-0.3`, Vosk's general Portuguese
model (listed under "Portuguese/Brazilian Portuguese"). The commands use
Portugal wording, and **"slide"** works wherever "diapositivo" is shown:

| Diga | Action |
|---|---|
| "próximo diapositivo" / "diapositivo seguinte" / "seguinte" / "avançar" | Next slide |
| "diapositivo anterior" / "anterior" / "recuar" | Previous slide |
| "primeiro diapositivo" / "último diapositivo" | Jump to the first / last slide |
| "voltar ao início" / "ir para o início" | First slide |
| "ir para o diapositivo cinco" / "diapositivo vinte e um" / "slide 7" (1 to 999) | Jump to that slide number |
| "voltar atrás" | Return to the slide you jumped from |
| "ecrã preto" / "ecrã branco" | Black or white out the screen |
| "continuar" / "retomar" | Leave the black or white screen |
| "iniciar apresentação" / "começar apresentação" | Start the slideshow |
| "terminar apresentação" / "parar apresentação" / "sair da apresentação" | Exit the slideshow |

Words such as "por favor", "se faz favor", "o", "a" or "agora" are ignored,
accents are optional when you type an alias or custom command, and both
"dezasseis" and "dezesseis" (and the like) are understood.

The setup, the Home page and the help follow the chosen language (the setup
asks you to say "próximo slide" in Portuguese). An alias you made for a
built-in command in one language keeps working after you switch: "go ahead"
-> "next slide" still moves to the next slide in Portuguese. Its words must
still be recognisable by the active language's model.

**How commands reach PowerPoint:** while a slideshow is running, commands are
sent to PowerPoint directly (COM automation), so they work even when another
window has the focus, for example your notes or a browser on the laptop
screen. Without a running slideshow, slide navigation ("next slide", "go to
slide 3", "first slide", ...) moves the selected slide in PowerPoint's
editing window, while slideshow-only commands (black or white screen, end)
do nothing. "start presentation" works while PowerPoint has a presentation
open. Key presses are used only when the app cannot reach PowerPoint
directly (for example a file opened in Protected View), and only when the
PowerPoint process is the foreground application. The engine log on the
Activity page shows the route of every command in a `[CONTROL]` line.

The **Activity** page marks commands that fired early, on a partial result,
with a lightning mark.

## Custom commands

On the **Commands** page, **Add command** creates your own voice command:

- **Spoken phrase**: what you say, for example "save file" (filler words are
  ignored, numbers alone are not allowed). A phrase that equals a built-in
  command replaces it.
- **Display name** (optional): shown in the log and in the on-screen toast.
- **Steps**, run in order. Each step is one of:
  - a **slideshow action** (next, previous, first, last, go to slide number,
    black, white, resume, go back, start, end);
  - a **key or hotkey**, written like `right`, `f5`, `ctrl+s` or
    `ctrl+shift+s` (unknown key names are reported straight away);
  - **text to type**.

  Steps can be moved up and down or removed. Slideshow actions use
  PowerPoint directly while a slideshow runs; keys and typed text are only
  sent while PowerPoint is the window in front.

The pencil button next to a command edits it, the bin deletes it.
Commands are stored in `%APPDATA%\PowerPointVoiceController\command_map.json`
and are added to the recogniser's vocabulary straight away. The built-in
commands are listed above your own for reference; the search box at the top
filters both lists and the aliases.

## Import and export profiles

In the **Profile** section of the **Commands** page, **Export...** saves your
settings, aliases and custom commands to a `*.ppvc.json` file (Settings has a
shortcut to it). The microphone is left out unless you turn on **Include this
computer's microphone**, since device names differ between computers.

**Import...** reads such a file and asks how to apply it:

- **Merge** adds the profile's aliases and commands and replaces entries with
  the same phrase; your other aliases and commands are kept.
- **Replace** additionally removes aliases and commands that are not in the
  profile.

The profile's settings (theme, startup and feedback options) are applied
either way; when the profile contains a microphone you can choose whether to
use it. A summary of what was added, replaced, removed or skipped is shown
afterwards; invalid entries are skipped rather than failing the whole import.

## Settings

Settings, aliases and custom commands are stored per user in
`%APPDATA%\PowerPointVoiceController` (`settings.json`,
`user_aliases.json` and `command_map.json`). Everything below is on the **Settings** page and is saved
as soon as you change it.

Type in **Find a setting** to filter the list.

| Option | What it does |
|---|---|
| App theme | System (follows Windows), light or dark |
| Speech language | The language you speak commands in: English (US) or Português (Portugal); switching while listening restarts capture with that language's model. If that model is not installed, nothing pops up: **Offline speech model** shows a **Download** button, and listening resumes once it is downloaded |
| Start listening when the app opens | Starts capture automatically with the last microphone (default on) |
| Start minimized to the tray | Hides the window to the tray at launch |
| Keep running in the tray when closed | The close button hides the window; use the tray menu to quit. Off = close quits |
| Confirmation sound | Short sound when a command runs |
| On-screen toast | Briefly shows the command name. It never takes the focus from PowerPoint |
| Toast position | Top right (default), top left, top centre, bottom right, bottom left or bottom centre; **Preview** shows a sample toast |
| Show speaker notes | Shows the current slide's notes on the Home page |
| Offline speech model | Shows whether the model is installed; downloads it when missing |
| Check for updates at startup | Looks for a newer release once at startup and shows a banner; **Check now** does it on demand |
| Profile | Opens the Commands page, where profiles are exported and imported (see above) |
| Run setup again | Opens the first-run setup again |
| Diagnostics log | On by default: writes `app.log` (what the app did, and any errors with details; at most 3 MB) in the `logs` folder. Turn it off with the switch; **Open folder** shows the file to attach to a problem report, **Clear log** deletes it |
| Speech models (Storage and reset) | One row per language with the model's size; **Delete** removes a downloaded model to free space (listening in that language stops; it is downloaded again when needed) |
| Reset the app | Deletes all settings, aliases, custom commands and speech models, then closes the app; the next start is like the first run. Export a profile first to keep your commands |

**Microphone:** the chosen device (name and host API) is remembered, including
"Windows default". If it is unplugged at launch the list shows
"<name> (not connected)", the status light stays grey/red and listening begins
as soon as it returns.

**Aliases:** phrases that were heard but not understood appear on the
**Activity** page as "Not understood" (the sidebar badge counts new ones).
Press **Map to...** on such a row and pick the command it should trigger.
Aliases are listed on the **Commands** page, where you can also add and
remove them.

**Tray:** the tray icon carries a coloured dot (grey = no device, red = not
ready, amber = paused, green = listening) and a tooltip with the state and, during a
slideshow, the slide position. Its menu offers
Show/Hide window, Pause/Resume voice (same as F8), Start/Stop listening and
Quit. F8 keeps working while the window is hidden.

## Quick start (from source)

Requires Windows and 64-bit Python 3.10+.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
.\scripts\download_model.ps1   # optional: otherwise the app downloads it
python src\power_point_voice_gui.py
```

## Download

Ready-made executables are published on the
[Releases page](../../releases). Each release has generated release notes
describing every change and new feature. The release is a single small exe;
the speech model is not included and is downloaded on first run.

## Speech model, first run and offline use

On first run (and after **Reset the app**) the setup says that no speech
model is installed yet and asks which language you will speak; nothing is
downloaded until you press **Download**. The chosen language's Vosk speech
model (`vosk-model-small-en-us-0.15`, about 40 MB, or
`vosk-model-small-pt-0.3`, about 32 MB) is then downloaded **once** from
[alphacephei.com](https://alphacephei.com/vosk/models). You can continue the
setup while it downloads. The download dialog shows the progress in MB and can be cancelled; if the download fails
it explains why and offers **Retry**, together with the folder for a manual
install. Before it is installed the file is checked against a pinned SHA-256
checksum, and leftovers of an interrupted download are removed at the next
start. Listening does not start until the model is installed; with "Start
listening when the app launches" on, it starts by itself right after the
download. The model is stored in:

```
%APPDATA%\PowerPointVoiceController\models\vosk-model-small-en-us-0.15
```

After that the app works completely offline. The download sends no personal
data, only a plain request for the model file.

Each speech language has its own model, downloaded the first time that
language is chosen:

| Language | Model | Size | License |
|---|---|---|---|
| English (US) | `vosk-model-small-en-us-0.15` | about 40 MB | Apache 2.0 |
| Português (Portugal) | `vosk-model-small-pt-0.3` | about 31 MB | Apache 2.0 |

**Machine without internet:** download the model's zip from
`https://alphacephei.com/vosk/models/<model>.zip` on another computer, copy
it over and extract it into `%APPDATA%\PowerPointVoiceController\models`, so
that `models\<model>` contains `am\final.mdl` and `conf\model.conf` (English)
or `final.mdl` and `mfcc.conf` (Portuguese). The app finds it there on the
next start. Optionally compare the zip's SHA-256 (`Get-FileHash <zip>`) with
the `sha256` of that language in [src/languages.py](src/languages.py).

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
src/        Application code (GUI and its dialogs, tray, settings, PowerPoint
            COM control, custom commands, profiles, model download and the
            recognition engine)
tests/      Unit tests (pytest)
scripts/    Build and model-download helpers
docs/       Additional documentation
models/     Vosk model for running from source (downloaded, not tracked in git)
```

## Development and releases

```powershell
pip install -r requirements-dev.txt
ruff check src tests scripts
pytest
```

Lint and test settings live in `pyproject.toml`; CI runs both on every pull
request.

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
  open yet. Bluetooth headsets can take a while; check the engine log on the
  Activity page if it never turns green.
- **Commands ignored:** start the slideshow; without a running slideshow
  commands are only sent while PowerPoint is the window in front.
- **"Stopped - the speech model is not installed yet":** press **Start** to
  open the download dialog again, or install the model manually (see above).

## License

[MIT](LICENSE) - Copyright (c) 2026 Bruno Anjos

Third-party components (Vosk, its speech model and others) keep their own
licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The same file
is bundled in the executable and attached to every release.
