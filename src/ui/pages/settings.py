"""Settings page: grouped settings saved immediately, with a search box.

Each setting is one card row (icon, title, description, control on the
right). The search box filters rows across groups by their title,
description, group name and keywords; empty groups are hidden and an
EmptyState appears when nothing matches. Rows re-read their value on the
"settings" event (another page, a profile import or the tray may change
them).
"""
import tkinter as tk
import webbrowser
from tkinter import ttk

import settings as settings_store
from ui import components as ui
from ui import icons
from ui import layout
from ui import settings_logic as logic
from ui import theme as ui_theme

PLACEHOLDER = "Find a setting"


class SearchBox(ttk.Frame):
    """Entry with a search icon, a placeholder and a clear button."""

    def __init__(self, parent, on_change, **options):
        options.setdefault("style", "Content.TFrame")
        super().__init__(parent, **options)
        self.on_change = on_change
        self.var = tk.StringVar()
        self.placeholder = True
        self.entry = ttk.Entry(self, textvariable=self.var, width=36)
        self.entry.pack(side="left", fill="x", expand=True)
        self.clear = ui.IconButton(self, "cancel", command=self.reset,
                                   size=12)
        self.icon = icons.make_label(self, "search", size=14,
                                     style="Secondary.TLabel")
        self.icon.pack(side="left", padx=(ui_theme.px(self, 8), 0))
        self._show_placeholder()
        self.entry.bind("<FocusIn>", self._focus_in)
        self.entry.bind("<FocusOut>", self._focus_out)
        self.entry.bind("<Escape>", lambda _e: self.reset())
        self.var.trace_add("write", lambda *_a: self._changed())

    def query(self):
        return "" if self.placeholder else self.var.get()

    def _show_placeholder(self):
        self.placeholder = True
        self.var.set(PLACEHOLDER)
        self.entry.configure(foreground=ui_theme.palette()[
            "text_secondary"])

    def _focus_in(self, _event=None):
        if self.placeholder:
            self.placeholder = False
            self.var.set("")
            self.entry.configure(foreground=ui_theme.palette()[
                "text_primary"])

    def _focus_out(self, _event=None):
        if not self.var.get():
            self._show_placeholder()

    def reset(self):
        if self.entry.focus_get() is self.entry:
            self.var.set("")
        else:
            self._show_placeholder()

    def _changed(self):
        if self.query():
            if not self.clear.winfo_ismapped():
                self.clear.pack(side="left", before=self.icon,
                                padx=(ui_theme.px(self, 4), 0))
        else:
            self.clear.pack_forget()
        self.on_change(self.query())

    def recolor(self):
        key = "text_secondary" if self.placeholder else "text_primary"
        self.entry.configure(foreground=ui_theme.palette()[key])


class SettingsPage(ui.Page):
    title = "Settings"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        px = self.px
        self.pad = px(24)
        self.entries = []          # logic.SearchEntry per row
        self.cards = {}            # key -> Card
        self.groups = []           # [(title, header, [keys])]
        self.toggles = []
        self._visible = None

        scroll = ui.ScrollFrame(self)
        scroll.pack(fill="both", expand=True)
        self.scroll = scroll
        body = scroll.body

        head = ttk.Frame(body, style="Content.TFrame")
        head.pack(fill="x", padx=self.pad, pady=(px(24), px(16)))
        ttk.Label(head, text="Settings", style="Title.TLabel").pack(
            side="left", anchor="w")
        self.search = SearchBox(head, self._apply_filter)
        self.search.pack(side="right", anchor="e")

        self.groups_frame = ttk.Frame(body, style="Content.TFrame")
        self.groups_frame.pack(fill="x")
        self.empty = ui.EmptyState(
            body, "search", "No settings match",
            "Try another word, such as \"theme\", \"sound\" or "
            "\"microphone\".")

        self._build_appearance()
        self._build_startup()
        self._build_feedback()
        self._build_slideshow()
        self._build_model()
        self._build_updates()
        self._build_profile()
        self._build_about()

        self.footer = ttk.Label(
            body, style="Caption.TLabel", wraplength=px(680),
            text=f"Settings are stored in {settings_store.settings_path()}")
        self.footer.pack(anchor="w", padx=self.pad, pady=(px(8), px(24)))

        self._apply_filter("")
        self.subscribe("settings", self._on_settings)
        self.subscribe("update_check", self._on_update_check)
        self.subscribe("profile", self._on_profile)
        self.subscribe("model", lambda _p: self._update_model())

    # ---------------- building blocks ----------------

    def _group(self, title):
        header = ui.SectionHeader(self.groups_frame, title)
        self.groups.append((title, header, []))

    def _register(self, key, card, title, description, keywords):
        group = self.groups[-1]
        group[2].append(key)
        self.cards[key] = card
        self.entries.append(logic.SearchEntry(key, group[0], title,
                                              description, tuple(keywords)))

    def _toggle(self, key, icon, title, description="", keywords=()):
        card = ui.Card(self.groups_frame)
        row = ui.ToggleRow(card.body, self.app.settings, key, title,
                           description, on_change=self.app.set_setting,
                           icon=icon)
        row.pack(fill="x")
        self.toggles.append(row)
        self._register(key, card, title, description, keywords)
        if row.description is not None:
            self._fit_wrap(card, [row.description], row.switch)
        return row

    def _fit_wrap(self, card, labels, right):
        """Wrap LABELS to the room left of RIGHT whenever the card resizes
        (the page must work from about 600 px of content width). Returns
        the ui.layout.WrapGroup; add() more labels to it."""
        wraps = layout.WrapGroup(self.px, minimum=180)
        for label in labels:
            wraps.add(label)

        def fit(event):
            wraps.update(event.width - self.px(36) - right.winfo_reqwidth()
                         - self.px(16))
        card.body.bind("<Configure>", fit, add="+")
        return wraps

    def _row(self, key, icon, title, description="", keywords=()):
        """Card with icon + texts on the left; returns (card, right frame,
        text frame) so the caller adds its controls."""
        px = self.px
        card = ui.Card(self.groups_frame)
        line = ttk.Frame(card.body, style="CardBody.TFrame")
        line.pack(fill="x")
        icons.make_label(line, icon, size=20, style="Card.Icon.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, px(16)))
        texts = ttk.Frame(line, style="CardBody.TFrame")
        texts.grid(row=0, column=1, sticky="w")
        labels = [ttk.Label(texts, text=title, style="Card.TLabel",
                            justify="left")]
        labels[0].pack(anchor="w")
        if description:
            labels.append(ttk.Label(texts, text=description,
                                    style="Card.Caption.TLabel",
                                    wraplength=px(400), justify="left"))
            labels[-1].pack(anchor="w")
        right = ttk.Frame(line, style="CardBody.TFrame")
        right.grid(row=0, column=2, sticky="e", padx=(px(12), 0))
        line.columnconfigure(1, weight=1)
        self._register(key, card, title, description, keywords)
        self._wrap_labels = self._fit_wrap(card, labels, right)
        return card, right, texts

    # ---------------- groups ----------------

    def _build_appearance(self):
        self._group("Appearance")
        _card, right, _t = self._row(
            "theme", "theme", "App theme",
            "Light or dark colours, or follow the Windows setting.",
            ("dark mode", "light mode", "colour", "color", "appearance"))
        self.theme_var = tk.StringVar(
            value=logic.theme_label(self.app.settings.theme))
        combo = ttk.Combobox(right, textvariable=self.theme_var,
                             values=logic.theme_labels(), state="readonly",
                             width=18, style="Card.TCombobox")
        combo.pack()
        combo.bind("<<ComboboxSelected>>", self._theme_selected)

    def _build_startup(self):
        self._group("Startup and window")
        self._toggle("auto_start", "power",
                     "Start listening when the app opens",
                     "Reconnects to the last microphone you used.",
                     ("launch", "automatic", "microphone"))
        self._toggle("start_minimized", "window",
                     "Start minimized to the tray",
                     "The window stays hidden; open it from the tray icon.",
                     ("hidden", "background", "notification area"))
        self._toggle("minimize_to_tray", "window",
                     "Keep running in the tray when closed",
                     "Closing the window hides it instead of quitting.",
                     ("close", "exit", "background", "notification area"))

    def _build_feedback(self):
        self._group("Feedback")
        self._toggle("sound_enabled", "volume", "Confirmation sound",
                     "Play a short sound when a voice command runs.",
                     ("audio", "beep", "chime"))
        self._toggle("flash_enabled", "notification", "On-screen toast",
                     "Briefly show the command name, e.g. \"Next slide 8/24\".",
                     ("flash", "overlay", "popup", "notification"))
        _card, right, _t = self._row(
            "overlay_position", "notification", "Toast position",
            "Corner of the screen where the toast appears.",
            ("flash", "overlay", "popup", "corner", "location", "place"))
        self.position_var = tk.StringVar(
            value=logic.position_label(self.app.settings.overlay_position))
        combo = ttk.Combobox(right, textvariable=self.position_var,
                             values=logic.position_labels(), state="readonly",
                             width=14, style="Card.TCombobox")
        combo.pack(side="right")
        combo.bind("<<ComboboxSelected>>", self._position_selected)
        if hasattr(self.app, "preview_toast"):
            ttk.Button(right, text="Preview", style="Card.TButton",
                       command=self._preview_toast).pack(
                side="right", padx=(0, self.px(8)))

    def _build_slideshow(self):
        self._group("Slideshow")
        self._toggle("show_notes", "notes", "Show speaker notes",
                     "Show the current slide's notes on the Home page.",
                     ("presenter", "notes", "slide", "powerpoint"))

    def _build_model(self):
        self._group("Speech model")
        _card, right, texts = self._row(
            "model", "speech", "Offline speech model",
            "Recognition runs on this computer; nothing is sent online.",
            ("download", "vosk", "recognition", "language", "install"))
        self.model_status = ttk.Label(texts, style="Card.Caption.TLabel")
        self._wrap_labels.add(self.model_status)
        self.model_status.pack(anchor="w", pady=(self.px(4), 0))
        self.model_button = ui.IconButton(right, "download", surface="card",
                                          text="Download",
                                          command=self.app.show_model_dialog)
        self.model_button.pack()
        self._update_model()

    def _build_updates(self):
        self._group("Updates")
        self._toggle("check_updates", "update", "Check for updates at startup",
                     "Looks for a newer release on GitHub; nothing is "
                     "installed automatically.",
                     ("new version", "release", "upgrade"))
        _card, right, texts = self._row(
            "check_now", "refresh", "Check for updates now",
            f"You have version {self.app.version}.",
            ("new version", "release", "upgrade"))
        self.update_result = ttk.Label(texts, style="Card.Caption.TLabel",
                                       wraplength=self.px(400),
                                       justify="left")
        self._wrap_labels.add(self.update_result)
        self.update_button = ttk.Button(right, text="Check now",
                                        style="Card.TButton",
                                        command=self._check_updates)
        self.update_button.pack()

    def _build_profile(self):
        px = self.px
        self._group("Profile")
        _card, right, texts = self._row(
            "profile", "profile", "Back up or move your setup",
            "A profile file holds your settings, aliases and custom "
            "commands.",
            ("export", "import", "backup", "restore", "aliases", "commands",
             "file", "another computer"))
        self.include_device = tk.BooleanVar(value=False)
        ttk.Checkbutton(texts, text="Include this computer's microphone",
                        variable=self.include_device,
                        style="Card.TCheckbutton").pack(anchor="w",
                                                        pady=(px(8), 0))
        self.profile_status = ttk.Label(texts, style="Card.Caption.TLabel",
                                        wraplength=px(400), justify="left")
        self._wrap_labels.add(self.profile_status)
        ui.IconButton(right, "upload", text="Export...", surface="card",
                      command=lambda: self.app.export_profile(
                          bool(self.include_device.get()))).pack(fill="x")
        ui.IconButton(right, "download", text="Import...", surface="card",
                      command=self.app.import_profile).pack(
            fill="x", pady=(px(8), 0))

    def _build_about(self):
        px = self.px
        self._group("About")
        _card, right, _t = self._row(
            "about", "info", self.app.app_name,
            f"Version {self.app.version}. Free and open source.",
            ("version", "about", "github", "source", "license", "help"))
        links = ttk.Frame(right, style="CardBody.TFrame")
        links.pack()
        ttk.Button(links, text="GitHub", style="Card.Toolbutton",
                   command=lambda: self._open(logic.REPO_URL)).pack(
            side="left")
        ttk.Button(links, text="License", style="Card.Toolbutton",
                   command=lambda: self._open(logic.LICENSE_URL)).pack(
            side="left", padx=(px(4), 0))
        _card, right, _t = self._row(
            "setup_again", "lightning", "Run setup again",
            "Walk through choosing a microphone and trying a command.",
            ("onboarding", "welcome", "first run", "wizard", "microphone"))
        ttk.Button(right, text="Run setup", style="Card.TButton",
                   command=self._run_setup).pack()

    # ---------------- filtering ----------------

    def _apply_filter(self, query):
        groups = logic.visible_groups(self.entries, query)
        key = tuple((g, tuple(keys)) for g, keys in groups.items())
        if key == self._visible:
            return
        self._visible = key
        px = self.px
        for _title, header, keys in self.groups:
            header.pack_forget()
            for k in keys:
                self.cards[k].pack_forget()
        first = True
        for title, header, keys in self.groups:
            shown = groups.get(title)
            if not shown:
                continue
            header.pack(fill="x", padx=self.pad,
                        pady=(0 if first else px(20), px(8)))
            first = False
            for k in keys:
                if k in shown:
                    self.cards[k].pack(fill="x", padx=self.pad,
                                       pady=(0, px(4)))
        if groups:
            self.empty.pack_forget()
            self.groups_frame.pack(fill="x", before=self.footer)
        else:
            self.groups_frame.pack_forget()
            self.empty.pack(fill="x", padx=self.pad, before=self.footer)
        self.scroll.scroll_to_top()

    # ---------------- actions ----------------

    def _theme_selected(self, _event=None):
        self.app.set_setting("theme", logic.theme_key(self.theme_var.get()))

    def _position_selected(self, _event=None):
        self.app.set_setting("overlay_position",
                             logic.position_key(self.position_var.get()))

    def _preview_toast(self):
        preview = getattr(self.app, "preview_toast", None)
        if preview is not None:
            preview()

    def _check_updates(self):
        self.update_button.state(["disabled"])
        self._set_update_text("Checking...")
        self.app.check_updates(manual=True)

    def _set_update_text(self, text, style="Card.Caption.TLabel"):
        self.update_result.configure(text=text, style=style)
        if text and not self.update_result.winfo_ismapped():
            self.update_result.pack(anchor="w", pady=(self.px(4), 0))

    def _on_update_check(self, result):
        if not result.get("manual"):
            return
        self.update_button.state(["!disabled"])
        style = ("Card.Accent.TLabel" if result.get("info")
                 else "Card.Caption.TLabel")
        self._set_update_text(logic.update_message(result), style)

    def _on_profile(self, result):
        self.profile_status.configure(
            text=result.get("message", ""),
            style="Card.Caption.TLabel" if result.get("ok")
            else "Card.Error.TLabel")
        if not self.profile_status.winfo_ismapped():
            self.profile_status.pack(anchor="w", pady=(self.px(4), 0))

    def _update_model(self):
        if self.app.model_missing:
            self.model_status.configure(text="Not installed",
                                        style="Card.Warning.TLabel")
            self.model_button.set_text("Download...")
            self.model_button.set_icon("download")
        else:
            self.model_status.configure(text="Installed and ready",
                                        style="Card.Success.TLabel")
            self.model_button.set_text("Check again")
            self.model_button.set_icon("refresh")

    @staticmethod
    def _open(url):
        try:
            webbrowser.open(url)
        except Exception as exc:
            print(f"[WARNING] Could not open {url}: {exc}")

    def _run_setup(self):
        self.app.set_setting("onboarding_done", False)
        self.app.navigate("onboarding")

    def _on_settings(self, _attribute):
        for row in self.toggles:
            row.refresh()
        self.theme_var.set(logic.theme_label(self.app.settings.theme))
        self.position_var.set(
            logic.position_label(self.app.settings.overlay_position))

    def on_theme_changed(self):
        self.search.recolor()
