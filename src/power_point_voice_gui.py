import os
import sys
import queue
import threading
import datetime
import time
import webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# ------------------------------------------------------------
# Redirect stdout/stderr BEFORE the engine prints anything.
# (A windowed exe has no console, so sys.stdout may be None.)
# ------------------------------------------------------------

log_queue = queue.Queue()


class QueueWriter:
    def __init__(self):
        self._buffer = ""

    def write(self, text):
        if not text:
            return 0
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            log_queue.put(line)
        return len(text)

    def flush(self):
        pass

    def isatty(self):
        return False


sys.stdout = QueueWriter()
sys.stderr = QueueWriter()

# The engine registers the alias target validator when it is imported,
# so it must be imported before user_aliases is used.
import power_point_voice_controller as engine  # noqa: E402
import user_aliases  # noqa: E402
import settings as settings_store  # noqa: E402
import feedback  # noqa: E402
import updater  # noqa: E402
import gui_logic  # noqa: E402
import theme  # noqa: E402
import model_manager  # noqa: E402
import powerpoint  # noqa: E402
import command_map  # noqa: E402
import command_editor  # noqa: E402
import profile_io  # noqa: E402
from overlay import FlashOverlay  # noqa: E402
from slide_monitor import SlideMonitor  # noqa: E402
from model_dialog import ModelDownloadDialog  # noqa: E402
from command_dialog import CommandEditorDialog, ImportModeDialog  # noqa: E402
from _version import __version__  # noqa: E402


DEFAULT_LABEL = "Windows default recording device"

COMMAND_HELP = gui_logic.BUILTIN_COMMANDS

POLL_MS = 100
METER_MS = 66                 # about 15 updates per second
DEVICE_RETRY_SECONDS = 3.0    # re-scan while the chosen device is absent
THEME_CHECK_SECONDS = 5.0     # follow the Windows theme when set to "system"
SLIDE_POLL_SECONDS = 1.0      # powerpoint.state() on a background thread
FLASH_WAIT_MS = 700           # wait this long for the new slide position
METER_HEIGHT = 40
BAR_TOP, BAR_BOTTOM = 3, 19
METER_COLORS = {
    "ok": gui_logic.COLOR_GREEN,
    "warn": gui_logic.COLOR_AMBER,
    "hot": gui_logic.COLOR_RED,
}


class App:
    def __init__(self, root):
        self.root = root
        root.title(f"{engine.APP_NAME}  v{__version__}")
        root.geometry("840x800")
        root.minsize(700, 600)

        self.settings = settings_store.load()
        feedback.set_enabled(self.settings.sound_enabled)

        self.model = None
        self.worker = None
        self.devices = []
        self.device_entries = []
        # Stub {"name", "hostapi"} of the remembered device, or None for the
        # Windows default. Read by the worker thread (selected_lock).
        self.selected_device = gui_logic.remembered_device(
            self.settings.last_device_name,
            self.settings.last_device_hostapi,
        )
        self.selected_lock = threading.Lock()
        self.last_command = "-"

        # Callables posted from other threads, run on the Tk thread.
        self.ui_queue = queue.Queue()
        self.misheard = gui_logic.MisheardLog()
        self.update_info = None
        self.window_visible = True
        self.theme_name = "light"
        self.overlay = None
        self.tray = None
        self.quitting = False
        self.last_tray_state = None
        self.last_meter_state = None
        self.last_device_scan = time.monotonic()
        self.last_theme_check = time.monotonic()
        self.listboxes = []
        self.comboboxes = []

        # Slideshow readout (filled by the SlideMonitor thread via post()).
        self.slide_state = None
        self.pending_flash = None
        self.pending_flash_after = None

        # Speech model: download dialog and a start requested meanwhile.
        try:
            model_manager.cleanup_partial_files()
        except OSError as exc:
            print(f"[WARNING] Could not clean up old download files: {exc}")
        self.model_missing = not model_manager.is_installed()
        self.model_dialog = None
        self.pending_start = False

        self.command_dialog = None
        self.command_entries = []

        # Custom commands: matched by the engine and added to the grammar.
        command_map.register(engine)

        self.listener = engine.start_hotkey_listener()
        engine.device_chooser = self.choose_device_for_engine
        engine.on_command = self.on_engine_command
        engine.on_unmatched = self.on_engine_unmatched

        self.style = ttk.Style(root)
        self.set_window_icon()
        self.build_ui()
        self.overlay = FlashOverlay(root, theme.palette("light"))
        self.apply_theme()
        self.refresh_devices()
        self.refresh_alias_list()
        self.refresh_command_list()
        self.create_tray()

        self.slide_monitor = SlideMonitor(
            powerpoint.state,
            lambda state, forced: self.post(self.on_slide_state, state, forced),
            interval=SLIDE_POLL_SECONDS,
        )
        self.slide_monitor.start()

        root.bind("<Map>", self.on_map_unmap)
        root.bind("<Unmap>", self.on_map_unmap)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.poll()
        self.meter_tick()

        if self.settings.check_updates:
            self.check_updates_async(manual=False)

        if self.settings.start_minimized:
            self.hide_window()

        if self.model_missing:
            # Auto-start resumes once the model has been downloaded.
            self.pending_start = self.settings.auto_start
            self.root.after(300, self.show_model_dialog)
        elif self.settings.auto_start:
            self.start()

    # --------------------------------------------------------
    # Cross-thread helpers
    # --------------------------------------------------------

    def post(self, func, *args):
        """Run func(*args) on the Tk thread (safe from any thread)."""
        self.ui_queue.put((func, args))

    def drain_ui_queue(self):
        for _ in range(100):
            try:
                func, args = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                func(*args)
            except Exception as exc:
                print(f"[ERROR] {exc}")

    # --------------------------------------------------------
    # UI
    # --------------------------------------------------------

    def set_window_icon(self):
        try:
            self.root.iconbitmap(str(gui_logic.asset_path("icon.ico")))
            return
        except Exception:
            pass
        try:
            self.icon_image = tk.PhotoImage(
                file=str(gui_logic.asset_path("icon.png"))
            )
            self.root.iconphoto(True, self.icon_image)
        except Exception:
            pass

    def build_ui(self):
        notebook = ttk.Notebook(self.root)
        notebook.pack(fill="both", expand=True, padx=8, pady=8)

        control = ttk.Frame(notebook, padding=12)
        live = ttk.Frame(notebook, padding=8)
        commands = ttk.Frame(notebook, padding=12)
        unrecognised = ttk.Frame(notebook, padding=12)
        settings_tab = ttk.Frame(notebook, padding=12)
        notebook.add(control, text="Control")
        notebook.add(live, text="Live Capture")
        notebook.add(commands, text="Commands")
        notebook.add(unrecognised, text="Unrecognised")
        notebook.add(settings_tab, text="Settings")
        self.notebook = notebook

        self.build_control_tab(control)
        self.build_live_tab(live)
        self.build_commands_tab(commands)
        self.build_unrecognised_tab(unrecognised)
        self.build_settings_tab(settings_tab)

    def build_control_tab(self, control):
        # ---- Update banner (hidden until a newer release is found) ----
        self.banner = ttk.Frame(control, style="Banner.TFrame", padding=8)
        self.banner_text = tk.StringVar()
        ttk.Label(
            self.banner, textvariable=self.banner_text, style="Banner.TLabel"
        ).pack(side="left")
        ttk.Button(
            self.banner, text="Dismiss", command=self.dismiss_banner
        ).pack(side="right")
        ttk.Button(
            self.banner, text="Download", command=self.open_download
        ).pack(side="right", padx=8)

        device_box = ttk.LabelFrame(
            control, text="Recording device", padding=10
        )
        device_box.pack(fill="x")
        self.device_box = device_box

        self.device_var = tk.StringVar()
        self.device_combo = ttk.Combobox(
            device_box, textvariable=self.device_var, state="readonly"
        )
        self.device_combo.pack(side="left", fill="x", expand=True)
        self.device_combo.bind(
            "<<ComboboxSelected>>", self.on_device_changed
        )
        self.comboboxes.append(self.device_combo)

        ttk.Button(
            device_box, text="Refresh", command=self.refresh_devices
        ).pack(side="left", padx=(8, 0))

        buttons = ttk.Frame(control)
        buttons.pack(fill="x", pady=10)

        self.start_button = ttk.Button(
            buttons, text="Start", command=self.toggle_running
        )
        self.start_button.pack(side="left")

        self.pause_button = ttk.Button(
            buttons,
            text="Pause voice (F8)",
            command=self.toggle_recognition,
            state="disabled",
        )
        self.pause_button.pack(side="left", padx=8)

        # ---- Microphone sensitivity meter ----
        meter_box = ttk.LabelFrame(
            control, text="Microphone level", padding=10
        )
        meter_box.pack(fill="x")
        self.meter = tk.Canvas(
            meter_box, height=METER_HEIGHT, highlightthickness=0
        )
        self.meter.pack(fill="x")
        self.meter_trough = self.meter.create_rectangle(0, 0, 0, 0, width=0)
        self.meter_zone = self.meter.create_rectangle(0, 0, 0, 0, width=0)
        self.meter_bar = self.meter.create_rectangle(
            0, 0, 0, 0, width=0, fill=gui_logic.COLOR_GREEN
        )
        self.meter_bracket = self.meter.create_line(0, 0, 0, 0)
        self.meter_speech = self.meter.create_text(
            0, 0, text="speech", anchor="n", font=("Segoe UI", 8)
        )
        self.meter_quiet = self.meter.create_text(
            0, 0, text="quiet", anchor="nw", font=("Segoe UI", 8)
        )
        self.meter_loud = self.meter.create_text(
            0, 0, text="loud", anchor="ne", font=("Segoe UI", 8)
        )
        self.meter.bind("<Configure>", lambda _e: self.layout_meter())
        ttk.Label(
            meter_box,
            text=(
                "Shows how loud your microphone is (dB scale). While you "
                "speak the bar should reach the marked speech zone and stay "
                "out of the red. It stays empty when no device is listening."
            ),
            style="Muted.TLabel",
            wraplength=720,
        ).pack(anchor="w", pady=(4, 0))

        status_box = ttk.LabelFrame(control, text="Status", padding=10)
        status_box.pack(fill="x", pady=(10, 0))

        self.indicator = tk.Canvas(
            status_box, width=22, height=22, highlightthickness=0
        )
        self.indicator.grid(row=0, column=2, rowspan=3, padx=(30, 0))
        self.indicator_dot = self.indicator.create_oval(
            3, 3, 19, 19, fill=gui_logic.COLOR_GREY, outline="#555555"
        )
        self.indicator_text = tk.StringVar(value="No device")
        ttk.Label(status_box, textvariable=self.indicator_text).grid(
            row=0, column=3, rowspan=3, padx=(8, 0)
        )

        self.status_var = tk.StringVar(value="Stopped")
        self.heard_var = tk.StringVar(value="-")
        self.command_var = tk.StringVar(value="-")

        for row, (label, var) in enumerate((
            ("State:", self.status_var),
            ("Last heard:", self.heard_var),
            ("Last command:", self.command_var),
        )):
            ttk.Label(status_box, text=label).grid(
                row=row, column=0, sticky="w", padx=(0, 10), pady=2
            )
            ttk.Label(status_box, textvariable=var).grid(
                row=row, column=1, sticky="w", pady=2
            )

        # Packed from the bottom so they stay visible; the speaker notes
        # panel in between takes the remaining height.
        ttk.Label(
            control,
            text=(
                "While a slideshow runs, commands go straight to PowerPoint, "
                "even when another window is in front. Otherwise they are "
                "sent as key presses, only while PowerPoint is in front.  "
                "F8 pauses/resumes voice commands (also from the tray). "
                "Your own commands: Commands tab."
            ),
            wraplength=760, style="Muted.TLabel",
        ).pack(side="bottom", anchor="w")

        help_box = ttk.LabelFrame(
            control, text="Voice commands", padding=(10, 6)
        )
        help_box.pack(side="bottom", fill="x", pady=(10, 6))
        self.build_command_help(help_box, columns=2)

        self.build_slideshow_box(control)

    def build_command_help(self, parent, columns=1):
        """Built-in phrases and what they do, in COLUMNS column pairs."""
        rows = -(-len(COMMAND_HELP) // columns)
        for index, (phrase, meaning) in enumerate(COMMAND_HELP):
            row, pair = index % rows, index // rows
            ttk.Label(parent, text=f'"{phrase}"').grid(
                row=row, column=pair * 2, sticky="w", padx=(0, 10), pady=1
            )
            ttk.Label(parent, text=meaning, style="Muted.TLabel").grid(
                row=row, column=pair * 2 + 1, sticky="w", padx=(0, 24),
                pady=1,
            )

    def build_slideshow_box(self, control):
        box = ttk.LabelFrame(control, text="Slideshow", padding=10)
        box.pack(fill="both", expand=True, pady=(10, 0))

        head = ttk.Frame(box)
        head.pack(fill="x")
        self.slide_var = tk.StringVar(value=gui_logic.slide_readout(None))
        ttk.Label(
            head, textvariable=self.slide_var, font=("Segoe UI", 11, "bold")
        ).pack(side="left")
        self.show_notes_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            head, text="Show speaker notes", variable=self.show_notes_var,
            command=self.toggle_notes,
        ).pack(side="right")

        self.slide_title_var = tk.StringVar()
        ttk.Label(
            box, textvariable=self.slide_title_var, style="Muted.TLabel"
        ).pack(anchor="w")

        self.notes_frame = ttk.Frame(box)
        self.notes_frame.pack(fill="both", expand=True, pady=(6, 0))
        self.notes = tk.Text(
            self.notes_frame, height=4, wrap="word", state="disabled",
            font=("Segoe UI", 10), borderwidth=0, highlightthickness=1,
            padx=6, pady=4,
        )
        notes_scroll = ttk.Scrollbar(
            self.notes_frame, command=self.notes.yview
        )
        self.notes.config(yscrollcommand=notes_scroll.set)
        notes_scroll.pack(side="right", fill="y")
        self.notes.pack(side="left", fill="both", expand=True)
        self.set_notes(gui_logic.notes_text(None))

    def toggle_notes(self):
        if self.show_notes_var.get():
            self.notes_frame.pack(fill="both", expand=True, pady=(6, 0))
        else:
            self.notes_frame.pack_forget()

    def set_notes(self, text):
        if self.notes.get("1.0", "end-1c") == text:
            return
        self.notes.config(state="normal")
        self.notes.delete("1.0", "end")
        self.notes.insert("1.0", text)
        self.notes.config(state="disabled")
        self.notes.yview_moveto(0)

    def build_commands_tab(self, tab):
        ttk.Label(
            tab,
            text=(
                "Your own voice commands. Say the phrase and its steps run "
                "in order: slideshow actions, key presses or typed text. "
                "A phrase that equals a built-in one replaces it."
            ),
            wraplength=760,
        ).pack(anchor="w")

        frame, self.command_list = self.make_listbox(tab, 8)
        frame.pack(fill="both", expand=True, pady=6)
        self.command_list.bind("<Double-Button-1>",
                               lambda _e: self.edit_command())

        row = ttk.Frame(tab)
        row.pack(fill="x")
        ttk.Button(row, text="Add...", command=self.add_command).pack(
            side="left")
        ttk.Button(row, text="Edit...", command=self.edit_command).pack(
            side="left", padx=8)
        ttk.Button(row, text="Remove", command=self.remove_command).pack(
            side="left")

        self.command_status = tk.StringVar()
        self.command_status_label = ttk.Label(
            tab, textvariable=self.command_status
        )
        self.command_status_label.pack(anchor="w", pady=(6, 6))

        builtin = ttk.LabelFrame(
            tab, text="Built-in commands (always available)", padding=10
        )
        builtin.pack(fill="x")
        self.build_command_help(builtin, columns=1)

    def build_live_tab(self, live):
        text_frame = ttk.Frame(live)
        text_frame.pack(fill="both", expand=True)
        self.log = tk.Text(
            text_frame,
            state="disabled",
            wrap="word",
            font=("Consolas", 10),
            borderwidth=0,
            highlightthickness=1,
        )
        scroll = ttk.Scrollbar(text_frame, command=self.log.yview)
        self.log.config(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        self.log.tag_config("command", font=("Consolas", 10, "bold"))

        bar = ttk.Frame(live)
        bar.pack(fill="x", pady=(6, 0))

        self.autoscroll = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            bar, text="Auto-scroll", variable=self.autoscroll
        ).pack(side="left")
        ttk.Button(bar, text="Save log...", command=self.save_log).pack(
            side="right"
        )
        ttk.Button(bar, text="Clear", command=self.clear_log).pack(
            side="right", padx=6
        )

    def make_listbox(self, parent, height):
        frame = ttk.Frame(parent)
        listbox = tk.Listbox(
            frame, height=height, exportselection=False,
            activestyle="none", borderwidth=0, highlightthickness=1,
            font=("Segoe UI", 10),
        )
        scroll = ttk.Scrollbar(frame, command=listbox.yview)
        listbox.config(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        listbox.pack(side="left", fill="both", expand=True)
        self.listboxes.append(listbox)
        return frame, listbox

    def build_unrecognised_tab(self, tab):
        ttk.Label(
            tab,
            text=(
                "Phrases that were heard but did not match a command "
                "(newest first). Select one and choose the command it "
                "should trigger."
            ),
            wraplength=720,
        ).pack(anchor="w")

        frame, self.heard_list = self.make_listbox(tab, 9)
        frame.pack(fill="both", expand=True, pady=6)
        self.heard_phrases = []

        row = ttk.Frame(tab)
        row.pack(fill="x")
        ttk.Label(row, text="Treat as:").pack(side="left")
        self.alias_target_var = tk.StringVar()
        self.alias_combo = ttk.Combobox(
            row, textvariable=self.alias_target_var, state="readonly",
            values=engine.command_choices(), width=26,
        )
        self.alias_combo.pack(side="left", padx=8)
        self.comboboxes.append(self.alias_combo)
        ttk.Button(row, text="Add alias", command=self.add_alias).pack(
            side="left"
        )
        ttk.Button(
            row, text="Clear list", command=self.clear_heard
        ).pack(side="right")

        self.alias_status = tk.StringVar()
        self.alias_status_label = ttk.Label(
            tab, textvariable=self.alias_status
        )
        self.alias_status_label.pack(anchor="w", pady=(6, 10))

        ttk.Label(tab, text="Saved aliases (heard phrase -> command)").pack(
            anchor="w"
        )
        frame, self.alias_list = self.make_listbox(tab, 6)
        frame.pack(fill="both", expand=True, pady=6)
        self.alias_keys = []
        ttk.Button(tab, text="Remove", command=self.remove_alias).pack(
            anchor="w"
        )

    def build_settings_tab(self, tab):
        s = self.settings
        self.setting_vars = {}

        def check(parent, field, text):
            var = tk.BooleanVar(value=getattr(s, field))
            self.setting_vars[field] = var
            ttk.Checkbutton(
                parent, text=text, variable=var,
                command=lambda: self.on_setting_toggled(field),
            ).pack(anchor="w", pady=2)

        startup = ttk.LabelFrame(tab, text="Startup and window", padding=10)
        startup.pack(fill="x")
        check(startup, "auto_start",
              "Start listening when the app launches "
              "(reconnects to the last microphone)")
        check(startup, "start_minimized", "Start minimized to the tray")
        check(startup, "minimize_to_tray",
              "Minimize to the tray when the window is closed")

        feedback_box = ttk.LabelFrame(tab, text="Feedback", padding=10)
        feedback_box.pack(fill="x", pady=10)
        check(feedback_box, "sound_enabled",
              "Play a confirmation sound when a command runs")
        check(feedback_box, "flash_enabled",
              "Flash the command name on screen")

        look = ttk.LabelFrame(tab, text="Appearance", padding=10)
        look.pack(fill="x")
        ttk.Label(look, text="Theme:").pack(side="left")
        self.theme_var = tk.StringVar(value=s.theme)
        theme_combo = ttk.Combobox(
            look, textvariable=self.theme_var, state="readonly",
            values=settings_store.THEMES, width=10,
        )
        theme_combo.pack(side="left", padx=8)
        theme_combo.bind("<<ComboboxSelected>>", self.on_theme_changed)
        self.comboboxes.append(theme_combo)

        updates = ttk.LabelFrame(tab, text="Updates", padding=10)
        updates.pack(fill="x", pady=10)
        check(updates, "check_updates", "Check for updates at startup")
        row = ttk.Frame(updates)
        row.pack(fill="x", pady=(4, 0))
        self.update_button = ttk.Button(
            row, text="Check for updates now",
            command=lambda: self.check_updates_async(manual=True),
        )
        self.update_button.pack(side="left")
        self.update_result = tk.StringVar()
        ttk.Label(row, textvariable=self.update_result).pack(
            side="left", padx=10
        )

        self.build_profile_box(tab)

        ttk.Label(
            tab,
            text=f"Settings are stored in {settings_store.settings_path()}",
            style="Muted.TLabel", wraplength=720,
        ).pack(anchor="w")

    def build_profile_box(self, tab):
        box = ttk.LabelFrame(tab, text="Profile", padding=10)
        box.pack(fill="x", pady=(0, 10))
        ttk.Label(
            box,
            text=("A profile file holds your settings, aliases and custom "
                  "commands, to back them up or use them on another "
                  "computer."),
            wraplength=720,
        ).pack(anchor="w")
        row = ttk.Frame(box)
        row.pack(fill="x", pady=(6, 0))
        ttk.Button(row, text="Export profile...",
                   command=self.export_profile).pack(side="left")
        self.export_device_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            row, text="Include this computer's microphone",
            variable=self.export_device_var,
        ).pack(side="left", padx=8)
        ttk.Button(row, text="Import profile...",
                   command=self.import_profile).pack(side="right")
        self.profile_status = tk.StringVar()
        self.profile_status_label = ttk.Label(
            box, textvariable=self.profile_status, wraplength=720
        )
        self.profile_status_label.pack(anchor="w", pady=(6, 0))

    # --------------------------------------------------------
    # Settings
    # --------------------------------------------------------

    def save_settings(self):
        if not settings_store.save(self.settings):
            print("[WARNING] Could not save settings.")

    def on_setting_toggled(self, field):
        value = bool(self.setting_vars[field].get())
        setattr(self.settings, field, value)
        self.save_settings()

        if field == "sound_enabled":
            feedback.set_enabled(value)

    def reload_settings(self):
        """Re-read settings.json (after a profile import) into the UI."""
        self.settings = settings_store.load()
        feedback.set_enabled(self.settings.sound_enabled)

        for field, var in self.setting_vars.items():
            var.set(bool(getattr(self.settings, field)))

        self.theme_var.set(self.settings.theme)
        self.apply_theme()

        device = gui_logic.remembered_device(
            self.settings.last_device_name,
            self.settings.last_device_hostapi,
        )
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

    def on_theme_changed(self, _event=None):
        self.settings.theme = self.theme_var.get()
        self.save_settings()
        self.apply_theme()

    # --------------------------------------------------------
    # Theme
    # --------------------------------------------------------

    def apply_theme(self):
        name = theme.resolve_theme(self.settings.theme)
        self.theme_name = name
        c = theme.palette(name)

        theme.apply_ttk_theme(self.style, self.root, c)

        self.log.config(
            background=c["log_bg"], foreground=c["log_fg"],
            insertbackground=c["log_fg"],
            selectbackground=c["select_bg"],
            highlightbackground=c["border"], highlightcolor=c["border"],
        )
        self.log.tag_config("recognized", foreground=c["log_recognized"])
        self.log.tag_config(
            "recognized_early", foreground=c["log_recognized"],
            font=("Consolas", 10, "italic"),
        )
        self.log.tag_config("command", foreground=c["log_command"])
        self.log.tag_config("error", foreground=c["log_error"])
        self.log.tag_config("info", foreground=c["log_fg"])

        self.notes.config(
            background=c["field_bg"], foreground=c["field_fg"],
            insertbackground=c["field_fg"],
            selectbackground=c["select_bg"],
            highlightbackground=c["border"], highlightcolor=c["border"],
        )
        self.style.configure(
            "Horizontal.TProgressbar", background=c["select_bg"],
            troughcolor=c["trough"], bordercolor=c["border"],
            lightcolor=c["select_bg"], darkcolor=c["select_bg"],
        )

        for listbox in self.listboxes:
            listbox.config(
                background=c["field_bg"], foreground=c["field_fg"],
                selectbackground=c["select_bg"],
                selectforeground=c["select_fg"],
                highlightbackground=c["border"], highlightcolor=c["border"],
            )

        for combo in self.comboboxes:
            theme.restyle_combobox_popdown(combo, c)

        self.indicator.config(background=c["bg"])
        self.indicator.itemconfig(
            self.indicator_dot, outline=c["indicator_outline"]
        )
        self.layout_meter()

        if self.overlay is not None:
            self.overlay.set_colors(c)

        self.set_alias_status(self.alias_status.get(),
                              error=self.alias_status_is_error)
        self.set_command_status(self.command_status.get(),
                                error=self.command_status_is_error)
        self.set_profile_status(self.profile_status.get(),
                                error=self.profile_status_is_error)

        theme.set_dark_title_bar(
            theme.toplevel_hwnd(self.root), name == "dark"
        )

    # --------------------------------------------------------
    # Microphone meter
    # --------------------------------------------------------

    def layout_meter(self):
        c = theme.palette(self.theme_name)
        width = max(self.meter.winfo_width(), 120)
        low = gui_logic.db_to_fraction(gui_logic.SPEECH_ZONE_DB[0]) * width
        high = gui_logic.db_to_fraction(gui_logic.SPEECH_ZONE_DB[1]) * width

        self.meter.config(background=c["bg"])
        self.meter.coords(
            self.meter_trough, 0, BAR_TOP, width, BAR_BOTTOM
        )
        self.meter.itemconfig(self.meter_trough, fill=c["trough"])
        self.meter.coords(self.meter_zone, low, BAR_TOP, high, BAR_BOTTOM)
        self.meter.itemconfig(self.meter_zone, fill=c["zone"])
        self.meter.coords(
            self.meter_bracket,
            low, BAR_BOTTOM + 3, low, BAR_BOTTOM + 7,
            high, BAR_BOTTOM + 7, high, BAR_BOTTOM + 3,
        )
        self.meter.itemconfig(self.meter_bracket, fill=c["muted"])
        self.meter.coords(self.meter_speech, (low + high) / 2, BAR_BOTTOM + 9)
        self.meter.coords(self.meter_quiet, 2, BAR_BOTTOM + 9)
        self.meter.coords(self.meter_loud, width - 2, BAR_BOTTOM + 9)
        for item in (self.meter_speech, self.meter_quiet, self.meter_loud):
            self.meter.itemconfig(item, fill=c["muted"])
        self.last_meter_state = None
        self.update_meter()

    def update_meter(self):
        ready = self.is_running() and engine.audio_state == engine.AUDIO_READY
        level = engine.get_audio_level() if ready else 0.0
        fraction = gui_logic.level_to_fraction(level, ready)
        zone = gui_logic.meter_zone(level, ready)
        width = max(self.meter.winfo_width(), 120)
        state = (round(fraction * width), zone)

        if state == self.last_meter_state:
            return

        self.last_meter_state = state
        self.meter.coords(
            self.meter_bar, 0, BAR_TOP, fraction * width, BAR_BOTTOM
        )
        self.meter.itemconfig(
            self.meter_bar, fill=METER_COLORS.get(zone, gui_logic.COLOR_GREEN)
        )

    def meter_tick(self):
        if self.quitting:
            return

        if self.window_visible:
            self.update_meter()

        self.root.after(METER_MS, self.meter_tick)

    # --------------------------------------------------------
    # Devices
    # --------------------------------------------------------

    def refresh_devices(self):
        try:
            self.devices = engine.get_all_input_devices()
        except Exception as exc:
            print(f"[ERROR] Could not list devices: {exc}")
            self.devices = []

        default = None
        try:
            default = engine.get_default_input_device()
        except Exception:
            pass

        with self.selected_lock:
            selected = self.selected_device

        entries, index = gui_logic.build_device_entries(
            self.devices, default, selected, DEFAULT_LABEL,
            engine.is_bluetooth_device,
        )
        self.device_entries = entries
        self.device_combo["values"] = [entry.label for entry in entries]
        self.device_combo.current(index)
        self.update_selected_from_combo(save=False)
        self.last_device_scan = time.monotonic()

    def update_selected_from_combo(self, save):
        index = self.device_combo.current()

        if index < 0 or index >= len(self.device_entries):
            index = 0

        device = self.device_entries[index].device

        with self.selected_lock:
            self.selected_device = device  # None = Windows default

        if save:
            self.settings.last_device_name = device["name"] if device else ""
            self.settings.last_device_hostapi = (
                device["hostapi"] if device else ""
            )
            self.save_settings()

    def on_device_changed(self, _event=None):
        self.update_selected_from_combo(save=True)

        if self.is_running():
            print("[DEVICE] Switching recording device...")
            engine.device_selection_requested.set()

    def selected_is_absent(self):
        index = self.device_combo.current()
        return (
            0 <= index < len(self.device_entries)
            and not self.device_entries[index].connected
        )

    def choose_device_for_engine(self):
        """
        Called from the worker thread whenever the engine needs a
        device. Blocks until the chosen device is available (or the
        user stops), so the indicator stays grey meanwhile. It never
        falls back to another device.
        """

        announced = False

        while not engine.stop_event.is_set():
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

    # --------------------------------------------------------
    # Run / stop
    # --------------------------------------------------------

    def is_running(self):
        return self.worker is not None and self.worker.is_alive()

    def toggle_running(self):
        if self.is_running():
            self.stop()
        else:
            self.start()

    def start(self):
        if self.is_running():
            return

        if self.model is None and not model_manager.is_installed():
            # Never open the microphone without a model: offer the
            # download and start once it is installed.
            self.model_missing = True
            self.pending_start = True
            self.show_model_dialog()
            return

        self.model_missing = False
        engine.stop_event.clear()
        engine.device_selection_requested.clear()
        engine.set_audio_state(engine.AUDIO_NONE)
        self.status_var.set("Starting...")
        self.start_button.config(text="Stop")
        self.pause_button.config(state="normal")

        self.worker = threading.Thread(target=self.run_worker, daemon=True)
        self.worker.start()

    def stop(self):
        self.status_var.set("Stopping...")
        engine.stop_event.set()

    def run_worker(self):
        # WASAPI callback streams only open from a thread that has
        # initialised COM (the main thread already has).
        com_ready = False

        try:
            import pythoncom
            pythoncom.CoInitialize()
            com_ready = True
        except Exception as exc:
            print(f"[WARNING] COM initialisation failed: {exc}")

        try:
            if self.model is None:
                print("[INFO] Loading speech recognition model...")
                self.model = engine.load_model()

            device = self.choose_device_for_engine()

            if device is not None:
                engine.run_audio_recognition(self.model, device)

        except model_manager.ModelMissingError:
            print("[INFO] The speech recognition model is not installed.")
            self.post(self.on_model_missing)

        except Exception as exc:
            print(f"[ERROR] {exc}")

        if com_ready:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass

        print("[INFO] Capture stopped.")

    def toggle_recognition(self):
        if engine.recognition_enabled.is_set():
            engine.recognition_enabled.clear()
            print("[VOICE] Recognition DISABLED")
        else:
            engine.recognition_enabled.set()
            print("[VOICE] Recognition ENABLED")

    # --------------------------------------------------------
    # Speech model download (first run)
    # --------------------------------------------------------

    def on_model_missing(self):
        """The worker found no model (Tk thread)."""
        self.model_missing = True
        self.pending_start = True
        self.show_model_dialog()

    def show_model_dialog(self):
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
            self.on_model_installed(None)
            return

        if not self.window_visible or self.root.state() == "withdrawn":
            self.show_window()

        self.model_dialog = ModelDownloadDialog(
            self.root, self.post, theme.palette(self.theme_name),
            on_installed=self.on_model_installed,
            on_closed=self.on_model_dialog_closed,
            dark=self.theme_name == "dark",
        )

    def on_model_installed(self, path):
        self.model_dialog = None
        self.model_missing = False
        if path is not None:
            print(f"[INFO] Speech model installed in {path}")

        if self.pending_start:
            self.pending_start = False
            self.start()

    def on_model_dialog_closed(self):
        self.model_dialog = None
        self.pending_start = False
        self.model_missing = not model_manager.is_installed()

        if self.model_missing:
            print("[INFO] Speech model not installed. Press Start to "
                  "download it.")

    # --------------------------------------------------------
    # Slideshow readout (SlideMonitor thread -> post -> Tk thread)
    # --------------------------------------------------------

    def on_slide_state(self, state, forced=False):
        self.slide_state = state
        self.slide_var.set(gui_logic.slide_readout(state))
        self.slide_title_var.set(gui_logic.slide_title_text(state))
        self.set_notes(gui_logic.notes_text(state))

        if forced and self.pending_flash is not None:
            self.show_pending_flash(state)

    def show_pending_flash(self, state):
        name, self.pending_flash = self.pending_flash, None

        if self.pending_flash_after is not None:
            try:
                self.root.after_cancel(self.pending_flash_after)
            except tk.TclError:
                pass
            self.pending_flash_after = None

        if name is not None and self.overlay is not None:
            self.overlay.show(gui_logic.flash_text(name, state))

    def flash_timeout(self):
        # No fresh slide position in time: flash the name alone rather
        # than a position that may be out of date.
        self.pending_flash_after = None
        if self.pending_flash is not None:
            self.show_pending_flash(None)

    # --------------------------------------------------------
    # Custom commands
    # --------------------------------------------------------

    def refresh_command_list(self):
        selected = self.selected_command()
        self.command_entries = command_map.all_commands()
        self.command_list.delete(0, "end")

        for entry in self.command_entries:
            self.command_list.insert("end", command_editor.command_row(entry))

        phrases = [entry["phrase"] for entry in self.command_entries]
        if selected is not None and selected["phrase"] in phrases:
            self.command_list.selection_set(phrases.index(selected["phrase"]))

    def selected_command(self):
        selection = self.command_list.curselection()

        if selection and selection[0] < len(self.command_entries):
            return self.command_entries[selection[0]]

        return None

    def set_command_status(self, text, error=False):
        self.command_status_is_error = error
        self.command_status.set(text)
        self.command_status_label.config(
            style="Error.TLabel" if error else "Ok.TLabel"
        )

    command_status_is_error = False

    def open_command_dialog(self, entry=None):
        if self.command_dialog is not None and not self.command_dialog.closed:
            self.command_dialog.top.lift()
            return

        def closed():
            self.command_dialog = None

        self.command_dialog = CommandEditorDialog(
            self.root, theme.palette(self.theme_name),
            on_saved=self.on_command_saved, entry=entry,
            dark=self.theme_name == "dark", on_closed=closed,
        )

    def add_command(self):
        self.open_command_dialog(None)

    def edit_command(self):
        entry = self.selected_command()

        if entry is None:
            self.set_command_status("Select a command to edit.", True)
            return

        self.open_command_dialog(entry)

    def on_command_saved(self, entry):
        self.refresh_command_list()
        phrases = [item["phrase"] for item in self.command_entries]

        if entry["phrase"] in phrases:
            index = phrases.index(entry["phrase"])
            self.command_list.selection_clear(0, "end")
            self.command_list.selection_set(index)
            self.command_list.see(index)

        self.set_command_status(f'Saved the command "{entry["phrase"]}".')

    def remove_command(self):
        entry = self.selected_command()

        if entry is None:
            self.set_command_status("Select a command to remove.", True)
            return

        if not messagebox.askyesno(
            "Remove command",
            f'Remove the command "{entry["phrase"]}"?',
            parent=self.root,
        ):
            return

        try:
            command_map.remove_command(entry["phrase"])
        except OSError as exc:
            self.set_command_status(f"Could not remove the command: {exc}",
                                    True)
            return

        self.refresh_command_list()
        self.set_command_status(f'Removed the command "{entry["phrase"]}".')

    # --------------------------------------------------------
    # Profile import / export
    # --------------------------------------------------------

    def set_profile_status(self, text, error=False):
        self.profile_status_is_error = error
        self.profile_status.set(text)
        self.profile_status_label.config(
            style="Error.TLabel" if error else "Ok.TLabel"
        )

    profile_status_is_error = False

    def profile_filetypes(self):
        return [
            ("Voice Controller profile", f"*{profile_io.PROFILE_EXTENSION}"),
            ("All files", "*.*"),
        ]

    def export_profile(self):
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export profile",
            defaultextension=profile_io.PROFILE_EXTENSION,
            filetypes=self.profile_filetypes(),
            initialfile=gui_logic.default_profile_filename(
                profile_io.PROFILE_EXTENSION
            ),
        )

        if not path:
            return

        path = gui_logic.ensure_profile_extension(
            path, profile_io.PROFILE_EXTENSION
        )

        try:
            saved = profile_io.export_profile(
                path, include_device=bool(self.export_device_var.get())
            )
        except OSError as exc:
            self.set_profile_status(f"Could not export the profile: {exc}",
                                    True)
            return

        self.set_profile_status(f"Profile exported to {saved}")

    def import_profile(self):
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Import profile",
            filetypes=self.profile_filetypes(),
        )

        if not path:
            return

        try:
            profile = profile_io.read_profile(path, strict=False)
        except profile_io.ProfileError as exc:
            self.set_profile_status(str(exc), True)
            messagebox.showerror("Import profile", str(exc), parent=self.root)
            return

        ImportModeDialog(
            self.root, theme.palette(self.theme_name),
            gui_logic.profile_preview_text(profile, os.path.basename(path)),
            on_choice=lambda mode, device: self.run_import(
                path, mode, device
            ),
            offer_device=gui_logic.profile_has_device(profile),
            dark=self.theme_name == "dark",
        )

    def run_import(self, path, mode, include_device):
        try:
            summary = profile_io.import_profile(
                path, mode=mode, include_device=include_device
            )
        except profile_io.ProfileError as exc:
            self.set_profile_status(str(exc), True)
            messagebox.showerror("Import profile", str(exc), parent=self.root)
            return
        except OSError as exc:
            message = f"The profile could not be imported: {exc}"
            self.set_profile_status(message, True)
            messagebox.showerror("Import profile", message, parent=self.root)
            return

        self.reload_settings()
        self.refresh_alias_list()
        self.refresh_command_list()
        self.set_profile_status(
            f"Profile imported ({mode}).", error=bool(summary.errors)
        )
        messagebox.showinfo("Profile imported", summary.text(),
                            parent=self.root)

    # --------------------------------------------------------
    # Engine events (hooks run on daemon threads: only queue here)
    # --------------------------------------------------------

    def on_engine_command(self, name):
        self.post(self.handle_command, name)

    def on_engine_unmatched(self, text):
        self.post(self.handle_unmatched, text)

    def handle_command(self, name):
        feedback.play_success()
        # Ask for the slide position right away (also updates the readout).
        self.slide_monitor.poke()

        if self.settings.flash_enabled and self.overlay is not None:
            # Flash once the new position has been read (or after a short
            # wait), e.g. "Next slide · 8/24".
            self.pending_flash = name
            if self.pending_flash_after is None:
                self.pending_flash_after = self.root.after(
                    FLASH_WAIT_MS, self.flash_timeout
                )

    def handle_unmatched(self, text):
        if self.misheard.add(text):
            self.refresh_heard_list()

    # --------------------------------------------------------
    # Mis-hear list and aliases
    # --------------------------------------------------------

    def refresh_heard_list(self):
        selected = self.selected_heard_phrase()
        items = self.misheard.items()
        self.heard_phrases = [phrase for phrase, _count in items]
        self.heard_list.delete(0, "end")

        for phrase, count in items:
            suffix = f"   (x{count})" if count > 1 else ""
            self.heard_list.insert("end", f"{phrase}{suffix}")

        if selected in self.heard_phrases:
            self.heard_list.selection_set(self.heard_phrases.index(selected))

    def selected_heard_phrase(self):
        selection = self.heard_list.curselection()

        if selection and selection[0] < len(self.heard_phrases):
            return self.heard_phrases[selection[0]]

        return None

    def refresh_alias_list(self):
        aliases = user_aliases.all_aliases()
        self.alias_keys = sorted(aliases)
        self.alias_list.delete(0, "end")

        for heard in self.alias_keys:
            self.alias_list.insert("end", f"{heard}  ->  {aliases[heard]}")

    def set_alias_status(self, text, error=False):
        self.alias_status_is_error = error
        self.alias_status.set(text)
        self.alias_status_label.config(
            style="Error.TLabel" if error else "Ok.TLabel"
        )

    alias_status_is_error = False

    def add_alias(self):
        phrase = self.selected_heard_phrase()
        target = self.alias_target_var.get()

        if phrase is None:
            self.set_alias_status("Select a heard phrase first.", True)
            return

        if not target:
            self.set_alias_status("Choose the command it should trigger.", True)
            return

        try:
            heard = user_aliases.add_alias(phrase, target)
        except ValueError as exc:
            self.set_alias_status(str(exc), True)
            return
        except OSError as exc:
            self.set_alias_status(f"Could not save the alias: {exc}", True)
            return

        self.misheard.remove(phrase)
        self.refresh_heard_list()
        self.refresh_alias_list()
        self.set_alias_status(f'Saved: "{heard}" now means "{target}".')

    def remove_alias(self):
        selection = self.alias_list.curselection()

        if not selection or selection[0] >= len(self.alias_keys):
            self.set_alias_status("Select a saved alias to remove.", True)
            return

        heard = self.alias_keys[selection[0]]

        try:
            user_aliases.remove_alias(heard)
        except (ValueError, OSError) as exc:
            self.set_alias_status(f"Could not remove the alias: {exc}", True)
            return

        self.refresh_alias_list()
        self.set_alias_status(f'Removed the alias "{heard}".')

    def clear_heard(self):
        self.misheard.clear()
        self.refresh_heard_list()

    # --------------------------------------------------------
    # Updates
    # --------------------------------------------------------

    def check_updates_async(self, manual):
        if manual:
            self.update_button.config(state="disabled")
            self.update_result.set("Checking...")

        def work():
            try:
                info = updater.check_latest(__version__)
            except Exception:
                info = None
            self.post(self.on_update_result, info, manual)

        threading.Thread(target=work, daemon=True).start()

    def on_update_result(self, info, manual):
        if info is not None:
            self.update_info = info
            self.banner_text.set(gui_logic.update_banner_text(info))
            self.banner.pack(fill="x", pady=(0, 8), before=self.device_box)

        if manual:
            self.update_button.config(state="normal")
            self.update_result.set(
                gui_logic.update_check_message(info, __version__)
            )

    def dismiss_banner(self):
        self.banner.pack_forget()

    def open_download(self):
        if self.update_info is not None and self.update_info.html_url:
            webbrowser.open(self.update_info.html_url)

    # --------------------------------------------------------
    # System tray and window visibility
    # --------------------------------------------------------

    def create_tray(self):
        try:
            from tray import TrayController

            self.tray = TrayController(
                self.tray_title(),
                callbacks={
                    "toggle_window": lambda: self.post(self.toggle_window),
                    "toggle_voice": lambda: self.post(self.toggle_recognition),
                    "toggle_listening": lambda: self.post(self.toggle_running),
                    "quit": lambda: self.post(self.quit_app),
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
            self.tray = None
            print(f"[WARNING] System tray unavailable: {exc}")

    def tray_title(self):
        return gui_logic.tray_tooltip(
            engine.APP_NAME, __version__, self.is_running(),
            engine.recognition_enabled.is_set(), engine.audio_state,
            self.slide_state,
        )

    def update_tray(self):
        if self.tray is None:
            return

        running = self.is_running()
        enabled = engine.recognition_enabled.is_set()
        color = gui_logic.tray_status_color(running, engine.audio_state)
        title = self.tray_title()
        state = (color, title, self.window_visible)

        if state == self.last_tray_state:
            return

        self.last_tray_state = state
        self.tray.update(color, title)
        self.tray.refresh_menu()

    def on_map_unmap(self, event):
        if event.widget is self.root:
            self.window_visible = event.type == tk.EventType.Map

    def show_window(self):
        # Explicit user request (tray click): show it, no extra lifting.
        self.root.deiconify()
        self.window_visible = True

    def hide_window(self):
        if self.tray is not None:
            self.root.withdraw()
        else:
            self.root.iconify()

        self.window_visible = False

    def toggle_window(self):
        if self.window_visible and self.root.state() != "withdrawn":
            self.hide_window()
        else:
            self.show_window()

    def on_close(self):
        if self.settings.minimize_to_tray and self.tray is not None:
            self.hide_window()
        else:
            self.quit_app()

    def quit_app(self):
        if self.quitting:
            return

        self.quitting = True
        engine.on_command = None
        engine.on_unmatched = None
        engine.stop_event.set()

        if self.model_dialog is not None:
            self.model_dialog.close(notify=False)   # cancels a download
            self.model_dialog = None

        self.slide_monitor.stop()

        if self.is_running():
            self.worker.join(timeout=2.0)

        if self.tray is not None:
            self.tray.stop()

        try:
            self.listener.stop()
        except Exception:
            pass

        if self.overlay is not None:
            self.overlay.destroy()

        self.root.destroy()

    # --------------------------------------------------------
    # Log handling
    # --------------------------------------------------------

    def append_log(self, line):
        stamp = datetime.datetime.now().strftime("%H:%M:%S")

        if line.startswith("[RECOGNIZED]"):
            heard, early = gui_logic.split_early(line[len("[RECOGNIZED]"):])
            tag = "recognized_early" if early else "recognized"
            self.heard_var.set(heard)
        elif line.startswith("[COMMAND]"):
            tag = "command"
            self.command_var.set(
                f"{line[len('[COMMAND]'):].strip()}  ({stamp})"
            )
        elif "ERROR" in line:
            tag = "error"
        else:
            tag = "info"

        self.log.config(state="normal")
        self.log.insert("end", f"{stamp}  {line}\n", tag)

        # Keep the widget from growing without bound.
        if int(self.log.index("end-1c").split(".")[0]) > 5000:
            self.log.delete("1.0", "1000.0")

        self.log.config(state="disabled")

        if self.autoscroll.get():
            self.log.see("end")

    def clear_log(self):
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.config(state="disabled")

    def save_log(self):
        path = filedialog.asksaveasfilename(
            defaultextension=".txt",
            filetypes=[("Text files", "*.txt")],
            initialfile="voice_controller_log.txt",
        )

        if path:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(self.log.get("1.0", "end"))

    def poll(self):
        if self.quitting:
            return

        for _ in range(200):
            try:
                self.append_log(log_queue.get_nowait())
            except queue.Empty:
                break

        self.drain_ui_queue()

        running = self.is_running()

        self.update_indicator(running)

        if running:
            if engine.recognition_enabled.is_set():
                self.status_var.set("Listening")
                self.pause_button.config(text="Pause voice (F8)")
            else:
                self.status_var.set("Paused (F8 to resume)")
                self.pause_button.config(text="Resume voice (F8)")
        else:
            self.status_var.set(
                "Stopped - the speech model is not installed yet"
                if self.model_missing else "Stopped"
            )
            self.start_button.config(text="Start")
            self.pause_button.config(state="disabled")

        self.update_tray()

        now = time.monotonic()

        # While the remembered microphone is unplugged, keep looking for
        # it so the combobox label flips from "(not connected)" to normal.
        if (
            self.selected_is_absent()
            and now - self.last_device_scan >= DEVICE_RETRY_SECONDS
        ):
            self.refresh_devices()

        if (
            self.settings.theme == "system"
            and now - self.last_theme_check >= THEME_CHECK_SECONDS
        ):
            self.last_theme_check = now

            if theme.resolve_theme("system") != self.theme_name:
                self.apply_theme()

        self.root.after(POLL_MS, self.poll)

    def update_indicator(self, running):
        state = engine.audio_state

        self.indicator.itemconfig(
            self.indicator_dot, fill=gui_logic.status_color(running, state)
        )
        self.indicator_text.set(gui_logic.status_text(running, state))


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
