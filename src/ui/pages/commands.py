"""Commands page: everything you can say, and your own commands.

Sections (one search box at the top filters all of them):

  Built-in commands   grouped two-column list (phrase, meaning)
  Your commands       custom commands with Edit / Delete, "Add command"
  Aliases             heard phrase -> command, remove, add-alias row
  Profile             export (optionally with the microphone) / import

Search, grouping and row texts are pure helpers in ui.commands_logic.
"""
import tkinter as tk
from tkinter import ttk

import app_log
import gui_logic
from ui import commands_logic as logic
from ui import components as ui
from ui import icons, layout

log = app_log.get(__name__)

GROUP_ICONS = {"Navigation": "slide", "Screen": "window",
               "Slideshow": "play", "Other": "commands"}


class CommandsPage(ui.Page):
    title = "Commands"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        px = self.px
        # Labels re-wrapped on resize (with hysteresis, see ui.layout).
        self._wraps = layout.WrapGroup(px, width=px(712), minimum=160)
        self._builtin_set = logic.builtin_phrases(app.builtin_commands)
        try:
            self._choices = list(app.commands.choices())
        except Exception as exc:  # engine unavailable: aliases still listed
            log.warning("CommandsPage.__init__ failed", exc_info=True)
            print(f"[ERROR] Command choices unavailable: {exc}")
            self._choices = []

        self.scroll = ui.ScrollFrame(self)
        self.scroll.pack(fill="both", expand=True)
        body = self.scroll.body
        self.body = body
        self.pad = dict(padx=px(24))

        ttk.Label(body, text="Commands", style="Title.TLabel").pack(
            anchor="w", pady=(px(24), px(4)), **self.pad)
        intro = ttk.Label(
            body, style="Secondary.TLabel", justify="left",
            text="Everything you can say during a slideshow, your own "
                 "commands and the phrases the app should treat as "
                 "another command.")
        intro.pack(anchor="w", pady=(0, px(16)), **self.pad)
        self._wrap(intro, 48)

        self._build_search(body)
        self._build_builtin(body)
        self._build_custom(body)
        self._build_aliases(body)
        self._build_profile(body)

        body.bind("<Configure>", self._on_resize, add="+")
        self.subscribe("commands", lambda _p: self._refresh_custom())
        self.subscribe("aliases", lambda _p: self._refresh_aliases())
        self.subscribe("profile", self._on_profile)
        self.subscribe("language", self._on_language)
        self._refresh_all()

    # ========================================================
    # Layout helpers
    # ========================================================

    def _wrap(self, label, reserved):
        """Let LABEL wrap at the page width minus RESERVED effective px."""
        self._wraps.add(label, reserved)

    def _on_resize(self, event):
        self._wraps.update(event.width)

    def _section(self, parent, text, top=24):
        header = ui.SectionHeader(parent, text)
        header.pack(fill="x", pady=(self.px(top), self.px(8)), **self.pad)
        count = ttk.Label(header, style="Caption.TLabel")
        count.pack(side="left", padx=(self.px(8), 0))
        return header, count

    def _card(self, parent):
        card = ui.Card(parent)
        card.pack(fill="x", **self.pad)
        return card

    @staticmethod
    def _clear(frame):
        for child in frame.winfo_children():
            child.destroy()

    def _separator(self, parent):
        ttk.Separator(parent, orient="horizontal").pack(
            fill="x", pady=self.px(8))

    def _note(self, parent, text, icon="info", surface="card"):
        """Small icon + caption line (hints under a list)."""
        line = ttk.Frame(parent, style="CardBody.TFrame" if surface == "card"
                         else "TFrame")
        icons.make_label(line, icon, size=12, style=ui.card_style(
            "Caption.TLabel", surface)).pack(side="left", anchor="n",
                                             pady=(self.px(2), 0))
        label = ttk.Label(line, text=text, justify="left",
                          style=ui.card_style("Caption.TLabel", surface))
        label.pack(side="left", padx=(self.px(8), 0), fill="x")
        self._wrap(label, 48 + 32 + 24)
        return line

    # ========================================================
    # Search
    # ========================================================

    def _build_search(self, body):
        px = self.px
        row = ttk.Frame(body, style="TFrame")
        row.pack(fill="x", pady=(0, px(4)), **self.pad)
        icons.make_label(row, "search", size=16,
                         style="Secondary.TLabel").pack(side="left",
                                                        padx=(0, px(8)))
        self.query = tk.StringVar()
        self.search = ttk.Entry(row, textvariable=self.query)
        self.search.pack(side="left", fill="x", expand=True)
        self.search.bind("<Escape>", lambda _e: self.query.set(""))
        self.clear_search = ui.IconButton(row, "cancel", size=12,
                                          command=self._clear_query)
        self.search_result = ttk.Label(row, style="Caption.TLabel")
        self.search_result.pack(side="right", padx=(px(12), 0))
        ttk.Label(body, style="Caption.TLabel",
                  text="Search by phrase, name, step or alias. "
                       "Esc clears the search.").pack(
            anchor="w", **self.pad)
        self.query.trace_add("write", lambda *_a: self._refresh_all())

    def _clear_query(self):
        self.query.set("")
        self.search.focus_set()

    def _words(self):
        return logic.normalize_query(self.query.get())

    # ========================================================
    # Built-in commands
    # ========================================================

    def _build_builtin(self, body):
        _header, self.builtin_count = self._section(body, "Built-in commands")
        card = self._card(body)
        self.builtin_list = ttk.Frame(card.body, style="CardBody.TFrame")
        self.builtin_list.pack(fill="x")
        self._separator(card.body)
        note = self._note(card.body, gui_logic.builtin_note(
            self.app.language.code))
        note.pack(fill="x")
        self.builtin_note = note.winfo_children()[-1]

    def _refresh_builtin(self):
        px = self.px
        frame = self.builtin_list
        self._clear(frame)
        words = self._words()
        builtins = self.app.builtin_commands
        groups = logic.filter_builtins(builtins, words)
        shown = sum(len(rows) for _name, rows in groups)
        self.builtin_count.configure(
            text=logic.summary(len(builtins), shown))
        if not groups:
            ttk.Label(frame, text="No built-in command matches the search.",
                      style="Card.Caption.TLabel").pack(anchor="w")
            return
        for index, (group, rows) in enumerate(groups):
            head = ttk.Frame(frame, style="CardBody.TFrame")
            head.pack(fill="x", pady=(0 if index == 0 else px(16), px(6)))
            icons.make_label(head, GROUP_ICONS.get(group, "commands"),
                             size=14, style="Card.Accent.TLabel").pack(
                side="left", padx=(0, px(8)))
            ttk.Label(head, text=group, style="Card.BodyStrong.TLabel").pack(
                side="left")
            grid = ttk.Frame(frame, style="CardBody.TFrame")
            grid.pack(fill="x")
            grid.columnconfigure(0, minsize=px(250))
            grid.columnconfigure(1, weight=1)
            for row, (phrase, meaning) in enumerate(rows):
                ttk.Label(grid, text=f'"{phrase}"', style="Card.TLabel").grid(
                    row=row, column=0, sticky="nw", pady=px(3),
                    padx=(px(22), px(16)))
                label = ttk.Label(grid, text=meaning, justify="left",
                                  style="Card.Secondary.TLabel")
                label.grid(row=row, column=1, sticky="nw", pady=px(3))
                self._wrap(label, 48 + 32 + 22 + 250 + 16)

    # ========================================================
    # Custom commands
    # ========================================================

    def _build_custom(self, body):
        px = self.px
        header, self.custom_count = self._section(body, "Your commands")
        ui.IconButton(header, "add", text="Add command", accent=True,
                      command=lambda: self.app.commands.open_editor()).pack(
            side="right")
        card = self._card(body)
        self.custom_list = ttk.Frame(card.body, style="CardBody.TFrame")
        self.custom_list.pack(fill="x")
        self._separator(card.body)
        self._note(card.body,
                   "Say the phrase and its steps run in order. A command "
                   "with the same phrase as a built-in one replaces it.").pack(
            fill="x")
        self.custom_status = ttk.Label(card.body, style="Card.Caption.TLabel")
        self._wrap(self.custom_status, 48 + 32)
        self.custom_status_pad = (px(8), 0)

    def _refresh_custom(self):
        px = self.px
        frame = self.custom_list
        self._clear(frame)
        try:
            entries = self.app.commands.custom()
        except Exception as exc:
            log.debug("CommandsPage._refresh_custom failed", exc_info=True)
            entries = []
            self._set_status(self.custom_status, False,
                             f"Could not read your commands: {exc}")
        shown = logic.filter_commands(entries, self._words())
        self.custom_count.configure(
            text=logic.summary(len(entries), len(shown)) if entries else "")
        if not entries:
            ui.EmptyState(frame, "speech", "No commands yet",
                          "Add a command to run your own steps, such as "
                          "pressing Ctrl+S or jumping to your agenda slide, "
                          "when you say its phrase.", surface="card").pack(
                fill="x")
            return
        if not shown:
            ttk.Label(frame, text="None of your commands matches the search.",
                      style="Card.Caption.TLabel").pack(anchor="w")
            return
        for index, entry in enumerate(shown):
            if index:
                ttk.Separator(frame, orient="horizontal").pack(
                    fill="x", pady=px(6))
            self._custom_row(frame, entry)

    def _custom_row(self, parent, entry):
        px = self.px
        row = ttk.Frame(parent, style="CardBody.TFrame")
        row.pack(fill="x", pady=px(2))
        row.columnconfigure(1, weight=1)
        icons.make_label(row, "speech", size=16, style="Card.Icon.TLabel").grid(
            row=0, column=0, rowspan=3, sticky="nw", padx=(0, px(12)),
            pady=(px(2), 0))

        title = ttk.Frame(row, style="CardBody.TFrame")
        title.grid(row=0, column=1, sticky="w")
        ttk.Label(title, text=f'"{entry["phrase"]}"',
                  style="Card.BodyStrong.TLabel").pack(side="left")
        name = logic.command_name(entry)
        if name:
            ttk.Label(title, text=name, style="Card.Caption.TLabel").pack(
                side="left", padx=(px(8), 0), anchor="s", pady=(0, px(1)))

        steps = ttk.Label(row, text=logic.steps_text(entry.get("steps")),
                          style="Card.Secondary.TLabel", justify="left")
        steps.grid(row=1, column=1, sticky="w")
        self._wrap(steps, 48 + 32 + 28 + 96)
        if logic.overrides_builtin(entry["phrase"], self._builtin_set,
                                   self._choices):
            ttk.Label(row, text="Replaces the built-in command",
                      style="Card.Accent.TLabel").grid(row=2, column=1,
                                                       sticky="w")

        buttons = ttk.Frame(row, style="CardBody.TFrame")
        buttons.grid(row=0, column=2, rowspan=3, sticky="e",
                     padx=(px(12), 0))
        ui.IconButton(buttons, "edit", surface="card",
                      command=lambda e=entry: self.app.commands.open_editor(e)
                      ).pack(side="left")
        ui.IconButton(buttons, "delete", surface="card",
                      command=lambda p=entry["phrase"]: self._remove_command(p)
                      ).pack(side="left", padx=(px(4), 0))

    def _remove_command(self, phrase):
        ok, message = self.app.commands.remove_command(phrase)
        if message:
            self._set_status(self.custom_status, ok, message)

    # ========================================================
    # Aliases
    # ========================================================

    def _build_aliases(self, body):
        px = self.px
        _header, self.alias_count = self._section(body, "Aliases")
        card = self._card(body)
        intro = ttk.Label(card.body, style="Card.Caption.TLabel",
                          justify="left",
                          text="When the app keeps hearing other words, "
                               "say which command they mean.")
        intro.pack(anchor="w", pady=(0, px(8)))
        self._wrap(intro, 48 + 32)
        self.alias_list = ttk.Frame(card.body, style="CardBody.TFrame")
        self.alias_list.pack(fill="x")
        self._separator(card.body)

        add = ttk.Frame(card.body, style="CardBody.TFrame")
        add.pack(fill="x")
        add.columnconfigure(0, weight=3, uniform="alias")
        add.columnconfigure(2, weight=2, uniform="alias")
        ttk.Label(add, text="When I say", style="Card.Caption.TLabel").grid(
            row=0, column=0, sticky="w")
        ttk.Label(add, text="Run the command",
                  style="Card.Caption.TLabel").grid(row=0, column=2,
                                                    sticky="w")
        self.alias_heard = tk.StringVar()
        entry = ttk.Entry(add, textvariable=self.alias_heard,
                          style="Card.TEntry")
        entry.grid(row=1, column=0, sticky="ew")
        entry.bind("<Return>", lambda _e: self._add_alias())
        icons.make_label(add, "forward", size=12,
                         style="Card.Caption.TLabel").grid(
            row=1, column=1, padx=px(8))
        self.alias_target = tk.StringVar()
        self.alias_combo = ttk.Combobox(
            add, textvariable=self.alias_target, values=self._choices,
            state="readonly", style="Card.TCombobox", width=18)
        self.alias_combo.grid(row=1, column=2, sticky="ew")
        ui.IconButton(add, "add", text="Add", surface="card",
                      command=self._add_alias).grid(row=1, column=3,
                                                    padx=(px(8), 0))
        self.alias_status = ttk.Label(card.body, style="Card.Caption.TLabel")
        self._wrap(self.alias_status, 48 + 32)

    def _refresh_aliases(self):
        px = self.px
        frame = self.alias_list
        self._clear(frame)
        try:
            aliases = self.app.commands.aliases()
        except Exception as exc:
            log.debug("CommandsPage._refresh_aliases failed", exc_info=True)
            aliases = {}
            self._set_status(self.alias_status, False,
                             f"Could not read the aliases: {exc}")
        shown = logic.filter_aliases(aliases, self._words())
        self.alias_count.configure(
            text=logic.summary(len(aliases), len(shown)) if aliases else "")
        if not aliases:
            ttk.Label(frame, style="Card.Secondary.TLabel",
                      text="No aliases yet. Add one below, or from a "
                           "\"not understood\" entry on the Activity page."
                      ).pack(anchor="w", pady=(0, px(4)))
            return
        if not shown:
            ttk.Label(frame, text="No alias matches the search.",
                      style="Card.Caption.TLabel").pack(anchor="w")
            return
        frame.columnconfigure(0, weight=3, uniform="alias")
        frame.columnconfigure(2, weight=2, uniform="alias")
        for row, (heard, target) in enumerate(shown):
            ttk.Label(frame, text=f'"{heard}"', style="Card.TLabel").grid(
                row=row, column=0, sticky="w", pady=px(2))
            icons.make_label(frame, "forward", size=12,
                             style="Card.Caption.TLabel").grid(
                row=row, column=1, padx=px(8))
            ttk.Label(frame, text=target, style="Card.Secondary.TLabel").grid(
                row=row, column=2, sticky="w")
            ui.IconButton(frame, "delete", surface="card",
                          command=lambda h=heard: self._remove_alias(h)).grid(
                row=row, column=3, sticky="e", padx=(px(8), 0))

    def _add_alias(self):
        ok, message = self.app.commands.add_alias(self.alias_heard.get().strip(),
                                         self.alias_target.get())
        if ok:
            self.alias_heard.set("")
        self._set_status(self.alias_status, ok, message)

    def _remove_alias(self, heard):
        ok, message = self.app.commands.remove_alias(heard)
        self._set_status(self.alias_status, ok, message)

    # ========================================================
    # Profile
    # ========================================================

    def _build_profile(self, body):
        px = self.px
        self._section(body, "Profile")
        card = self._card(body)
        text = ttk.Label(card.body, style="Card.Caption.TLabel",
                         justify="left",
                         text="A profile file holds your settings, aliases "
                              "and commands: back them up or take them to "
                              "another computer.")
        text.pack(anchor="w")
        self._wrap(text, 48 + 32)
        line = ttk.Frame(card.body, style="CardBody.TFrame")
        line.pack(fill="x", pady=(px(12), 0))
        ui.IconButton(line, "upload", text="Export...", surface="card",
                      command=self._export).pack(side="left")
        ui.IconButton(line, "download", text="Import...", surface="card",
                      command=self.app.profiles.start_import).pack(
            side="left", padx=(px(8), 0))
        self.include_device = tk.BooleanVar(value=False)
        ttk.Checkbutton(line, text="Include this computer's microphone",
                        variable=self.include_device,
                        style="Card.Switch.TCheckbutton").pack(side="right")
        self.profile_status = ttk.Label(card.body, style="Card.Caption.TLabel")
        self._wrap(self.profile_status, 48 + 32)
        # bottom page padding
        ttk.Frame(body, height=px(24), style="TFrame").pack()

    def _export(self):
        self.app.profiles.export(include_device=bool(self.include_device.get()))

    def _on_profile(self, result):
        result = result or {}
        if result.get("message"):
            self._set_status(self.profile_status, result.get("ok", False),
                             result["message"])

    # ========================================================
    # Refresh
    # ========================================================

    def _set_status(self, label, ok, message):
        if not message:
            label.pack_forget()
            return
        label.configure(text=message, style="Card.Success.TLabel" if ok
                        else "Card.Error.TLabel")
        if not label.winfo_manager():
            label.pack(anchor="w", pady=(self.px(8), 0))

    def _on_language(self, _language=None):
        """The spoken language changed: new built-in phrases and choices."""
        self._builtin_set = logic.builtin_phrases(self.app.builtin_commands)
        try:
            self._choices = list(self.app.commands.choices())
        except Exception:
            log.debug("CommandsPage._on_language failed", exc_info=True)
            self._choices = []
        self.builtin_note.configure(
            text=gui_logic.builtin_note(self.app.language.code))
        self._refresh_all()

    def _refresh_all(self):
        words = self._words()
        if words:
            if not self.clear_search.winfo_manager():
                self.clear_search.pack(side="left", padx=(self.px(4), 0),
                                       after=self.search)
        else:
            self.clear_search.pack_forget()
        self._refresh_builtin()
        self._refresh_custom()
        self._refresh_aliases()
        self._update_search_result(words)

    def _update_search_result(self, words):
        if not words:
            self.search_result.configure(text="")
            return
        try:
            total = (sum(len(rows) for _g, rows in logic.filter_builtins(
                self.app.builtin_commands, words))
                + len(logic.filter_commands(self.app.commands.custom(), words))
                + len(logic.filter_aliases(self.app.commands.aliases(), words)))
        except Exception:
            log.debug("CommandsPage._update_search_result failed", exc_info=True)
            return
        self.search_result.configure(
            text="No matches" if not total
            else f"{total} match" + ("" if total == 1 else "es"))
