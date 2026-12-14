"""Settings page (placeholder of the foundation; to be redesigned).

Grouped toggle switches saved immediately, theme choice, update check and
profile import/export.
"""
import tkinter as tk
from tkinter import ttk

import settings as settings_store
from ui import components as ui

GROUPS = (
    ("Startup and window", (
        ("auto_start", "Start listening when the app launches",
         "Reconnects to the last microphone.", "power"),
        ("start_minimized", "Start minimized to the tray", "", "window"),
        ("minimize_to_tray", "Minimize to the tray when the window is closed",
         "", "window"),
    )),
    ("Feedback", (
        ("sound_enabled", "Play a confirmation sound when a command runs", "",
         "volume"),
        ("flash_enabled", "Flash the command name on screen", "",
         "notification"),
    )),
    ("Updates", (
        ("check_updates", "Check for updates at startup", "", "update"),
    )),
)


class SettingsPage(ui.Page):
    title = "Settings"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        px = self.px
        scroll = ui.ScrollFrame(self)
        scroll.pack(fill="both", expand=True)
        body = scroll.body
        pad = dict(padx=px(24))
        self.rows = []

        ttk.Label(body, text="Settings", style="Title.TLabel").pack(
            anchor="w", pady=(px(24), px(16)), **pad)

        for title, rows in GROUPS:
            ui.SectionHeader(body, title).pack(fill="x", pady=(0, px(8)),
                                               **pad)
            for attribute, label, description, icon in rows:
                card = ui.Card(body)
                card.pack(fill="x", pady=(0, px(4)), **pad)
                row = ui.ToggleRow(card.body, app.settings, attribute, label,
                                   description, on_change=app.set_setting,
                                   icon=icon)
                row.pack(fill="x")
                self.rows.append(row)
            if title == "Updates":
                card = ui.Card(body)
                card.pack(fill="x", pady=(0, px(4)), **pad)
                line = ttk.Frame(card.body, style="CardBody.TFrame")
                line.pack(fill="x")
                self.update_button = ttk.Button(
                    line, text="Check for updates now",
                    style="Card.TButton", command=self._check_updates)
                self.update_button.pack(side="left")
                self.update_result = ttk.Label(line,
                                               style="Card.Caption.TLabel")
                self.update_result.pack(side="left", padx=(px(12), 0))
            ttk.Frame(body, height=px(16), style="Content.TFrame").pack()

        # ---- appearance ----
        ui.SectionHeader(body, "Appearance").pack(fill="x", pady=(0, px(8)),
                                                  **pad)
        card = ui.Card(body)
        card.pack(fill="x", **pad)
        line = ttk.Frame(card.body, style="CardBody.TFrame")
        line.pack(fill="x")
        ttk.Label(line, text="Theme", style="Card.TLabel").pack(side="left")
        self.theme_var = tk.StringVar(value=app.settings.theme)
        combo = ttk.Combobox(line, textvariable=self.theme_var,
                             values=settings_store.THEMES, state="readonly",
                             width=12, style="Card.TCombobox")
        combo.pack(side="right")
        combo.bind("<<ComboboxSelected>>",
                   lambda _e: app.set_setting("theme", self.theme_var.get()))

        # ---- profile ----
        ui.SectionHeader(body, "Profile").pack(fill="x",
                                               pady=(px(24), px(8)), **pad)
        card = ui.Card(body)
        card.pack(fill="x", **pad)
        ttk.Label(card.body, style="Card.Caption.TLabel", wraplength=px(640),
                  text="A profile file holds your settings, aliases and "
                       "custom commands, to back them up or use them on "
                       "another computer.").pack(anchor="w")
        line = ttk.Frame(card.body, style="CardBody.TFrame")
        line.pack(fill="x", pady=(px(8), 0))
        self.include_device = tk.BooleanVar(value=False)
        ui.IconButton(line, "upload", text="Export profile...",
                      surface="card", command=lambda: app.export_profile(
                          bool(self.include_device.get()))).pack(side="left")
        ttk.Checkbutton(line, text="Include this computer's microphone",
                        variable=self.include_device,
                        style="Card.TCheckbutton").pack(side="left",
                                                        padx=px(12))
        ui.IconButton(line, "download", text="Import profile...",
                      surface="card", command=app.import_profile).pack(
            side="right")
        self.profile_status = ttk.Label(card.body, style="Card.Caption.TLabel",
                                        wraplength=px(640))
        self.profile_status.pack(anchor="w", pady=(px(8), 0))

        ttk.Label(body, style="Caption.TLabel", wraplength=px(720),
                  text=f"Settings are stored in "
                       f"{settings_store.settings_path()}").pack(
            anchor="w", pady=(px(16), px(24)), **pad)

        self.subscribe("settings", self._on_settings)
        self.subscribe("update_check", self._on_update_check)
        self.subscribe("profile", self._on_profile)

    def _check_updates(self):
        self.update_button.state(["disabled"])
        self.update_result.configure(text="Checking...")
        self.app.check_updates(manual=True)

    def _on_update_check(self, result):
        if result["manual"]:
            self.update_button.state(["!disabled"])
            self.update_result.configure(text=result["message"])

    def _on_profile(self, result):
        self.profile_status.configure(
            text=result["message"],
            style="Card.Caption.TLabel" if result["ok"] else "Card.Error.TLabel")

    def _on_settings(self, _attribute):
        for row in self.rows:
            row.refresh()
        self.theme_var.set(self.app.settings.theme)
