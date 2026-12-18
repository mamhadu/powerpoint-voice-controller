# UI architecture (Windows 11 redesign)

This is the contract for everyone who builds a page. The foundation (theme,
tokens, icons, components, shell, App controller) lives in `src/ui/`; each
page is one module in `src/ui/pages/` and depends only on:

- the App API (`src/ui/app.py`, described below),
- `ui.components` (widgets),
- `ui.tokens` / `ui.theme` (colours, spacing, fonts, style names),
- `ui.icons` (Fluent icon glyphs),
- pure helpers in `gui_logic` (formatting of slide readouts, dB mapping, ...).

A page never imports the engine (`power_point_voice_controller`),
`powerpoint`, `tray` or another page.

```
src/
  power_point_voice_gui.py   entry point (stdout/stderr -> queue, ui.app.run)
  gui_logic.py               pure logic (app states, activity feed, meter, ...)
  theme.py                   Windows theme detection, title bar, legacy colours
  overlay.py / tray.py       toast window / tray icon (colours from ui.tokens)
  ui/
    tokens.py                design tokens (pure)
    icons.py                 icon names -> Segoe Fluent Icons code points
    events.py                EventBus (pure)
    theme.py                 sv-ttk, Mica, fonts, ttk style names
    components.py            Page base class and reusable widgets
    layout.py                wrap-length helpers (WrapGroup), Settler
    live_resize.py           deferred painting while the window is resized
    shell.py                 window: sidebar + content area
    app.py                   App controller (non-visual)
    services/                App areas with their own state: devices.py,
                             activity.py, commands.py, profiles.py
    pages/
      __init__.py            page registry (PAGES, register_page)
      home.py  commands.py  activity.py  settings.py  onboarding.py
```

## Threading rules

- Tk is single-threaded. **Never touch a widget, a Tk variable or the App
  from a worker thread.** Every App method and every event callback runs on
  the Tk thread.
- Worker threads (recognition, tray, slide monitor, update check, engine
  hooks) hand work to the Tk thread with `app.post(func, *args)` or
  `app.post_event(name, payload)`; `App._poll()` drains the queue every
  100 ms.
- The engine reports to the window through one listener,
  `engine.on_event`, with the typed events of `engine_events.py`
  (`Heard`, `Routed`, `CommandRan`, `Unmatched`), in order. The App's
  listener only queues them; `ActivityLog.feed(event)` builds the Activity
  feed from them. The printed `[RECOGNIZED]`/`[COMMAND]` lines are for the
  engine log only: nothing parses them.
- COM calls to PowerPoint (`powerpoint.*`) can block for about 2 s:
  **never call them on the Tk thread.** The slide readout arrives through
  the `"slide"` event (read by `SlideMonitor` on its own thread).
- Long work in a page (file I/O over the network, anything that may block)
  goes to a `threading.Thread(daemon=True)` that ends with `app.post(...)`.

## Page interface

```python
from ui import components as ui

class HomePage(ui.Page):
    title = "Home"

    def __init__(self, parent, app):
        super().__init__(parent, app)   # a ttk.Frame, style "Content.TFrame"
        ...build widgets...
        self.subscribe("state", self._on_state)   # auto-unsubscribed on destroy
        self.every(66, self._tick)                 # runs only while visible

    def on_show(self): ...          # page became visible (start animations)
    def on_hide(self): ...          # page hidden (stop animations)
    def on_theme_changed(self): ... # recolour Canvas / classic Tk widgets
```

- The shell creates a page lazily the first time it is shown and keeps it;
  it calls `show()` -> `on_show()` and `hide()` -> `on_hide()`.
- `on_theme_changed()` is called after every theme switch (light/dark).
  ttk widgets restyle themselves; only Canvas drawings and classic Tk
  widgets (`tk.Text`, `tk.Listbox`) need work: call
  `ui.theme.style_classic(widget, "field")` again, redraw canvases with
  `ui.theme.palette()`. All `ui.components` widgets recolour themselves.
- Helpers on `Page`: `self.app`, `self.subscribe(event, cb)`,
  `self.every(ms, cb)`, `self.px(n)` (DPI-scaled pixels), `self.palette()`,
  `self.visible`.
- Lay out with a `ui.ScrollFrame` when the content can be taller than the
  window. Page padding: 24 px left/right, 24 px top (title), 24 px bottom.
- A page that raises in `__init__` is replaced by an error placeholder; the
  rest of the app keeps working.

### Registering a page

Pages are listed in `src/ui/pages/__init__.py`:

```python
PageSpec(key, title, icon, factory, in_nav=True, position="top")
```

`factory` is `"ui.pages.home:HomePage"` (imported on demand; a **new** page module must also be added as `--hidden-import ui.pages.<name>` in `scripts/build.ps1`, a test checks it) or any
`callable(parent, app)`. `position="bottom"` puts the item at the bottom of
the sidebar (Settings). `register_page(...)` adds or replaces a spec at
runtime. A page module may define `should_show_first(app) -> bool`; the
shell opens the first page answering True at startup (onboarding), else
`"home"`. Navigate with `app.navigate("activity")`; Ctrl+1..4 switch pages.

The shell owns: the sidebar (logo, nav items with selection pill, the unread
badge on Activity, status dot + state text + version in the footer) and the
update info bar above the page. It calls `app.mark_activity_seen()` while
Activity is shown, so the Activity page does not need to.

## App API (`ui.app.App`)

### Attributes (read-only for pages unless stated)

| Attribute | Type | Meaning |
|---|---|---|
| `app.root` | `tk.Tk` | the main window (parent for dialogs) |
| `app.app_name`, `app.version` | str | "PowerPoint Voice Controller", "1.2.3" |
| `app.settings` | `settings.Settings` | live settings object (same object for the whole run; change it through `set_setting`) |
| `app.state` | str | one of `gui_logic.APP_STATES`: `listening`, `paused`, `starting`, `no_device`, `not_ready`, `stopped`, `model_missing` |
| `app.state_text` | str | human text of the state ("Paused (F8 to resume)") |
| `app.voice_enabled` | bool | False while paused with F8 |
| `app.is_running()` | bool | recognition worker alive |
| `app.model_missing` | bool | speech model not installed |
| `app.slide_state` | dict or None | normalized `powerpoint.state()`: `slide`, `total`, `title`, `next_title`, `notes`, `black`, `white`; None = no slideshow |
| `app.last_command` | dict or None | `{"name": "Next slide", "time": epoch}` |
| `app.update_info` | `updater.UpdateInfo` or None | newer release found |
| `app.theme_name` | "light" / "dark" | resolved theme |
| `app.builtin_commands` | tuple of (phrase, meaning) | built-in voice commands |
| `app.window_visible` | bool | main window shown |

`ActivityRecord` fields: `id`, `time` (epoch), `stamp` ("HH:MM:SS"),
`heard`, `early` (fired on a partial result), `command` (matched command
name or None), `status` (`pending`, `matched`, `unrecognised`, `ignored`),
`routes` (list of "next via COM: ok" strings), `note` ("Voice paused" /
"No action"), `paused`, `understood` (status == matched).
A record is `pending` until its outcome is known (at most 3 s).

### Methods

| Method | Effect |
|---|---|
| `start()` / `stop()` / `toggle_running()` | start/stop listening; `start()` opens the model download dialog when the model is missing and starts after the install |
| `toggle_pause()` | pause/resume voice commands (same as F8) |
| `audio_level()` | `(level 0..1 linear peak, ready)`; cheap, poll it from `self.every(66, ...)` and feed `LevelBar.set_level` |
| `set_setting(attr, value)` | set, save, apply side effects (sound, theme), emit `settings` |
| `save_settings()` | write `app.settings` |
| `reload_settings()` | re-read settings.json into the same object, emit `settings` (None) |
| `apply_theme(force=False)` | apply the theme from settings (done by `set_setting("theme", ...)`) |
| `show_model_dialog()` | download dialog for the speech model |
| `check_updates(manual=False)` | background check; emits `update_check` (+ `update_available`) |
| `open_update_download()` / `dismiss_update()` | release page / hide the info bar |
| `navigate(key)` | show a page |
| `show_window()` / `hide_window()` / `toggle_window()` / `quit()` | window and shutdown |
| `subscribe(event, cb)` -> Subscription | `cb(payload)` on the Tk thread; `sub.cancel()` |
| `emit(event, payload)` | Tk thread only |
| `post(func, *args)` / `post_event(event, payload)` | from any thread |

### Services (`ui/services/`)

Areas with their own state live in service objects the App creates; pages
call them there. Each takes the App for `emit`/`post`, settings and the
Tk root. Speech models, storage and reset stay on the App: they stop the
recogniser and close the window, which is the App's own lifecycle.

| Attribute / method | Effect |
|---|---|
| `app.devices.entries` | list of `gui_logic.DeviceEntry(label, device, connected)`: entry 0 is the Windows default (`device is None`); a remembered but unplugged mic is listed as `"<name> (not connected)"` with `connected=False` |
| `app.devices.index` / `.selected_entry` / `.selected_device` | the chosen entry (index, DeviceEntry or None, device dict or None) |
| `app.devices.refresh(rescan=True)` | re-scan microphones, emits `devices` |
| `app.devices.select(index)` | use `entries[index]`, save it, switch the running recogniser |
| `app.devices.is_bluetooth(entry)` | Bluetooth microphone? |
| `app.activity.records` | list of `gui_logic.ActivityRecord`, oldest first, max 500 (`app.activity.feed` is the `ActivityLog`: `get(id)`, `unrecognised()`) |
| `app.activity.unrecognised_count` / `.last_heard` / `.misheard` | badge count, last recognised text, `MisheardLog` |
| `app.activity.log_lines` | deque of `LogEntry(stamp, text, tag)`: raw engine log, max 5000; tag is `recognized`, `recognized_early`, `command`, `error` or `info` |
| `app.activity.mark_seen()` / `.clear()` | reset the badge / clear the feed |
| `app.activity.clear_log()` / `.save_log(path)` | raw engine log |
| `app.commands.aliases()` / `.choices()` | `{heard phrase: command phrase}` / command phrases an alias can target |
| `app.commands.add_alias(phrase, target)` / `.remove_alias(heard)` | -> `(ok, message)`; emits `aliases` |
| `app.commands.custom()` | list of custom commands `{"phrase", "name", "steps"}` |
| `app.commands.open_editor(entry=None, on_saved=None)` | add/edit dialog; emits `commands` after a save |
| `app.commands.remove_command(phrase, confirm=True)` | -> `(ok, message)`, `(False, "")` when cancelled; emits `commands` |
| `app.profiles.export(include_device=False)` | file dialog + export -> `(ok, message)`; emits `profile` |
| `app.profiles.start_import()` | file dialog + Merge/Replace dialog; result via `profile` (then `settings`, `aliases`, `commands`) |

### Events

Every event is emitted on the Tk thread with one payload argument.
`ui.app.EVENTS` lists them (a test checks that nothing else is emitted).

| Event | Payload | When |
|---|---|---|
| `state` | str (App state) | the state changed |
| `devices` | list[DeviceEntry] | device list refreshed or selection changed |
| `activity` | ActivityRecord | a record was created or updated (match it by `id`) |
| `activity_cleared` | None | feed cleared |
| `unrecognised` | int | unread "not understood" count changed |
| `log` | LogEntry | one engine log line |
| `log_cleared` | None | log cleared |
| `slide` | dict or None | slideshow state (about once per second while it changes, and right after a command) |
| `command` | dict(name, time) | a voice command ran |
| `heard` | str | text was recognised |
| `settings` | str or None | the changed attribute (None = everything reloaded) |
| `language` | languages.Language | the speech language changed (commands, examples and the model follow it) |
| `theme` | "light" / "dark" | after the theme was applied (components are already recoloured) |
| `update_available` | UpdateInfo or None | newer release / info bar dismissed |
| `update_check` | dict(info, manual, message) | an update check finished |
| `model` | dict(installed) | speech model installed / still missing |
| `aliases` | None | alias list changed |
| `commands` | None | custom command list changed |
| `profile` | dict(ok, message) | profile import/export result |
| `navigate` | str | `app.navigate(key)` was called (the shell handles it) |
| `window` | bool | main window shown/hidden |
| `quit` | None | the app is shutting down |

## Settings

`settings.Settings` fields: `last_device_name`, `last_device_hostapi`,
`auto_start`, `minimize_to_tray`, `start_minimized`, `theme` ("system",
"light", "dark"), `sound_enabled`, `flash_enabled`, `check_updates`,
`onboarding_done`, `overlay_position` (`settings.OVERLAY_POSITIONS`:
"top-right", "top-left", "top-center", "bottom-right", "bottom-left",
"bottom-center"), `show_notes`. New string settings with a fixed set of
values go into `settings.CHOICES`.

## Design tokens (`ui.tokens`)

`tokens.palette("light" | "dark")` returns a dict with the same keys for
both themes (a test checks it); `ui.theme.palette()` is the active one.

| Key | Use |
|---|---|
| `accent`, `accent_hover`, `accent_text`, `on_accent` | the one accent colour (matches sv-ttk's Accent.TButton/switch sprites), text on it |
| `base` | window, sidebar and page background |
| `layer1`, `layer2` | subtle layer; input fields, text areas, lists |
| `card`, `card_hover`, `border`, `divider` | card surface and outlines |
| `text_primary`, `text_secondary`, `text_disabled` | text (primary/secondary reach 4.5:1 on every surface, tested) |
| `listening`, `paused`, `idle`, `error` | status green, amber, grey, red (text-safe on cards) |
| `nav_selected`, `nav_hover`, `nav_indicator` | sidebar |
| `caution_bg`, `caution_fg` | info bar |
| `badge_bg`, `badge_fg` | unread badge |
| `meter_trough`, `meter_zone` | level bar |
| `toast_bg`, `toast_fg`, `toast_border` | overlay toast |

Also: `tokens.STATUS_SOLID` (vivid, theme-independent dot colours for the
tray icon), `tokens.state_color(state, theme)`, `tokens.SPACE`
(`xxs 4, xs 8, s 12, m 16, l 24, xl 32`), `tokens.RADIUS` (`control 4,
card 8, overlay 8, pill`), `tokens.SIDEBAR_WIDTH`, `tokens.TYPE_RAMP`,
`tokens.font_spec(role, families, scale)`, `tokens.contrast_ratio(a, b)`,
`tokens.mix(a, b, t)`.

Sizes are **effective pixels**: multiply with the DPI factor via
`ui.theme.px(widget, n)` / `Page.px(n)` (the process is DPI aware).

Type ramp (`ui.theme.font(role)` returns a named font usable anywhere,
including Canvas text): `caption` 12, `body` 14, `body_strong` 14
semibold, `body_large` 18, `subtitle` 20 semibold, `title` 28 semibold,
`display` 40 semibold, in Segoe UI Variable Text/Display with a Segoe UI
fallback.

## ttk style names (`ui.theme`)

sv-ttk ("Sun Valley") provides the Windows 11 look of every standard ttk
widget. On top of it:

| Style | Use |
|---|---|
| `TFrame`, `Content.TFrame`, `Sidebar.TFrame` | base surface |
| `CardBody.TFrame` | frames inside a card |
| `TLabel`, `Secondary.TLabel` (alias `Muted.TLabel`), `Caption.TLabel`, `BodyStrong.TLabel`, `BodyLarge.TLabel`, `Subtitle.TLabel`, `Title.TLabel`, `Display.TLabel` | type ramp |
| `Accent.TLabel`, `Success.TLabel` (alias `Ok.TLabel`), `Warning.TLabel`, `Error.TLabel`, `Icon.TLabel` | coloured text |
| `Accent.TButton` (sv-ttk), `Big.Accent.TButton`, `Big.TButton`, `TButton`, `Toolbutton` (flat), `Icon.Toolbutton` | buttons |
| `Switch.TCheckbutton` (sv-ttk toggle switch), `TCheckbutton`, `TRadiobutton`, `TCombobox`, `TEntry` | inputs |
| `InfoBar.TFrame`, `InfoBar.TLabel`, `InfoBar.TButton` | info bar |
| `Nav.*`, `NavHover.*`, `NavSelected.*` (`TFrame`, `TLabel`) | sidebar items |

**Inside a card** use the same name with a `Card.` prefix so the background
matches the card: `Card.TLabel`, `Card.Caption.TLabel`,
`Card.Title.TLabel`, `Card.TButton`, `Card.Accent.TButton`,
`Card.Switch.TCheckbutton`, `Card.TCombobox`, ... (`components.card_style(
style, surface)` builds the name). Do not set `background=`/`foreground=`
on individual ttk widgets; pick a style.

## Components (`ui.components`)

All of them follow the theme by themselves. `surface` is `"base"` (placed
directly on a page) or `"card"` (inside `Card.body`).

| Component | Signature | Notes |
|---|---|---|
| `Page` | `Page(parent, app)` | base class, see above |
| `ScrollFrame` | `ScrollFrame(parent, surface="base")` | put children in `.body`; wheel scrolling; `scroll_to_top()`; the scrollbar floats over the right page padding, so `.body` keeps its width when it appears |
| `Card` | `Card(parent, padding=16, radius=None, surface="base", hover=False)` | rounded card; content goes in `.body` (a `CardBody.TFrame`); height follows the content |
| `SectionHeader` | `SectionHeader(parent, text, action_text=None, command=None, surface="base")` | group heading; `set_text()` |
| `ToggleRow` | `ToggleRow(parent, settings, attribute, title, description="", on_change=None, icon=None, surface="card")` | label + caption + switch; sets `settings.<attribute>` then calls `on_change(attribute, value)` (pass `app.set_setting`); `refresh()` re-reads the value |
| `IconButton` | `IconButton(parent, icon, command=None, text=None, surface="base", accent=False, size=16)` | icon-only flat button, or icon + text; `set_icon()`, `set_text()` |
| `PrimaryButton` | `PrimaryButton(parent, text, command=None, icon=None, hint=None, surface="card")` | big accent button with a hint ("F8"); `configure_button(text=, icon=, hint=, state=)`; `.button` is the ttk.Button |
| `Badge` | `Badge(parent, count=0, surface="base")` | pill with a count, zero width at 0; `set(count)`, `set_background(color)` |
| `StatusDot` | `StatusDot(parent, size=10, state="stopped", surface="base")` | `set_state(app_state)` |
| `StatusRing` | `StatusRing(parent, size=168, state="stopped", surface="card")` | big circle with an icon per state, a pulsing halo while listening and a static amber halo while paused; `set_state()`, `start()` in `on_show`, `stop()` in `on_hide` |
| `LevelBar` | `LevelBar(parent, height=10, surface="card", show_zone=True)` | dB-scaled level bar with the speech zone (`gui_logic` mapping); `set_level(level, ready)` |
| `EmptyState` | `EmptyState(parent, icon, title, text="", surface="base")` | big icon + text for empty lists |
| `InfoBar` | `InfoBar(parent, text="", actions=(), on_close=None, icon="info")` | caution bar with buttons `[(label, command)]` |
| helpers | `rounded_rect(canvas, x1, y1, x2, y2, r, **opts)`, `surface_color(surface)`, `card_style(style, surface)`, `refresh_theme()`, `set_overlay_scrollbar(scrollbar, first, last)` | |

### Text that wraps to the window width (`ui.layout`)

Never set a label's `wraplength` straight from a `<Configure>` event: the
new wrap changes the height, which can change the width again, and Tk then
re-lays out forever (the window freezes at some widths). Use
`layout.WrapGroup(page.px, width=..., minimum=120)`: `add(label,
reserved=0)` wraps at "width minus reserved", `update(width)` from the
`<Configure>` handler re-wraps with hysteresis (`layout.next_wraplength`:
narrows at once, widens only after 32 px more room).

### Speech language (`languages`)

`src/languages.py` describes each spoken language: its Vosk model, the
built-in command phrases, filler words, known mis-hearings, the "go to slide
N" words and a number parser. Command names ("Next slide") and the interface
stay English.

- `app.language` is the active `languages.Language`; `app.language.example`
  is a sample command for hints ("next slide", "próximo diapositivo").
- `app.builtin_commands` gives the help rows of the active language.
- `app.set_setting("language", code)` switches the engine tables and the
  grammar, restarts a running capture with that language's model and emits
  `language`. When that model is missing no dialog opens: listening stops
  with `pending_start` set, the Download buttons (Settings, setup) call
  `show_model_dialog()`, and listening resumes after the install. During the
  first-run setup nothing is offered at startup either (`in_setup`).
- Text matching uses `languages.words()` (accented letters kept) and
  `languages.fold()` (accents optional), never an `[a-z]` pattern.

### Window resizing (`ui.layout.Settler`, `ui.live_resize`)

Every Tk widget is a native window on Windows, and resizing the main window
used to repaint each page about four times per step (0.6-1.4 s per step of
a drag). Two things keep it fast:

- `ui.live_resize.LiveResize` (set up by the shell) switches painting of the
  content area off (`WM_SETREDRAW`) while the window size changes and
  repaints it once, `RESIZE_SETTLE_MS + 80` ms after the last change. The
  sidebar stays live; moving the window does nothing.
- `ScrollFrame` and the Activity feed re-flow their content to the new width
  through `layout.Settler`: the first width applies at once, a burst of
  changes is applied once, `RESIZE_SETTLE_MS` (120 ms) after the last one.

A page with its own canvas or width-dependent drawing should do the same:
`settle = layout.Settler(widget, apply_width)` and
`widget.bind("<Configure>", lambda e: settle.push(e.width), add="+")`.

New reusable widgets: subclass `components.Themed`, call
`self._register_theme()` in `__init__` and implement `on_theme_changed()`.

## Icons (`ui.icons`)

Glyphs of the Windows icon font ("Segoe Fluent Icons" on Windows 11,
"Segoe MDL2 Assets" on Windows 10; same code points). Without either font
every icon falls back to a short text.

Names: `home commands activity settings menu back forward chevron_right
chevron_left chevron_down chevron_up more mic mic_off bluetooth headset
volume mute refresh play pause stop next previous slide notes check
completed warning error info help status_circle search add edit delete
cancel map download upload save open_folder copy clear filter update
keyboard text document speech power theme notification window shield lightning
profile`.

| Function | Returns |
|---|---|
| `icons.make_label(parent, name, size=16, style=None, **opts)` | ttk.Label with the glyph (or the text fallback) |
| `icons.icon_font(widget, size=16)` | font tuple for glyph text (Canvas `create_text`, labels) or None |
| `icons.text_for(widget, name)` | glyph or fallback text |
| `icons.image(widget, name, size=16, color)` | Tk PhotoImage of the glyph (for `ttk.Button(image=..., compound="left")`), cached, or None |
| `icons.glyph(name)`, `icons.fallback(name)` | raw code point / text |

Add icons by code point to `ICONS` (write `"\uE720"` escapes, never the raw
private-use character; a test checks it).

## Running and smoke-testing a page in isolation

```python
# scratch script (not in the repo); run with the repo's venv
import os, sys, tkinter as tk
sys.path.insert(0, r"<repo>\src")
os.environ.setdefault("PPVC_NO_POWERPOINT", "1")      # never touch PowerPoint
os.environ.setdefault("PPVC_DATA_DIR", r"<empty temp folder>")
from ui import app as ui_app, theme
from ui.pages.home import HomePage

theme.init_dpi_awareness()
root = tk.Tk()
app = ui_app.App(root)            # no services: no tray, no hotkey, no worker
app.devices.refresh()             # fills app.devices.entries (start_services does it too)
theme.apply(root, "dark")
page = HomePage(root, app); page.pack(fill="both", expand=True); page.show()
app.emit("state", "listening")    # fake events
app.emit("slide", {"slide": 3, "total": 12, "title": "Intro", "next_title": "",
                   "notes": "Hello", "black": False, "white": False})
root.mainloop()
```

Fake the engine with `app.on_engine_event(engine_events.Heard("next slide"))`
(then `CommandRan("Next slide")`), put text for the engine log on
`app.log_queue`, and call `app.start_services()` to run the full poll loop (it also starts
the tray and the F8 listener). If Tk cannot find its library in a venv set
`TCL_LIBRARY`/`TK_LIBRARY` to the base Python's `tcl\tcl8.6` / `tcl\tk8.6`.
Screenshots: `PrintWindow` via pywin32 on `GetParent(root.winfo_id())`
works even when the window is covered.

Run the unit tests with `python -m pytest -q tests` (no display needed).
