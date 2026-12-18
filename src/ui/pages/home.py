"""Home page: status, the one main button, microphone and speaker notes.

Layout (top to bottom, in a ScrollFrame):

  Status card   StatusRing | state title + explanation
                           | LAST COMMAND, big, with "12 s ago" and heard text
                           | [Start listening] / [Pause  F8] [Stop]
                ------------------------------------------------------
                           | SLIDESHOW "Slide 4 of 12" [Black screen]
                           | current title, "Next: Pricing"
  Microphone    icon, device picker, Bluetooth tag, refresh, level bar
  Speaker notes ToggleRow (settings.show_notes) + read-only notes

Texts and the button behaviour come from ui.home_logic (pure, tested).
"""
import time
import tkinter as tk
from tkinter import ttk

import app_log
import gui_logic
from ui import components as ui
from ui import home_logic as logic
from ui import icons, layout, theme, tokens

log = app_log.get(__name__)

LEVEL_MS = 66
CLOCK_MS = 1000
RING_SIZE = 128
SP = tokens.SPACE


class Tag(tk.Canvas, ui.Themed):
    """Small rounded pill with a short text ("Bluetooth", "Black screen").

    kind: "accent" (tinted accent), "neutral" (layer colour) or "caution".
    Zero width while the text is empty.
    """

    def __init__(self, parent, text="", kind="neutral", surface="card"):
        self.surface = surface
        self.kind = kind
        self._height = theme.px(parent, 22)
        super().__init__(parent, highlightthickness=0, borderwidth=0,
                         height=self._height, width=0,
                         background=ui.surface_color(surface))
        self.text = ""
        self._register_theme()
        self.set(text)

    def _colors(self):
        c = theme.palette()
        bg = ui.surface_color(self.surface)
        if self.kind == "accent":
            return tokens.mix(c["accent"], bg, 0.82), c["accent_text"]
        if self.kind == "caution":
            return c["caution_bg"], c["caution_fg"]
        return c["layer2"], c["text_primary"]

    def set(self, text):
        self.text = str(text or "")
        self._draw()

    def _draw(self):
        self.delete("all")
        if not self.text:
            self.configure(width=0)
            return
        fill, fg = self._colors()
        font = theme.font("caption")
        try:
            from tkinter import font as tkfont
            text_width = tkfont.Font(self, font=font).measure(self.text)
        except Exception:
            log.debug("Tag._draw failed", exc_info=True)
            text_width = len(self.text) * theme.px(self, 7)
        h = self._height
        width = text_width + theme.px(self, 20)
        self.configure(width=width)
        ui.rounded_rect(self, 0, 0, width, h, h / 2, fill=fill,
                        outline=theme.palette()["border"])
        self.create_text(width / 2, h / 2, text=self.text, fill=fg,
                         font=font)

    def on_theme_changed(self):
        self.configure(background=ui.surface_color(self.surface))
        self._draw()


class HomePage(ui.Page):
    title = "Home"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        px = self.px
        self._state = app.state
        self._command = None
        self._heard = ""
        self._wraps = {}

        scroll = ui.ScrollFrame(self)
        scroll.pack(fill="both", expand=True)
        body = scroll.body
        pad = dict(padx=px(SP["l"]))

        ttk.Label(body, text="Home", style="Title.TLabel").pack(
            anchor="w", pady=(px(SP["l"]), px(SP["m"])), **pad)

        self._build_status(body, pad)
        ui.SectionHeader(body, "Microphone").pack(
            fill="x", pady=(px(SP["l"]), px(SP["xs"])), **pad)
        self._build_microphone(body, pad)
        ui.SectionHeader(body, "Speaker notes").pack(
            fill="x", pady=(px(SP["l"]), px(SP["xs"])), **pad)
        self._build_notes(body, pad)

        self.subscribe("state", self._on_state)
        self.subscribe("devices", self._on_devices)
        self.subscribe("command", self._on_command)
        self.subscribe("heard", self._on_heard)
        self.subscribe("slide", self._on_slide)
        self.subscribe("settings", self._on_settings)
        self.subscribe("language", lambda _l: self._on_state(self.app.state))
        self.every(LEVEL_MS, self._tick_level)
        self.every(CLOCK_MS, self._tick_clock)

        self._on_state(app.state)
        self._on_devices(app.devices.entries)
        self._on_slide(app.slide_state)
        self._on_heard(app.activity.last_heard)
        self._on_command(app.last_command)

    # ---- construction ----

    def _build_status(self, body, pad):
        px = self.px
        card = ui.Card(body, padding=SP["l"])
        card.pack(fill="x", **pad)
        top = card.body
        top.columnconfigure(1, weight=1)

        self.ring = ui.StatusRing(top, size=RING_SIZE)
        self.ring.grid(row=0, column=0, padx=(0, px(SP["l"])))

        info = ttk.Frame(top, style="CardBody.TFrame")
        info.grid(row=0, column=1, sticky="nsew")
        self._info = info
        self.state_label = ttk.Label(info, style="Card.Subtitle.TLabel")
        self.state_label.pack(anchor="w")
        self.state_desc = ttk.Label(info, style="Card.Caption.TLabel",
                                    justify="left")
        self.state_desc.pack(anchor="w")

        ttk.Label(info, text="LAST COMMAND", style="Card.Caption.TLabel").pack(
            anchor="w", pady=(px(SP["m"]), 0))
        self.command_label = ttk.Label(info, style="Card.Title.TLabel",
                                       justify="left")
        self.command_label.pack(anchor="w")
        self.command_meta = ttk.Label(info, style="Card.Caption.TLabel",
                                      justify="left")
        self.command_meta.pack(anchor="w")

        buttons = ttk.Frame(info, style="CardBody.TFrame")
        buttons.pack(anchor="w", pady=(px(SP["m"]), 0))
        self.primary = ui.PrimaryButton(buttons, "Start listening",
                                        command=self._primary_clicked,
                                        icon="mic", hint="")
        self.primary.pack(side="left")
        # "mic_off" reads as "stop listening"; the square "stop" glyph
        # looked like a checkbox next to the big button.
        self.stop_button = ui.IconButton(buttons, "mic_off", text="Stop",
                                         command=self.app.stop,
                                         surface="card")
        self._buttons = buttons
        self._action = logic.ACTION_START

        # Classic 1 px frame: sv-ttk's separator is invisible on dark cards.
        self.divider = tk.Frame(top, height=1, borderwidth=0,
                                background=self.palette()["divider"])
        self.divider.grid(
            row=1, column=0, columnspan=2, sticky="ew",
            pady=(px(SP["l"]), px(SP["m"])))

        slide = ttk.Frame(top, style="CardBody.TFrame")
        slide.grid(row=2, column=1, sticky="ew")
        slide.columnconfigure(0, weight=1)
        ttk.Label(slide, text="SLIDESHOW", style="Card.Caption.TLabel").grid(
            row=0, column=0, sticky="w")
        heading = ttk.Frame(slide, style="CardBody.TFrame")
        heading.grid(row=1, column=0, sticky="w")
        self.slide_heading = ttk.Label(heading, style="Card.BodyStrong.TLabel")
        self.slide_heading.pack(side="left")
        self.screen_tag = Tag(heading, kind="neutral")
        self.screen_tag.pack(side="left", padx=(px(SP["xs"]), 0))
        self.slide_title = ttk.Label(slide, style="Card.TLabel",
                                     justify="left")
        self.slide_title.grid(row=2, column=0, sticky="w")
        self.slide_next = ttk.Label(slide, style="Card.Caption.TLabel",
                                    justify="left")
        self.slide_next.grid(row=3, column=0, sticky="w")
        self._slide = slide

        # Wrap the long texts to the available width.
        info.bind("<Configure>", self._on_info_resize, add="+")
        slide.bind("<Configure>", self._on_slide_resize, add="+")

    def _build_microphone(self, body, pad):
        px = self.px
        card = ui.Card(body)
        card.pack(fill="x", **pad)
        row = ttk.Frame(card.body, style="CardBody.TFrame")
        row.pack(fill="x")
        self.device_icon = icons.make_label(row, "mic", size=20,
                                            style="Card.Icon.TLabel")
        self.device_icon.pack(side="left", padx=(0, px(SP["s"])))
        self.device_var = tk.StringVar()
        self.device_combo = ttk.Combobox(
            row, textvariable=self.device_var, state="readonly", width=12,
            style="Card.TCombobox")
        self.device_combo.pack(side="left", fill="x", expand=True)
        self.device_combo.bind("<<ComboboxSelected>>", self._device_chosen)
        self.bt_tag = Tag(row, kind="accent")
        self.bt_tag.pack(side="left", padx=(px(SP["xs"]), 0))
        ui.IconButton(row, "refresh", command=self.app.devices.refresh,
                      surface="card").pack(side="left", padx=(px(SP["xxs"]), 0))

        self.warning_row = ttk.Frame(card.body, style="CardBody.TFrame")
        icons.make_label(self.warning_row, "warning", size=14,
                         style="Card.Warning.TLabel").pack(
            side="left", anchor="n", padx=(0, px(SP["xs"])), pady=(px(2), 0))
        self.warning_label = ttk.Label(self.warning_row, justify="left",
                                       style="Card.Warning.TLabel")
        self.warning_label.pack(side="left", fill="x")
        self.warning_row.bind(
            "<Configure>", lambda e: self._wrap(
                (self.warning_label,), e.width - px(30)), add="+")

        self.level_area = ttk.Frame(card.body, style="CardBody.TFrame")
        self.level_area.pack(fill="x", pady=(px(SP["m"]), 0))
        labels = ttk.Frame(self.level_area, style="CardBody.TFrame")
        labels.pack(fill="x")
        ttk.Label(labels, text="Input level", style="Card.TLabel").pack(
            side="left")
        self.level_state = ttk.Label(labels, style="Card.Caption.TLabel")
        self.level_state.pack(side="right")
        self.level = ui.LevelBar(self.level_area, height=8)
        self.level.pack(fill="x", pady=(px(SP["xs"]), 0))
        self.level_hint = ttk.Label(
            self.level_area, style="Card.Caption.TLabel", justify="left",
            text="While you speak the bar should reach the shaded speech "
                 "zone and stay out of the red.")
        self.level_hint.pack(anchor="w", fill="x", pady=(px(SP["xs"]), 0))
        self.level_area.bind(
            "<Configure>", lambda e: self._wrap((self.level_hint,), e.width),
            add="+")
        self._level_ready = None

    def _build_notes(self, body, pad):
        px = self.px
        card = ui.Card(body)
        card.pack(fill="x", pady=(0, px(SP["l"])), **pad)
        self.notes_toggle = ui.ToggleRow(
            card.body, self.app.settings, "show_notes", "Show speaker notes",
            description="The notes of the current slide, read only.",
            icon="notes", on_change=self._notes_toggled)
        self.notes_toggle.pack(fill="x")
        self.notes = tk.Text(card.body, height=6, wrap="word",
                             state="disabled", borderwidth=0, cursor="arrow",
                             highlightthickness=1, padx=px(SP["s"]),
                             pady=px(SP["xs"]), font=theme.font("body"))
        theme.style_classic(self.notes, "field")
        self._layout_notes()

    # ---- primary button ----

    def _primary_clicked(self):
        if self._action == logic.ACTION_START:
            self.app.start()
        elif self._action == logic.ACTION_TOGGLE_PAUSE:
            self.app.toggle_pause()

    # ---- events ----

    def _on_state(self, state):
        self._state = state
        self.ring.set_state(state)
        self.state_label.configure(text=logic.state_title(state))
        self.state_desc.configure(text=logic.state_description(
            state, self.app.language.example))
        try:
            voice = self.app.voice_enabled
        except Exception:
            log.debug("HomePage._on_state failed", exc_info=True)
            voice = True
        spec = logic.primary_button(state, voice)
        self._action = spec["action"]
        self.primary.configure_button(
            text=spec["text"], icon=spec["icon"], hint=spec["hint"],
            state="normal" if spec["enabled"] else "disabled")
        if not spec["hint"]:
            self.primary.hint.pack_forget()
        if spec["show_stop"]:
            if not self.stop_button.winfo_ismapped():
                self.stop_button.pack(side="left", padx=(self.px(SP["l"]), 0))
        else:
            self.stop_button.pack_forget()

    def _on_devices(self, entries):
        entries = list(entries or [])
        self.device_combo["values"] = [entry.label for entry in entries]
        if entries:
            index = self.app.devices.index
            if 0 <= index < len(entries):
                self.device_combo.current(index)
        entry = self.app.devices.selected_entry
        bluetooth = bool(entry) and self.app.devices.is_bluetooth(entry)
        self.device_icon.configure(
            text=icons.text_for(self, logic.device_icon(bluetooth)))
        self.bt_tag.set("Bluetooth" if bluetooth else "")
        warning = logic.device_warning(entry)
        self.warning_label.configure(text=warning)
        if warning:
            self.warning_row.pack(fill="x", pady=(self.px(SP["s"]), 0),
                                  before=self.level_area)
        else:
            self.warning_row.pack_forget()

    def _device_chosen(self, _event=None):
        self.app.devices.select(self.device_combo.current())

    def _on_command(self, command):
        self._command = command
        if command and command.get("name"):
            self.command_label.configure(text=command["name"],
                                         style="Card.Title.TLabel")
        else:
            self.command_label.configure(text="No command yet",
                                         style="Card.BodyLarge.TLabel")
        self._update_meta()

    def _on_heard(self, text):
        self._heard = text
        self._update_meta()

    def _update_meta(self):
        parts = [logic.command_time_text(self._command, time.time()),
                 logic.heard_text(self._heard)]
        text = f"  {gui_logic.DOT}  ".join(part for part in parts if part)
        self.command_meta.configure(
            text=text or "Commands you say appear here.")

    def _on_slide(self, state):
        self.slide_heading.configure(text=logic.slide_heading(state))
        self.screen_tag.set(logic.screen_tag(state))
        title = logic.slide_current_title(state)
        self.slide_title.configure(text=title)
        nxt = logic.slide_next_text(state) or logic.slide_hint(state)
        self.slide_next.configure(text=nxt)
        if title:
            self.slide_title.grid()
        else:
            self.slide_title.grid_remove()
        text = gui_logic.notes_text(state)
        if self.notes.get("1.0", "end-1c") != text:
            self.notes.configure(state="normal")
            self.notes.delete("1.0", "end")
            self.notes.insert("1.0", text)
            self.notes.configure(state="disabled")

    def _on_settings(self, attribute):
        if attribute in (None, "show_notes"):
            self.notes_toggle.refresh()
            self._layout_notes()

    def _notes_toggled(self, attribute, value):
        self.app.set_setting(attribute, value)
        self._layout_notes()

    def _layout_notes(self):
        if self.app.settings.show_notes:
            if not self.notes.winfo_ismapped():
                self.notes.pack(fill="x", pady=(self.px(SP["m"]), 0))
        else:
            self.notes.pack_forget()

    # ---- resizing ----

    def _wrap(self, labels, available):
        """Wrap LABELS to the AVAILABLE width (with hysteresis, see
        ui.layout.next_wraplength: a plain "wrap to the width" can loop
        forever inside a ScrollFrame)."""
        for label in labels:
            current = self._wraps.get(label)
            width = layout.next_wraplength(current, available,
                                           slack=self.px(32),
                                           minimum=self.px(120))
            if width != current:
                self._wraps[label] = width
                label.configure(wraplength=width)

    def _on_info_resize(self, event):
        self._wrap((self.state_desc, self.command_label, self.command_meta),
                   event.width)

    def _on_slide_resize(self, event):
        self._wrap((self.slide_title, self.slide_next), event.width)

    # ---- timers ----

    def _tick_level(self):
        level, ready = self.app.audio_level()
        self.level.set_level(level, ready)
        if ready != self._level_ready:
            self._level_ready = ready
            self.level_state.configure(
                text="Live" if ready else "Not listening")

    def _tick_clock(self):
        if self._command:
            self._update_meta()

    # ---- page interface ----

    def on_show(self):
        self.ring.start()
        self._update_meta()

    def on_hide(self):
        self.ring.stop()

    def on_theme_changed(self):
        theme.style_classic(self.notes, "field")
        self.divider.configure(background=self.palette()["divider"])
