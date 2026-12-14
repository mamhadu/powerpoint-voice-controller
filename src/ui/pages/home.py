"""Home page (placeholder of the foundation; to be redesigned).

Shows the essentials so the app is fully usable: status ring and text,
Start/Stop and Pause (F8), microphone picker with level bar, last heard
and last command, slideshow position and speaker notes.
"""
import datetime
import tkinter as tk
from tkinter import ttk

import gui_logic
from ui import components as ui
from ui import icons
from ui import theme

LEVEL_MS = 66


class HomePage(ui.Page):
    title = "Home"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        px = self.px
        scroll = ui.ScrollFrame(self)
        scroll.pack(fill="both", expand=True)
        body = scroll.body
        pad = dict(padx=px(24))

        ttk.Label(body, text="Home", style="Title.TLabel").pack(
            anchor="w", pady=(px(24), px(16)), **pad)

        # ---- status card ----
        status = ui.Card(body)
        status.pack(fill="x", **pad)
        top = status.body
        self.ring = ui.StatusRing(top, size=120)
        self.ring.grid(row=0, column=0, rowspan=4, padx=(0, px(24)))
        self.state_label = ttk.Label(top, style="Card.Subtitle.TLabel")
        self.state_label.grid(row=0, column=1, sticky="w")
        self.command_label = ttk.Label(top, text="No command yet",
                                       style="Card.BodyLarge.TLabel")
        self.command_label.grid(row=1, column=1, sticky="w", pady=(px(4), 0))
        self.heard_label = ttk.Label(top, text="Heard: -",
                                     style="Card.Caption.TLabel")
        self.heard_label.grid(row=2, column=1, sticky="w")
        buttons = ttk.Frame(top, style="CardBody.TFrame")
        buttons.grid(row=3, column=1, sticky="w", pady=(px(12), 0))
        self.start_button = ui.PrimaryButton(
            buttons, "Start", command=app.toggle_running, icon="play")
        self.start_button.pack(side="left")
        self.pause_button = ui.IconButton(
            buttons, "pause", command=app.toggle_pause, text="Pause (F8)",
            surface="card")
        self.pause_button.pack(side="left", padx=(px(12), 0))
        top.columnconfigure(1, weight=1)

        # ---- microphone card ----
        ttk.Label(body, text="Microphone", style="BodyStrong.TLabel").pack(
            anchor="w", pady=(px(24), px(8)), **pad)
        mic = ui.Card(body)
        mic.pack(fill="x", **pad)
        row = ttk.Frame(mic.body, style="CardBody.TFrame")
        row.pack(fill="x")
        icons.make_label(row, "mic", size=20, style="Card.Icon.TLabel").pack(
            side="left", padx=(0, px(12)))
        self.device_var = tk.StringVar()
        self.device_combo = ttk.Combobox(
            row, textvariable=self.device_var, state="readonly",
            style="Card.TCombobox")
        self.device_combo.pack(side="left", fill="x", expand=True)
        self.device_combo.bind("<<ComboboxSelected>>", self._device_chosen)
        self.bt_label = ttk.Label(row, text="", style="Card.Caption.TLabel")
        self.bt_label.pack(side="left", padx=(px(8), 0))
        ui.IconButton(row, "refresh", command=app.refresh_devices,
                      surface="card").pack(side="left", padx=(px(8), 0))
        self.level = ui.LevelBar(mic.body)
        self.level.pack(fill="x", pady=(px(12), 0))
        ttk.Label(mic.body, style="Card.Caption.TLabel",
                  text="While you speak the bar should reach the marked "
                       "speech zone and stay out of the red.").pack(
            anchor="w", pady=(px(4), 0))

        # ---- slideshow card ----
        ttk.Label(body, text="Slideshow", style="BodyStrong.TLabel").pack(
            anchor="w", pady=(px(24), px(8)), **pad)
        slide = ui.Card(body)
        slide.pack(fill="x", pady=(0, px(24)), **pad)
        self.slide_label = ttk.Label(slide.body, style="Card.BodyStrong.TLabel")
        self.slide_label.pack(anchor="w")
        self.slide_title = ttk.Label(slide.body, style="Card.Caption.TLabel")
        self.slide_title.pack(anchor="w")
        self.notes_toggle = ui.ToggleRow(
            slide.body, app.settings, "show_notes", "Show speaker notes",
            on_change=lambda attr, value: (app.set_setting(attr, value),
                                           self._layout_notes()))
        self.notes_toggle.pack(fill="x", pady=(px(8), 0))
        self.notes = tk.Text(slide.body, height=5, wrap="word",
                             state="disabled", borderwidth=0,
                             highlightthickness=1, padx=px(8), pady=px(6),
                             font=theme.font("body"))
        theme.style_classic(self.notes, "field")
        self._layout_notes()

        self.subscribe("state", self._on_state)
        self.subscribe("devices", self._on_devices)
        self.subscribe("command", self._on_command)
        self.subscribe("heard", self._on_heard)
        self.subscribe("slide", self._on_slide)
        self.subscribe("settings", lambda _attr: self.notes_toggle.refresh())
        self.every(LEVEL_MS, self._tick_level)

        self._on_state(app.state)
        self._on_devices(app.devices)
        self._on_slide(app.slide_state)
        if app.last_command:
            self._on_command(app.last_command)

    # ---- events ----

    def _on_state(self, state):
        self.ring.set_state(state)
        self.state_label.configure(text=gui_logic.app_state_text(state))
        running = self.app.is_running()
        self.start_button.configure_button(
            text="Stop" if running else "Start",
            icon="stop" if running else "play")
        paused = state == gui_logic.APP_PAUSED
        self.pause_button.set_text("Resume (F8)" if paused else "Pause (F8)")
        self.pause_button.set_icon("play" if paused else "pause")
        self.pause_button.state(["!disabled"] if running else ["disabled"])

    def _on_devices(self, entries):
        self.device_combo["values"] = [entry.label for entry in entries]
        if entries:
            self.device_combo.current(self.app.device_index)
        entry = self.app.selected_entry
        self.bt_label.configure(
            text="Bluetooth" if entry and self.app.is_bluetooth(entry) else "")

    def _device_chosen(self, _event=None):
        self.app.select_device(self.device_combo.current())

    def _on_command(self, command):
        stamp = datetime.datetime.fromtimestamp(command["time"]).strftime(
            "%H:%M:%S")
        self.command_label.configure(text=f"{command['name']}  ({stamp})")

    def _on_heard(self, text):
        self.heard_label.configure(text=f"Heard: {text}")

    def _on_slide(self, state):
        self.slide_label.configure(text=gui_logic.slide_readout(state))
        self.slide_title.configure(text=gui_logic.slide_title_text(state))
        text = gui_logic.notes_text(state)
        if self.notes.get("1.0", "end-1c") != text:
            self.notes.configure(state="normal")
            self.notes.delete("1.0", "end")
            self.notes.insert("1.0", text)
            self.notes.configure(state="disabled")

    def _layout_notes(self):
        if self.app.settings.show_notes:
            self.notes.pack(fill="x", pady=(self.px(8), 0))
        else:
            self.notes.pack_forget()

    def _tick_level(self):
        level, ready = self.app.audio_level()
        self.level.set_level(level, ready)

    # ---- page interface ----

    def on_show(self):
        self.ring.start()

    def on_hide(self):
        self.ring.stop()

    def on_theme_changed(self):
        theme.style_classic(self.notes, "field")
