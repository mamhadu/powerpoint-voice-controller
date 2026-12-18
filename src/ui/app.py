"""Application controller: everything that is not a page.

The App owns the engine hooks, the recognition worker thread, the speech
model check and download dialog, settings, tray, F8 listener, slide
monitor, update check, device list, aliases/custom commands, the activity
feed and shutdown. Pages talk to it through the small API documented in
docs/UI_ARCHITECTURE.md and get told about changes through events:

    sub = app.subscribe("state", callback)     # callback(payload)
    sub.cancel()

THREADING: every App method and every event callback runs on the Tk thread.
Worker threads (recognition, tray, slide monitor, update check, engine
hooks) only call app.post(func, *args), which queues FUNC for the Tk thread;
poll() drains that queue every POLL_MS. Never call powerpoint.* on the Tk
thread (COM calls can block for about 2 s).
"""
import collections
import datetime
import os
import queue
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox

import app_log
import app_reset
import command_map
import feedback
import gui_logic
import languages
import model_manager
import power_point_voice_controller as engine
import powerpoint
import profile_io
import settings as settings_store
import theme as win_theme
import updater
import user_aliases
from _version import __version__
from command_dialog import CommandEditorDialog, ImportModeDialog
from model_dialog import ModelDownloadDialog
from overlay import FlashOverlay
from slide_monitor import SlideMonitor
from ui import components
from ui import theme as ui_theme
from ui.events import EventBus

log = app_log.get(__name__)

DEFAULT_DEVICE_LABEL = "Windows default recording device"

POLL_MS = 100
DEVICE_RETRY_SECONDS = 3.0    # re-scan while the chosen device is absent
THEME_CHECK_SECONDS = 5.0     # follow the Windows theme when set to "system"
SLIDE_POLL_SECONDS = 1.0      # powerpoint.state() on a background thread
FLASH_WAIT_MS = 700           # wait this long for the new slide position
LOG_MAX_LINES = 5000

# Every event the App emits, with its payload (see docs/UI_ARCHITECTURE.md).
EVENTS = (
    "state",             # str: App state (gui_logic.APP_*), on change
    "devices",           # list[DeviceEntry]: after a refresh/selection
    "activity",          # ActivityRecord: created or updated
    "activity_cleared",  # None
    "unrecognised",      # int: unread "not understood" count
    "log",               # LogEntry(stamp, text, tag): one engine log line
    "log_cleared",       # None
    "slide",             # dict | None: normalized slideshow state
    "command",           # dict(name=..., time=...): a command ran
    "heard",             # str: last recognised text
    "settings",          # str | None: changed attribute (None = reloaded)
    "storage",           # None: a speech model was deleted (sizes changed)
    "language",          # languages.Language: the speech language changed
    "theme",             # "light" | "dark": after the theme was applied
    "update_available",  # UpdateInfo | None (None = banner dismissed)
    "update_check",      # dict(info=..., manual=bool, message=str)
    "model",             # dict(installed=bool)
    "aliases",           # None: the alias list changed
    "commands",          # None: the custom command list changed
    "profile",           # dict(ok=bool, message=str): import/export result
    "navigate",          # str: page key requested by app.navigate()
    "window",            # bool: window shown (True) / hidden (False)
    "quit",              # None: the app is shutting down
)

LogEntry = collections.namedtuple("LogEntry", "stamp text tag")


class App:
    """Non-visual controller. Create with App(root, log_queue), build the
    shell, then call start_services()."""

    def __init__(self, root, log_queue=None):
        self.root = root
        self.log_queue = log_queue if log_queue is not None else queue.Queue()
        self.bus = EventBus()
        self.app_name = engine.APP_NAME
        self.version = __version__

        self.settings = settings_store.load()
        feedback.set_enabled(self.settings.sound_enabled)
        # Spoken language first: it decides the commands and which model
        # counts as installed.
        engine.set_language(self.settings.language)

        # Recognition worker
        self.model = None
        self.model_language = None          # language code of self.model
        self.restart_pending = False        # restart after a language change
        self.resetting = False              # reset_app(): never write again
        self.pending_delete = None          # language code, after stopping
        self.worker = None
        self.loading = False                 # worker loading model/device
        self.state = gui_logic.APP_STOPPED

        # Devices: entries for the picker; the worker reads selected_device
        self.devices = []
        self.device_index = 0
        self.selected_device = gui_logic.remembered_device(
            self.settings.last_device_name, self.settings.last_device_hostapi)
        self.selected_lock = threading.Lock()

        # Activity and log
        self.activity_log = gui_logic.ActivityLog()
        self.misheard = gui_logic.MisheardLog()
        self.log_lines = collections.deque(maxlen=LOG_MAX_LINES)
        self.last_heard = ""
        self.last_command = None          # dict(name, time) or None

        # Slideshow readout
        self.slide_state = None
        self.pending_flash = None
        self.pending_flash_after = None

        # Misc
        self.ui_queue = queue.Queue()
        self.update_info = None
        self.window_visible = True
        self.theme_name = win_theme.resolve_theme(self.settings.theme)
        self.overlay = None
        self.tray = None
        self.slide_monitor = None
        self.listener = None
        self.quitting = False
        self.services_started = False
        self.last_tray_state = None
        self.last_device_scan = time.monotonic()
        self.device_rescan_running = False
        self.last_theme_check = time.monotonic()

        try:
            model_manager.cleanup_partial_files()
        except OSError as exc:
            print(f"[WARNING] Could not clean up old download files: {exc}")
        self.model_missing = not model_manager.is_installed()
        self.model_dialog = None
        self.pending_start = False
        self.command_dialog = None

        # Custom commands: matched by the engine and added to the grammar.
        command_map.register(engine)
        engine.device_chooser = self.choose_device_for_engine
        engine.on_command = self.on_engine_command
        engine.on_unmatched = self.on_engine_unmatched

    # ========================================================
    # Events and cross-thread posting
    # ========================================================

    def subscribe(self, event, callback):
        """Register callback(payload) for EVENT; returns a Subscription
        (call .cancel() to unsubscribe). Tk thread only."""
        return self.bus.subscribe(event, callback)

    def unsubscribe(self, subscription_or_event, callback=None):
        return self.bus.unsubscribe(subscription_or_event, callback)

    def emit(self, event, payload=None):
        """Call the listeners of EVENT now (Tk thread only)."""
        return self.bus.emit(event, payload)

    def post(self, func, *args):
        """Run func(*args) on the Tk thread (safe from any thread)."""
        self.ui_queue.put((func, args))

    def post_event(self, event, payload=None):
        """emit() from any thread (delivered on the Tk thread)."""
        self.post(self.emit, event, payload)

    def _drain_ui_queue(self):
        for _ in range(100):
            try:
                func, args = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                func(*args)
            except Exception as exc:
                log.warning("App._drain_ui_queue failed", exc_info=True)
                print(f"[ERROR] {exc}")

    # ========================================================
    # Startup
    # ========================================================

    def start_services(self):
        """Start tray, slide monitor, polling, update check and auto-start.

        Call once, after the shell (window content) has been built."""
        if self.services_started:
            return
        self.services_started = True

        self.overlay = FlashOverlay(self.root, ui_theme.palette())
        self.listener = engine.start_hotkey_listener()
        self.refresh_devices()
        self.create_tray()

        self.slide_monitor = SlideMonitor(
            powerpoint.state,
            lambda state, forced: self.post(self.on_slide_state, state,
                                            forced),
            interval=SLIDE_POLL_SECONDS,
        )
        self.slide_monitor.start()

        self.root.bind("<Map>", self._on_map_unmap, add="+")
        self.root.bind("<Unmap>", self._on_map_unmap, add="+")
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self._poll()

        if self.settings.check_updates:
            self.check_updates(manual=False)

        if self.settings.start_minimized:
            self.hide_window()

        self._start_or_offer_model()

    def _start_or_offer_model(self):
        """At startup: auto-start, or offer the model download when missing.

        During the first-run setup (also after a reset) nothing is offered:
        the setup lets the user choose the language first."""
        if self.model_missing:
            # Auto-start resumes once the model has been downloaded.
            self.pending_start = self.settings.auto_start
            if self.in_setup:
                print("[INFO] No speech model installed yet; choose a "
                      "language in the setup.")
            else:
                self.root.after(300, self.show_model_dialog)
        elif self.settings.auto_start:
            self.start()

    # ========================================================
    # Settings and theme
    # ========================================================

    def save_settings(self):
        """Write app.settings to disk. Returns True on success."""
        if self.resetting:
            return False          # the data folder is being erased
        ok = settings_store.save(self.settings)
        if not ok:
            print("[WARNING] Could not save settings.")
        return ok

    def set_setting(self, attribute, value):
        """Change one setting, save it, apply its side effects and emit
        "settings" with the attribute name."""
        setattr(self.settings, attribute, value)
        self.save_settings()
        if attribute == "sound_enabled":
            feedback.set_enabled(bool(value))
        elif attribute == "theme":
            self.apply_theme()
        elif attribute == "language":
            self._apply_language()
        self.emit("settings", attribute)

    @property
    def in_setup(self):
        """True until the first-run setup was finished or skipped."""
        return not self.settings.onboarding_done

    @staticmethod
    def any_model_installed():
        """True when a speech model of any language is installed."""
        return any(status["path"] is not None
                   for status in model_manager.installed_models())

    @property
    def language(self):
        """The active speech language (languages.Language)."""
        return languages.current()

    @property
    def builtin_commands(self):
        """Help rows (phrase, meaning) for the active language."""
        return gui_logic.builtin_commands(self.language.code)

    def _apply_language(self):
        """Switch commands, grammar and model to settings.language.

        A running capture is restarted with the new model. When that model is
        not installed yet nothing pops up: listening stops, the Download
        buttons (Settings, setup) fetch the model, and listening resumes once
        it is installed."""
        was_running = self.is_running()
        language = engine.set_language(self.settings.language)
        print(f"[VOICE] Speech language: {language.name}")
        self.model_missing = not model_manager.is_installed()
        self.emit("language", language)
        self.emit("model", {"installed": not self.model_missing})
        if self.model_missing:
            if was_running:
                self.stop()
            self.restart_pending = False
            self.pending_start = was_running
            print(f"[INFO] The {language.name} speech model is not installed; "
                  "download it in Settings.")
        elif was_running:
            self.restart_pending = True
            self.stop()
            self._restart_when_stopped()

    def _restart_when_stopped(self):
        if self.quitting or not self.restart_pending:
            return
        if self.is_running():
            self.root.after(100, self._restart_when_stopped)
            return
        self.restart_pending = False
        self.start()

    def reload_settings(self):
        """Re-read settings.json into the same app.settings object (after a
        profile import) and emit "settings" with None."""
        fresh = settings_store.load()
        old_language = self.settings.language
        for name, value in vars(fresh).items():
            setattr(self.settings, name, value)
        feedback.set_enabled(self.settings.sound_enabled)
        self.apply_theme()
        if self.settings.language != old_language:
            self._apply_language()

        device = gui_logic.remembered_device(
            self.settings.last_device_name, self.settings.last_device_hostapi)
        with self.selected_lock:
            changed = (
                (device is None) != (self.selected_device is None)
                or (device is not None and gui_logic.device_key(device)
                    != gui_logic.device_key(self.selected_device))
            )
            self.selected_device = device
        if changed:
            self.refresh_devices()
            if self.is_running():
                engine.device_selection_requested.set()
        self.emit("settings", None)

    def apply_theme(self, force=False):
        """Apply the theme chosen in settings (system/light/dark)."""
        name = win_theme.resolve_theme(self.settings.theme)
        if name == self.theme_name and not force and ui_theme.current() == name:
            return
        self.theme_name = name
        ui_theme.apply(self.root, name)
        components.refresh_theme()
        if self.overlay is not None:
            self.overlay.set_colors(ui_theme.palette())
        self.emit("theme", name)

    def legacy_colors(self):
        """Flat colour dict for the Toplevel dialogs."""
        return win_theme.palette(self.theme_name)

    # ========================================================
    # State
    # ========================================================

    def is_running(self):
        return self.worker is not None and self.worker.is_alive()

    @property
    def voice_enabled(self):
        return engine.recognition_enabled.is_set()

    @property
    def audio_state(self):
        return engine.audio_state

    def compute_state(self):
        running = self.is_running()
        if running and self.loading:
            return gui_logic.APP_STARTING
        return gui_logic.app_state(
            running, engine.audio_state, self.voice_enabled,
            model_missing=self.model_missing,
        )

    @property
    def state_text(self):
        return gui_logic.app_state_text(self.state)

    def audio_level(self):
        """(linear peak level 0..1, ready). Cheap: call it from a timer."""
        ready = self.is_running() and engine.audio_state == engine.AUDIO_READY
        return (engine.get_audio_level() if ready else 0.0), ready

    # ========================================================
    # Run / stop / pause
    # ========================================================

    def toggle_running(self):
        if self.is_running():
            self.stop()
        else:
            self.start()

    def start(self):
        """Start listening (offers the model download when it is missing)."""
        if self.is_running() or self.quitting:
            return

        if self.model_language != self.language.code:
            self.model = None          # loaded for another language
        if self.model is None and not model_manager.is_installed():
            self.model_missing = True
            self.pending_start = True
            self.show_model_dialog()
            return

        self.model_missing = False
        engine.stop_event.clear()
        engine.device_selection_requested.clear()
        engine.set_audio_state(engine.AUDIO_NONE)
        self.loading = True
        self.worker = threading.Thread(target=self._run_worker, daemon=True,
                                       name="recognition")
        self.worker.start()
        self._update_state()

    def stop(self):
        """Stop listening (the worker exits within about a second)."""
        engine.stop_event.set()

    def toggle_pause(self):
        """Pause/resume voice commands (same as F8)."""
        if engine.recognition_enabled.is_set():
            engine.recognition_enabled.clear()
            print("[VOICE] Recognition DISABLED")
        else:
            engine.recognition_enabled.set()
            print("[VOICE] Recognition ENABLED")
        self._update_state()

    def _run_worker(self):
        # WASAPI callback streams only open from a thread that has
        # initialised COM (the main thread already has).
        com_ready = False
        try:
            import pythoncom
            pythoncom.CoInitialize()
            com_ready = True
        except Exception as exc:
            log.warning("App._run_worker failed", exc_info=True)
            print(f"[WARNING] COM initialisation failed: {exc}")

        try:
            if self.model is None or self.model_language != self.language.code:
                print("[INFO] Loading speech recognition model...")
                code = self.language.code
                self.model = engine.load_model()
                self.model_language = code
            self.loading = False
            device = self.choose_device_for_engine()
            if device is not None:
                engine.run_audio_recognition(self.model, device)
        except model_manager.ModelMissingError:
            print("[INFO] The speech recognition model is not installed.")
            self.post(self.on_model_missing)
        except Exception as exc:
            log.warning("App._run_worker failed", exc_info=True)
            print(f"[ERROR] {exc}")
        finally:
            self.loading = False

        if com_ready:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                log.debug("App._run_worker failed", exc_info=True)
                pass
        print("[INFO] Capture stopped.")

    # ========================================================
    # Devices
    # ========================================================

    def refresh_devices(self, rescan=True):
        """Re-scan the recording devices and emit "devices".

        RESCAN makes PortAudio re-read the device list first (about 80 ms,
        skipped while listening), so a microphone connected since the app
        started shows up."""
        if rescan:
            engine.rescan_devices()
        try:
            devices = engine.get_all_input_devices()
        except Exception as exc:
            log.warning("App.refresh_devices failed", exc_info=True)
            print(f"[ERROR] Could not list devices: {exc}")
            devices = []
        default = None
        try:
            default = engine.get_default_input_device()
        except Exception:
            log.debug("App.refresh_devices failed", exc_info=True)
            pass
        with self.selected_lock:
            selected = self.selected_device

        self.devices, self.device_index = gui_logic.build_device_entries(
            devices, default, selected, DEFAULT_DEVICE_LABEL,
            engine.is_bluetooth_device,
        )
        self._set_selected(self.device_index, save=False)
        self.last_device_scan = time.monotonic()
        self.emit("devices", self.devices)

    def _rescan_devices_in_background(self):
        """Re-read the device list off the Tk thread, then refresh."""
        self.device_rescan_running = True

        def work():
            try:
                engine.rescan_devices()
            finally:
                self.post(finish)

        def finish():
            self.device_rescan_running = False
            if not self.quitting:
                self.refresh_devices(rescan=False)

        threading.Thread(target=work, name="device-rescan",
                         daemon=True).start()

    def _set_selected(self, index, save):
        if index < 0 or index >= len(self.devices):
            index = 0
        self.device_index = index
        device = self.devices[index].device if self.devices else None
        with self.selected_lock:
            self.selected_device = device  # None = Windows default
        if save:
            self.settings.last_device_name = device["name"] if device else ""
            self.settings.last_device_hostapi = (
                device["hostapi"] if device else "")
            self.save_settings()

    def select_device(self, index):
        """Use app.devices[INDEX] (0 = Windows default), save it and switch
        the running recogniser to it."""
        self._set_selected(index, save=True)
        if self.is_running():
            print("[DEVICE] Switching recording device...")
            engine.device_selection_requested.set()
        self.emit("devices", self.devices)

    @property
    def selected_entry(self):
        if 0 <= self.device_index < len(self.devices):
            return self.devices[self.device_index]
        return None

    @staticmethod
    def is_bluetooth(entry):
        """True when a DeviceEntry is a Bluetooth microphone."""
        device = getattr(entry, "device", None)
        if not device:
            return False
        try:
            return bool(engine.is_bluetooth_device(device["name"]))
        except Exception:
            log.debug("App.is_bluetooth failed", exc_info=True)
            return False

    def selected_is_absent(self):
        entry = self.selected_entry
        return entry is not None and not entry.connected

    def choose_device_for_engine(self):
        """Called on the worker thread whenever the engine needs a device.
        Blocks until the chosen device is available (or the user stops);
        never falls back to another device."""
        announced = False
        while not engine.stop_event.is_set():
            engine.rescan_devices()     # see a microphone connected meanwhile
            with self.selected_lock:
                selected = self.selected_device
            if selected is not None:
                device = engine.refresh_device(selected)
            else:
                device = engine.get_default_input_device()
            if device is not None:
                return device
            engine.set_audio_state(engine.AUDIO_NONE)
            if not announced:
                print("[DEVICE] No recording device available. Waiting...")
                announced = True
            engine.stop_event.wait(1.0)
        return None

    # ========================================================
    # Speech model
    # ========================================================

    def on_model_missing(self):
        self.model_missing = True
        self.pending_start = True
        self.emit("model", {"installed": False})
        self.show_model_dialog()

    def show_model_dialog(self):
        """Show the download dialog (or bring it to the front)."""
        if self.quitting:
            return
        if self.model_dialog is not None:
            try:
                self.model_dialog.top.deiconify()
                self.model_dialog.top.lift()
            except tk.TclError:
                pass
            return
        if model_manager.is_installed():
            self._on_model_installed(None)
            return
        if not self.window_visible or self.root.state() == "withdrawn":
            self.show_window()
        self.model_dialog = ModelDownloadDialog(
            self.root, self.post, self.legacy_colors(),
            on_installed=self._on_model_installed,
            on_closed=self._on_model_dialog_closed,
            dark=self.theme_name == "dark",
        )

    def _on_model_installed(self, path):
        self.model_dialog = None
        self.model_missing = False
        if path is not None:
            print(f"[INFO] Speech model installed in {path}")
        self.emit("model", {"installed": True})
        if self.pending_start:
            self.pending_start = False
            self.start()

    def _on_model_dialog_closed(self):
        self.model_dialog = None
        self.pending_start = False
        self.model_missing = not model_manager.is_installed()
        if self.model_missing:
            print("[INFO] Speech model not installed. Press Start to "
                  "download it.")
        self.emit("model", {"installed": not self.model_missing})

    # ========================================================
    # Slideshow readout (SlideMonitor thread -> post -> Tk thread)
    # ========================================================

    def on_slide_state(self, state, forced=False):
        self.slide_state = state
        self.emit("slide", state)
        if forced and self.pending_flash is not None:
            self._show_pending_flash(state)

    def _show_pending_flash(self, state):
        name, self.pending_flash = self.pending_flash, None
        if self.pending_flash_after is not None:
            try:
                self.root.after_cancel(self.pending_flash_after)
            except tk.TclError:
                pass
            self.pending_flash_after = None
        if name is not None and self.overlay is not None:
            self.overlay.show_command(name, state,
                                      self.settings.overlay_position)

    def preview_toast(self):
        """Show a sample command toast at the chosen overlay position
        (Settings page preview). False before start_services()."""
        if self.overlay is None:
            return False
        self.overlay.show_command("Next slide", {"slide": 4, "total": 12},
                                  self.settings.overlay_position)
        return True

    def _flash_timeout(self):
        # No fresh slide position in time: flash the name alone.
        self.pending_flash_after = None
        if self.pending_flash is not None:
            self._show_pending_flash(None)

    # ========================================================
    # Engine hooks (daemon threads: only queue here)
    # ========================================================

    def on_engine_command(self, name):
        self.post(self._handle_command, name)

    def on_engine_unmatched(self, text):
        self.post(self._handle_unmatched, text)

    def _handle_command(self, name):
        feedback.play_success()
        if self.slide_monitor is not None:
            self.slide_monitor.poke()   # also updates the readout
        self.last_command = {"name": name, "time": time.time()}
        self.emit("command", self.last_command)
        if self.settings.flash_enabled and self.overlay is not None:
            # Flash once the new position has been read (or after a short
            # wait), e.g. "Next slide · 8/24".
            self.pending_flash = name
            if self.pending_flash_after is None:
                self.pending_flash_after = self.root.after(
                    FLASH_WAIT_MS, self._flash_timeout)

    def _handle_unmatched(self, text):
        self.misheard.add(text)
        record = self.activity_log.mark_unmatched(text)
        self.emit("activity", record)
        self.emit("unrecognised", self.unrecognised_count)

    # ========================================================
    # Activity feed and log
    # ========================================================

    @property
    def activity(self):
        """Utterance records (gui_logic.ActivityRecord), oldest first."""
        return self.activity_log.records()

    @property
    def unrecognised_count(self):
        """Unread "not understood" utterances (badge on Activity)."""
        return self.activity_log.unread_unrecognised

    def mark_activity_seen(self):
        if self.activity_log.unread_unrecognised:
            self.activity_log.mark_seen()
            self.emit("unrecognised", 0)

    def clear_activity(self):
        self.activity_log.clear()
        self.misheard.clear()
        self.emit("activity_cleared", None)
        self.emit("unrecognised", 0)

    def _handle_log_line(self, line):
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        tag = gui_logic.log_tag(line)
        entry = LogEntry(stamp, line, tag)
        self.log_lines.append(entry)

        if tag.startswith("recognized"):
            heard, _early = gui_logic.split_early(
                line[len(gui_logic.LOG_RECOGNIZED):])
            self.last_heard = heard
            self.emit("heard", heard)

        for record in self.activity_log.feed_line(line, self.voice_enabled):
            self.emit("activity", record)
        self.emit("log", entry)

    def clear_log(self):
        self.log_lines.clear()
        self.emit("log_cleared", None)

    def save_log(self, path=None):
        """Write the log to PATH (asks when None). Returns the path or None."""
        if path is None:
            path = filedialog.asksaveasfilename(
                parent=self.root, defaultextension=".txt",
                filetypes=[("Text files", "*.txt")],
                initialfile="voice_controller_log.txt",
            )
        if not path:
            return None
        with open(path, "w", encoding="utf-8") as handle:
            for entry in self.log_lines:
                handle.write(f"{entry.stamp}  {entry.text}\n")
        return path

    # ========================================================
    # Aliases
    # ========================================================

    @staticmethod
    def aliases():
        """{heard phrase: command phrase}."""
        return user_aliases.all_aliases()

    @staticmethod
    def command_choices():
        """Command phrases an alias can point to (built-in and custom)."""
        return engine.command_choices()

    def add_alias(self, phrase, target):
        """Map a heard PHRASE to command TARGET. Returns (ok, message)."""
        if not phrase:
            return False, "Select a heard phrase first."
        if not target:
            return False, "Choose the command it should trigger."
        try:
            heard = user_aliases.add_alias(phrase, target)
        except ValueError as exc:
            return False, str(exc)
        except OSError as exc:
            return False, f"Could not save the alias: {exc}"
        self.misheard.remove(phrase)
        self.emit("aliases", None)
        return True, f'Saved: "{heard}" now means "{target}".'

    def remove_alias(self, heard):
        try:
            user_aliases.remove_alias(heard)
        except (ValueError, OSError) as exc:
            return False, f"Could not remove the alias: {exc}"
        self.emit("aliases", None)
        return True, f'Removed the alias "{heard}".'

    # ========================================================
    # Custom commands
    # ========================================================

    @staticmethod
    def custom_commands():
        """Custom command dicts {"phrase", "name", "steps"}."""
        return command_map.all_commands()

    def open_command_editor(self, entry=None, on_saved=None):
        """Open the add (ENTRY None) / edit dialog. ON_SAVED(entry) runs
        after a save; "commands" is emitted too."""
        if self.command_dialog is not None and not self.command_dialog.closed:
            self.command_dialog.top.lift()
            return

        def saved(new_entry):
            self.emit("commands", None)
            if on_saved is not None:
                on_saved(new_entry)

        def closed():
            self.command_dialog = None

        self.command_dialog = CommandEditorDialog(
            self.root, self.legacy_colors(), on_saved=saved, entry=entry,
            dark=self.theme_name == "dark", on_closed=closed,
        )

    def remove_command(self, phrase, confirm=True):
        """Remove a custom command. Returns (ok, message); (False, "") when
        the user cancelled the confirmation."""
        if confirm and not messagebox.askyesno(
                "Remove command", f'Remove the command "{phrase}"?',
                parent=self.root):
            return False, ""
        try:
            command_map.remove_command(phrase)
        except OSError as exc:
            return False, f"Could not remove the command: {exc}"
        self.emit("commands", None)
        return True, f'Removed the command "{phrase}".'

    # ========================================================
    # Storage and reset
    # ========================================================

    @staticmethod
    def installed_models():
        """model_manager.installed_models(): one status dict per language."""
        return model_manager.installed_models()

    def delete_model(self, code, confirm=True):
        """Delete the downloaded speech model of language CODE.

        Listening in that language stops first. Returns (ok, message);
        (False, "") when the user cancelled the confirmation."""
        language = languages.get(code)
        status = model_manager.model_status(language)
        if not status["removable"]:
            return False, f"No downloaded {language.name} speech model to delete."
        megabytes = max(1, round(status["size"] / 1_000_000))
        active = code == self.language.code
        if confirm and not messagebox.askyesno(
                "Delete speech model",
                f"Delete the {language.name} speech model ({megabytes} MB)?\n\n"
                + ("Listening stops, and the model is downloaded again the "
                   "next time you start listening in this language."
                   if active else
                   "It is downloaded again the next time you choose this "
                   "language."),
                icon="warning", parent=self.root):
            return False, ""
        if active and self.is_running():
            self.pending_delete = code
            self.stop()
            self._delete_when_stopped()
            return True, f"Stopping, then deleting the {language.name} model..."
        return self._delete_model_now(code)

    def _delete_when_stopped(self):
        if self.quitting or self.pending_delete is None:
            return
        if self.is_running():
            self.root.after(100, self._delete_when_stopped)
            return
        code, self.pending_delete = self.pending_delete, None
        ok, message = self._delete_model_now(code)
        if not ok:
            messagebox.showerror("Delete speech model", message,
                                 parent=self.root)

    def _delete_model_now(self, code):
        language = languages.get(code)
        if self.model_language == code:
            self.model = None             # release it before deleting
            self.model_language = None
        try:
            deleted = model_manager.delete_model(language.model)
        except model_manager.ModelDeleteError as exc:
            return False, str(exc)
        self.model_missing = not model_manager.is_installed()
        self.emit("model", {"installed": not self.model_missing})
        self.emit("storage", None)
        if not deleted:
            return False, f"No downloaded {language.name} speech model to delete."
        print(f"[INFO] Deleted the {language.name} speech model.")
        return True, f"Deleted the {language.name} speech model."

    def reset_app(self, confirm=True):
        """Erase all settings, aliases, custom commands and speech models,
        then close the app. The next start is like the first run.

        Returns (ok, message); (False, "") when cancelled. On success the
        window is gone when this returns."""
        if confirm and not messagebox.askyesno(
                "Reset the app",
                "Delete everything this app has stored and close it?\n\n"
                "- all settings\n"
                "- your aliases and custom commands\n"
                "- every downloaded speech model\n\n"
                "The next time you open the app it starts like the first "
                "time, with the setup and the model download. This cannot "
                "be undone. Export a profile on the Commands page first if "
                "you want to keep your commands.",
                icon="warning", default="no", parent=self.root):
            return False, ""

        self.resetting = True
        self.restart_pending = False
        self.pending_delete = None
        self.pending_start = False
        engine.stop_event.set()
        if self.model_dialog is not None:
            self.model_dialog.close(notify=False)   # cancels a download
            self.model_dialog = None
        if self.is_running():
            self.worker.join(timeout=3.0)
        self.model = None
        self.model_language = None

        logging_was_on = app_log.is_active()
        try:
            folder = app_reset.reset_all()
        except (app_reset.ResetError, OSError) as exc:
            if logging_was_on:
                app_log.setup()
            log.warning("Reset failed: %s", exc)
            self.resetting = False
            messagebox.showerror("Reset the app", str(exc), parent=self.root)
            return False, str(exc)

        messagebox.showinfo(
            "Reset the app",
            "Everything was deleted. The app closes now; the next time you "
            "open it, it starts like the first time.",
            parent=self.root)
        print(f"[INFO] App reset: deleted {folder}")
        self.quit()
        return True, "The app was reset."

    # ========================================================
    # Profiles
    # ========================================================

    @staticmethod
    def _profile_filetypes():
        return [
            ("Voice Controller profile", f"*{profile_io.PROFILE_EXTENSION}"),
            ("All files", "*.*"),
        ]

    def _profile_result(self, ok, message):
        self.emit("profile", {"ok": ok, "message": message})
        return ok, message

    def export_profile(self, include_device=False):
        """Ask for a file and export. Returns (ok, message); also emits
        "profile". (False, "") when cancelled."""
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Export profile",
            defaultextension=profile_io.PROFILE_EXTENSION,
            filetypes=self._profile_filetypes(),
            initialfile=gui_logic.default_profile_filename(
                profile_io.PROFILE_EXTENSION),
        )
        if not path:
            return False, ""
        path = gui_logic.ensure_profile_extension(
            path, profile_io.PROFILE_EXTENSION)
        try:
            saved = profile_io.export_profile(path,
                                              include_device=include_device)
        except OSError as exc:
            return self._profile_result(
                False, f"Could not export the profile: {exc}")
        return self._profile_result(True, f"Profile exported to {saved}")

    def import_profile(self):
        """Ask for a file, then Merge/Replace; the result arrives as a
        "profile" event (settings/aliases/commands events follow)."""
        path = filedialog.askopenfilename(
            parent=self.root, title="Import profile",
            filetypes=self._profile_filetypes(),
        )
        if not path:
            return
        try:
            profile = profile_io.read_profile(path, strict=False)
        except profile_io.ProfileError as exc:
            self._profile_result(False, str(exc))
            messagebox.showerror("Import profile", str(exc), parent=self.root)
            return
        ImportModeDialog(
            self.root, self.legacy_colors(),
            gui_logic.profile_preview_text(profile, os.path.basename(path)),
            on_choice=lambda mode, device: self._run_import(path, mode,
                                                            device),
            offer_device=gui_logic.profile_has_device(profile),
            dark=self.theme_name == "dark",
        )

    def _run_import(self, path, mode, include_device):
        try:
            summary = profile_io.import_profile(
                path, mode=mode, include_device=include_device)
        except (profile_io.ProfileError, OSError) as exc:
            message = (str(exc) if isinstance(exc, profile_io.ProfileError)
                       else f"The profile could not be imported: {exc}")
            self._profile_result(False, message)
            messagebox.showerror("Import profile", message, parent=self.root)
            return
        self.reload_settings()
        self.emit("aliases", None)
        self.emit("commands", None)
        self._profile_result(not summary.errors,
                             f"Profile imported ({mode}).")
        messagebox.showinfo("Profile imported", summary.text(),
                            parent=self.root)

    # ========================================================
    # Updates
    # ========================================================

    def check_updates(self, manual=False):
        """Check GitHub on a thread; emits "update_check" (and
        "update_available" when a newer release exists)."""
        def work():
            try:
                info = updater.check_latest(__version__)
            except Exception:
                log.debug("App.check_updates.work failed", exc_info=True)
                info = None
            self.post(self._on_update_result, info, manual)

        threading.Thread(target=work, daemon=True, name="update").start()

    def _on_update_result(self, info, manual):
        if info is not None:
            self.update_info = info
            self.emit("update_available", info)
        self.emit("update_check", {
            "info": info, "manual": manual,
            "message": gui_logic.update_check_message(info, __version__),
        })

    def open_update_download(self):
        if self.update_info is not None and self.update_info.html_url:
            webbrowser.open(self.update_info.html_url)

    def dismiss_update(self):
        self.emit("update_available", None)

    # ========================================================
    # Navigation, window and tray
    # ========================================================

    def navigate(self, page_key):
        """Ask the shell to show a page ("home", "commands", ...)."""
        self.emit("navigate", page_key)

    def create_tray(self):
        try:
            from tray import TrayController

            self.tray = TrayController(
                self._tray_title(),
                callbacks={
                    "toggle_window": lambda: self.post(self.toggle_window),
                    "toggle_voice": lambda: self.post(self.toggle_pause),
                    "toggle_listening": lambda: self.post(
                        self.toggle_running),
                    "quit": lambda: self.post(self.quit),
                },
                state_getters={
                    "window_visible": lambda: self.window_visible,
                    "voice_enabled": engine.recognition_enabled.is_set,
                    "listening": self.is_running,
                    "can_pause": self.is_running,
                },
            )
            self.tray.start()
        except Exception as exc:
            log.warning("App.create_tray failed", exc_info=True)
            self.tray = None
            print(f"[WARNING] System tray unavailable: {exc}")

    def _tray_title(self):
        return gui_logic.tray_tooltip(
            engine.APP_NAME, __version__, self.is_running(),
            engine.recognition_enabled.is_set(), engine.audio_state,
            self.slide_state,
        )

    def _update_tray(self):
        if self.tray is None:
            return
        color = gui_logic.app_state_tray_color(self.state)
        title = self._tray_title()
        key = (color, title, self.window_visible)
        if key == self.last_tray_state:
            return
        self.last_tray_state = key
        self.tray.update(color, title)
        self.tray.refresh_menu()

    def _on_map_unmap(self, event):
        if event.widget is self.root:
            visible = event.type == tk.EventType.Map
            if visible != self.window_visible:
                self.window_visible = visible
                self.emit("window", visible)

    def show_window(self):
        self.root.deiconify()
        self.window_visible = True
        self.emit("window", True)

    def hide_window(self):
        if self.tray is not None:
            self.root.withdraw()
        else:
            self.root.iconify()
        self.window_visible = False
        self.emit("window", False)

    def toggle_window(self):
        if self.window_visible and self.root.state() != "withdrawn":
            self.hide_window()
        else:
            self.show_window()

    def on_close(self):
        if self.settings.minimize_to_tray and self.tray is not None:
            self.hide_window()
        else:
            self.quit()

    def quit(self):
        """Stop everything and destroy the window."""
        if self.quitting:
            return
        self.quitting = True
        engine.on_command = None
        engine.on_unmatched = None
        engine.stop_event.set()

        if self.model_dialog is not None:
            self.model_dialog.close(notify=False)   # cancels a download
            self.model_dialog = None
        if self.slide_monitor is not None:
            self.slide_monitor.stop()
        if self.is_running():
            self.worker.join(timeout=2.0)
        if self.tray is not None:
            self.tray.stop()
        if self.listener is not None:
            try:
                self.listener.stop()
            except Exception:
                log.debug("App.quit failed", exc_info=True)
                pass
        self.emit("quit", None)
        self.bus.clear()
        if self.overlay is not None:
            self.overlay.destroy()
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    # ========================================================
    # Poll loop (Tk thread)
    # ========================================================

    def _update_state(self):
        state = self.compute_state()
        if state != self.state:
            self.state = state
            self.emit("state", state)

    def _poll(self):
        if self.quitting:
            return

        for _ in range(200):
            try:
                line = self.log_queue.get_nowait()
            except queue.Empty:
                break
            try:
                self._handle_log_line(line)
            except Exception as exc:
                log.warning("App._poll failed", exc_info=True)
                print(f"[ERROR] Log line handling failed: {exc}")

        self._drain_ui_queue()
        for record in self.activity_log.expire():
            self.emit("activity", record)

        self._update_state()
        self._update_tray()

        now = time.monotonic()
        # While the remembered microphone is unplugged, keep looking for it
        # so the picker flips from "(not connected)" to normal.
        if (self.selected_is_absent() and not self.device_rescan_running
                and now - self.last_device_scan >= DEVICE_RETRY_SECONDS):
            self.last_device_scan = now
            self._rescan_devices_in_background()

        if (self.settings.theme == "system"
                and now - self.last_theme_check >= THEME_CHECK_SECONDS):
            self.last_theme_check = now
            if win_theme.resolve_theme("system") != self.theme_name:
                self.apply_theme()

        self.root.after(POLL_MS, self._poll)


def _report_callback_exception(kind, value, traceback):
    """Errors in Tk callbacks: into the log file and the engine log."""
    log.error("Error in a window callback", exc_info=(kind, value, traceback))
    print(f"[ERROR] {kind.__name__}: {value}")


def run(log_queue=None):
    """Create the window, the App and the shell, then run the Tk loop."""
    from ui.shell import Shell

    ui_theme.init_dpi_awareness()
    root = tk.Tk()
    root.report_callback_exception = _report_callback_exception
    app = App(root, log_queue)
    ui_theme.apply(root, app.theme_name)
    Shell(root, app)
    app.start_services()
    root.mainloop()
    return app
