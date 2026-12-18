"""First-run onboarding: a three-step setup in one centred card.

    1. Welcome      what the app does; choose the speech language and
                    download its model (nothing is downloaded by itself)
    2. Microphone   pick the microphone, watch the level bar, start listening
    3. Try it       say the language's example ("next slide", "próximo
                    slide"): a big green check when a command ran

The shell opens this page first while settings.onboarding_done is False
(should_show_first). Finish or Skip sets onboarding_done and goes Home;
"Run setup again" in Settings resets the flag and navigates back here.
"""
import tkinter as tk
from tkinter import ttk

import app_log
from ui import components as ui
from ui import icons
from ui import settings_logic as logic
from ui import theme as ui_theme

log = app_log.get(__name__)

CARD_WIDTH = 480


def should_show_first(app):
    """Open onboarding instead of Home until it was finished or skipped."""
    return logic.needs_onboarding(app.settings)


class StepIndicator(tk.Canvas, ui.Themed):
    """Row of pills: accent for done/current steps, trough colour after."""

    def __init__(self, parent, count, **options):
        self.count = count
        self.step = 0
        self.pill_w = ui_theme.px(parent, 32)
        self.pill_h = ui_theme.px(parent, 4)
        self.gap = ui_theme.px(parent, 6)
        width = count * self.pill_w + (count - 1) * self.gap
        super().__init__(parent, width=width, height=self.pill_h,
                         highlightthickness=0, borderwidth=0,
                         background=ui.surface_color("card"), **options)
        self._register_theme()
        self._draw()

    def set_step(self, step):
        self.step = step
        self._draw()

    def _draw(self):
        c = ui_theme.palette()
        self.delete("all")
        for index in range(self.count):
            x = index * (self.pill_w + self.gap)
            ui.rounded_rect(self, x, 0, x + self.pill_w, self.pill_h,
                            self.pill_h / 2, outline="",
                            fill=c["accent"] if index <= self.step
                            else c["meter_trough"])

    def on_theme_changed(self):
        self.configure(background=ui.surface_color("card"))
        self._draw()


class OnboardingPage(ui.Page):
    title = "Welcome"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        px = self.px
        self.step = 0
        self.completed = False
        self.success = False
        self._device_labels = []

        scroll = ui.ScrollFrame(self)
        scroll.pack(fill="both", expand=True)
        holder = ttk.Frame(scroll.body, style="Content.TFrame")
        holder.pack(fill="both", expand=True, pady=(px(40), px(24)),
                    padx=px(24))

        self.card = ui.Card(holder, padding=28)
        self.card.pack(anchor="n")
        body = self.card.body
        # Fixed card width; the texts wrap inside it.
        ttk.Frame(body, width=px(CARD_WIDTH), height=1,
                  style="CardBody.TFrame").pack()
        self.wrap = px(CARD_WIDTH)

        top = ttk.Frame(body, style="CardBody.TFrame")
        top.pack(fill="x", pady=(0, px(20)))
        self.indicator = StepIndicator(top, len(logic.ONBOARDING_STEPS))
        self.indicator.pack(side="left")
        self.step_label = ttk.Label(top, style="Card.Caption.TLabel")
        self.step_label.pack(side="left", padx=(px(12), 0))

        self.stage = ttk.Frame(body, style="CardBody.TFrame")
        self.stage.pack(fill="both", expand=True)
        self.pages = [self._build_welcome(), self._build_microphone(),
                      self._build_try()]

        ttk.Separator(body, style="Card.TSeparator").pack(
            fill="x", pady=(px(24), px(16)))
        nav = ttk.Frame(body, style="CardBody.TFrame")
        nav.pack(fill="x")
        self.skip_button = ttk.Button(nav, text="Skip setup",
                                      style="Card.Toolbutton",
                                      command=self._finish)
        self.skip_button.pack(side="left")
        self.next_button = ttk.Button(nav, text="Next",
                                      style="Card.Accent.TButton",
                                      command=self._next, width=10)
        self.next_button.pack(side="right")
        self.back_button = ttk.Button(nav, text="Back", style="Card.TButton",
                                      command=self._back, width=10)
        self.back_button.pack(side="right", padx=(0, px(8)))

        self._show_step(0)
        self.subscribe("model", lambda _p: self._update_model())
        self.subscribe("language", lambda _p: self._on_language())
        self.subscribe("devices", lambda _p: self._update_devices())
        self.subscribe("state", lambda _p: self._update_state())
        self.subscribe("heard", self._on_heard)
        self.subscribe("activity", self._on_activity)
        self.subscribe("command", self._on_command)
        self.every(66, self._tick)

    # ---------------- helpers ----------------

    def _text(self, parent, text, style="Card.Secondary.TLabel", **pack):
        label = ttk.Label(parent, text=text, style=style, justify="left",
                          wraplength=self.wrap)
        label.pack(anchor="w", **pack)
        return label

    def _frame(self):
        return ttk.Frame(self.stage, style="CardBody.TFrame")

    # ---------------- step 1: welcome ----------------

    def _build_welcome(self):
        px = self.px
        frame = self._frame()
        icons.make_label(frame, "speech", size=40,
                         style="Card.Accent.TLabel").pack(anchor="w")
        self._text(frame, f"Welcome to {self.app.app_name}",
                   "Card.Subtitle.TLabel", pady=(px(12), px(8)))
        self.intro_label = self._text(frame, self._intro_text())
        self._text(frame, "Setup takes a minute: choose the language you "
                          "will speak, your microphone, then try a "
                          "command.", pady=(px(8), 0))

        # Speech language: picks which model the Download button gets.
        pick = ttk.Frame(frame, style="CardBody.TFrame")
        pick.pack(fill="x", pady=(px(20), 0))
        icons.make_label(pick, "language", size=20,
                         style="Card.Secondary.TLabel").pack(
            side="left", padx=(0, px(12)))
        ttk.Label(pick, text="I will speak", style="Card.BodyStrong.TLabel"
                  ).pack(side="left")
        self.language_var = tk.StringVar(
            value=logic.language_label(self.app.settings.language))
        self.language_combo = ttk.Combobox(
            pick, textvariable=self.language_var,
            values=logic.language_labels(), state="readonly", width=22,
            style="Card.TCombobox")
        self.language_combo.pack(side="right")
        self.language_combo.bind("<<ComboboxSelected>>",
                                 self._language_selected)

        self.no_model_warning = ttk.Label(
            frame, style="Card.Warning.TLabel", justify="left",
            wraplength=self.wrap,
            text="No speech model (voice pack) is installed yet. Choose the "
                 "language above and download its model; you can continue "
                 "the setup in the meantime.")

        box = ttk.Frame(frame, style="CardBody.TFrame")
        box.pack(fill="x", pady=(px(16), 0))
        self.model_box = box
        self.model_icon = icons.make_label(box, "completed", size=20,
                                           style="Card.Success.TLabel")
        self.model_icon.pack(side="left", padx=(0, px(12)))
        texts = ttk.Frame(box, style="CardBody.TFrame")
        texts.pack(side="left", fill="x", expand=True)
        self.model_title = ttk.Label(texts, style="Card.BodyStrong.TLabel")
        self.model_title.pack(anchor="w")
        self.model_text = ttk.Label(texts, style="Card.Caption.TLabel",
                                    wraplength=px(280), justify="left")
        self.model_text.pack(anchor="w")
        self.model_button = ui.IconButton(box, "download", surface="card",
                                          text="Download",
                                          command=self.app.show_model_dialog)
        self._update_model()
        return frame

    def _intro_text(self):
        return (f"Move through your slides by voice: say "
                f"\"{self.app.language.example}\" while you present. "
                "Recognition runs offline, on this computer.")

    def _on_language(self):
        """The spoken examples follow the chosen speech language."""
        self.intro_label.configure(text=self._intro_text())
        if not self.success:
            self._reset_try()
        self._update_model()

    def _language_selected(self, _event=None):
        code = logic.language_key(self.language_var.get())
        if code != self.app.settings.language:
            self.app.set_setting("language", code)
        self._update_model()

    def _update_model(self):
        language = self.app.language
        if hasattr(self, "language_var"):
            self.language_var.set(language.name)
        megabytes = max(1, round(language.model.size / 1_000_000))
        try:
            none_installed = not self.app.any_model_installed()
        except Exception:
            log.debug("OnboardingPage._update_model failed", exc_info=True)
            none_installed = self.app.model_missing
        if none_installed:
            if not self.no_model_warning.winfo_ismapped():
                self.no_model_warning.pack(anchor="w", pady=(self.px(12), 0),
                                           before=self.model_box)
        else:
            self.no_model_warning.pack_forget()
        if self.app.model_missing:
            self.model_icon.configure(text=icons.text_for(self, "download"),
                                      style="Card.Warning.TLabel")
            self.model_title.configure(
                text=f"{language.name} speech model needed")
            self.model_text.configure(
                text=f"A one-time download of about {megabytes} MB "
                     f"({language.model.name}); after that it works "
                     "offline.")
            if not self.model_button.winfo_ismapped():
                self.model_button.pack(side="right")
        else:
            self.model_icon.configure(text=icons.text_for(self, "completed"),
                                      style="Card.Success.TLabel")
            self.model_title.configure(
                text=f"{language.name} speech model installed")
            self.model_text.configure(text="Ready to recognise your voice.")
            self.model_button.pack_forget()

    # ---------------- step 2: microphone ----------------

    def _build_microphone(self):
        px = self.px
        frame = self._frame()
        icons.make_label(frame, "mic", size=40,
                         style="Card.Accent.TLabel").pack(anchor="w")
        self._text(frame, "Choose your microphone", "Card.Subtitle.TLabel",
                   pady=(px(12), px(8)))
        self._text(frame, "Pick the microphone you present with. A headset "
                          "or a clip-on mic works best in a noisy room.")

        line = ttk.Frame(frame, style="CardBody.TFrame")
        line.pack(fill="x", pady=(px(20), 0))
        self.device_var = tk.StringVar()
        self.device_combo = ttk.Combobox(line, textvariable=self.device_var,
                                         state="readonly",
                                         style="Card.TCombobox")
        self.device_combo.pack(side="left", fill="x", expand=True)
        self.device_combo.bind("<<ComboboxSelected>>", self._device_selected)
        ui.IconButton(line, "refresh", surface="card",
                      command=self.app.devices.refresh).pack(
            side="left", padx=(px(8), 0))

        self.level = ui.LevelBar(frame, height=8, surface="card")
        self.level.pack(fill="x", pady=(px(16), px(6)))
        self.level_hint = ttk.Label(frame, style="Card.Caption.TLabel",
                                    wraplength=self.wrap, justify="left")
        self.level_hint.pack(anchor="w")

        row = ttk.Frame(frame, style="CardBody.TFrame")
        row.pack(fill="x", pady=(px(16), 0))
        self.state_dot = ui.StatusDot(row, 10, surface="card")
        self.state_dot.pack(side="left", padx=(0, px(8)))
        self.state_label = ttk.Label(row, style="Card.TLabel")
        self.state_label.pack(side="left")
        self.start_button = ui.IconButton(row, "play", surface="card",
                                          text="Start listening",
                                          command=self.app.start)
        self._update_devices()
        self._update_state()
        return frame

    def _update_devices(self):
        devices = list(self.app.devices.entries)
        self._device_labels = [entry.label for entry in devices]
        self.device_combo.configure(values=self._device_labels)
        if 0 <= self.app.devices.index < len(devices):
            self.device_var.set(self._device_labels[self.app.devices.index])
        elif not devices:
            self.device_var.set("No microphone found")

    def _device_selected(self, _event=None):
        label = self.device_var.get()
        if label in self._device_labels:
            self.app.devices.select(self._device_labels.index(label))

    def _update_state(self):
        state = self.app.state
        self.state_dot.set_state(state)
        self.state_label.configure(text=self.app.state_text)
        running = self.app.is_running()
        if running:
            self.start_button.pack_forget()
            self.level_hint.configure(
                text="Speak normally: the bar should reach the shaded "
                     "speech zone.")
        else:
            if not self.start_button.winfo_ismapped():
                self.start_button.pack(side="right")
            self.level_hint.configure(
                text="Start listening to see your microphone level.")
        self._update_try_hint()

    def _tick(self):
        if self.step != 1:
            return
        level, ready = self.app.audio_level()
        self.level.set_level(level, ready)

    # ---------------- step 3: try it ----------------

    def _build_try(self):
        px = self.px
        frame = self._frame()
        self.try_icon = icons.make_label(frame, "mic", size=64,
                                         style="Card.Secondary.TLabel")
        self.try_icon.pack(pady=(px(8), px(12)))
        self.try_title = ttk.Label(frame, style="Card.Subtitle.TLabel",
                                   justify="center")
        self.try_title.pack()
        self.try_text = ttk.Label(frame, style="Card.Secondary.TLabel",
                                  justify="center", wraplength=self.wrap)
        self.try_text.pack(pady=(px(8), 0))
        self.heard_label = ttk.Label(frame, style="Card.Caption.TLabel",
                                     justify="center", wraplength=self.wrap)
        self.heard_label.pack(pady=(px(12), 0))
        self.try_start = ui.IconButton(frame, "play", surface="card",
                                       text="Start listening",
                                       command=self.app.start)
        self._reset_try()
        return frame

    def _reset_try(self):
        self.success = False
        self.try_icon.configure(text=icons.text_for(self, "mic"),
                                style="Card.Secondary.TLabel")
        self.try_title.configure(text=f"Say \"{self.app.language.example}\"")
        self.try_text.configure(
            text="No slideshow needed: we only check that your voice is "
                 "understood.")
        self.heard_label.configure(text="")
        self._update_try_hint()

    def _update_try_hint(self):
        if not hasattr(self, "try_start"):
            return
        if self.success or self.app.is_running():
            self.try_start.pack_forget()
        elif not self.try_start.winfo_ismapped():
            self.try_start.pack(pady=(self.px(16), 0))

    def _on_heard(self, text):
        if self.step == 2 and not self.success and text:
            self.heard_label.configure(text=f"Heard: “{text}”")

    def _on_activity(self, record):
        if self.step != 2 or self.success:
            return
        if logic.is_success_record(record):
            self._succeed(record.command, record.heard)
        elif record.status == "unrecognised":
            self.heard_label.configure(
                text=f"Heard “{record.heard}”, which is not a "
                     f"command. Try again: “{self.app.language.example}”.")

    def _on_command(self, payload):
        if self.step == 2 and not self.success and payload:
            self._succeed(payload.get("name"), None)

    def _succeed(self, command, heard):
        self.success = True
        self.try_icon.configure(text=icons.text_for(self, "completed"),
                                style="Card.Success.TLabel")
        self.try_title.configure(text="You're all set")
        detail = (f"You said “{heard}”: {command} works." if heard
                  else f"{command} works.")
        self.try_text.configure(
            text=f"{detail} Open a slideshow in PowerPoint and present "
                 f"hands-free. Press F8 any time to pause voice commands.")
        self.heard_label.configure(text="")
        self._update_try_hint()
        self._update_buttons()

    # ---------------- navigation ----------------

    def _show_step(self, step):
        self.step = logic.clamp_step(step)
        for index, frame in enumerate(self.pages):
            if index == self.step:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()
        self.indicator.set_step(self.step)
        self.step_label.configure(
            text=f"{logic.step_caption(self.step)}  ·  "
                 f"{logic.ONBOARDING_STEPS[self.step]}")
        if self.step == 1:
            self.app.devices.refresh()
        self._update_buttons()

    def _update_buttons(self):
        last = self.step == len(logic.ONBOARDING_STEPS) - 1
        self.next_button.configure(text="Finish" if last else "Next")
        self.back_button.state(["disabled"] if self.step == 0
                               else ["!disabled"])
        if last and self.success:
            self.skip_button.pack_forget()
        elif not self.skip_button.winfo_ismapped():
            self.skip_button.pack(side="left")

    def _next(self):
        if self.step >= len(logic.ONBOARDING_STEPS) - 1:
            self._finish()
        else:
            self._show_step(self.step + 1)

    def _back(self):
        self._show_step(self.step - 1)

    def _finish(self):
        self.completed = True
        self.app.set_setting("onboarding_done", True)
        self.app.navigate("home")

    def on_show(self):
        if self.completed:
            # "Run setup again": start over.
            self.completed = False
            self._reset_try()
            self._show_step(0)
        self._update_model()
        self._update_state()

    def on_hide(self):
        self.level.set_level(0.0, False)
