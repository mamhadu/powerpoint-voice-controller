"""Commands page (placeholder of the foundation; to be redesigned).

Custom commands (add/edit/remove through the existing editor dialog),
saved aliases (remove) and the built-in voice commands.
"""
from tkinter import ttk

import command_editor
from ui import components as ui


class CommandsPage(ui.Page):
    title = "Commands"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        px = self.px
        scroll = ui.ScrollFrame(self)
        scroll.pack(fill="both", expand=True)
        body = scroll.body
        pad = dict(padx=px(24))

        ttk.Label(body, text="Commands", style="Title.TLabel").pack(
            anchor="w", pady=(px(24), px(4)), **pad)
        ttk.Label(body, style="Secondary.TLabel", wraplength=px(720),
                  text="Your own voice commands: say the phrase and its "
                       "steps run in order. A phrase that equals a built-in "
                       "one replaces it.").pack(anchor="w", pady=(0, px(16)),
                                                **pad)

        # ---- custom commands ----
        header = ui.SectionHeader(body, "Custom commands")
        header.pack(fill="x", pady=(0, px(8)), **pad)
        card = ui.Card(body)
        card.pack(fill="x", **pad)
        self.tree = ttk.Treeview(card.body, columns=("steps",), height=6,
                                 selectmode="browse")
        self.tree.heading("#0", text="Phrase")
        self.tree.heading("steps", text="Steps")
        self.tree.column("#0", width=px(220))
        self.tree.pack(fill="x")
        self.tree.bind("<Double-Button-1>", lambda _e: self._edit())
        row = ttk.Frame(card.body, style="CardBody.TFrame")
        row.pack(fill="x", pady=(px(12), 0))
        ui.IconButton(row, "add", command=lambda: app.open_command_editor(),
                      text="Add", surface="card", accent=True).pack(
            side="left")
        ui.IconButton(row, "edit", command=self._edit, text="Edit",
                      surface="card").pack(side="left", padx=(px(8), 0))
        ui.IconButton(row, "delete", command=self._remove, text="Remove",
                      surface="card").pack(side="left", padx=(px(8), 0))
        self.status = ttk.Label(row, style="Card.Caption.TLabel")
        self.status.pack(side="left", padx=(px(12), 0))

        # ---- aliases ----
        ui.SectionHeader(body, "Aliases (heard phrase -> command)").pack(
            fill="x", pady=(px(24), px(8)), **pad)
        alias_card = ui.Card(body)
        alias_card.pack(fill="x", **pad)
        self.alias_tree = ttk.Treeview(alias_card.body, columns=("target",),
                                       height=4, selectmode="browse")
        self.alias_tree.heading("#0", text="Heard")
        self.alias_tree.heading("target", text="Command")
        self.alias_tree.pack(fill="x")
        row = ttk.Frame(alias_card.body, style="CardBody.TFrame")
        row.pack(fill="x", pady=(px(12), 0))
        ui.IconButton(row, "delete", command=self._remove_alias,
                      text="Remove", surface="card").pack(side="left")
        self.alias_status = ttk.Label(row, style="Card.Caption.TLabel")
        self.alias_status.pack(side="left", padx=(px(12), 0))

        # ---- built-in ----
        ui.SectionHeader(body, "Built-in commands (always available)").pack(
            fill="x", pady=(px(24), px(8)), **pad)
        builtin = ui.Card(body)
        builtin.pack(fill="x", pady=(0, px(24)), **pad)
        for index, (phrase, meaning) in enumerate(app.builtin_commands):
            ttk.Label(builtin.body, text=f'"{phrase}"',
                      style="Card.TLabel").grid(row=index, column=0,
                                                sticky="w", pady=1,
                                                padx=(0, px(16)))
            ttk.Label(builtin.body, text=meaning,
                      style="Card.Caption.TLabel").grid(row=index, column=1,
                                                        sticky="w")

        self.subscribe("commands", lambda _p: self._refresh())
        self.subscribe("aliases", lambda _p: self._refresh_aliases())
        self._refresh()
        self._refresh_aliases()

    def _refresh(self):
        self.tree.delete(*self.tree.get_children())
        self.entries = self.app.custom_commands()
        for index, entry in enumerate(self.entries):
            self.tree.insert("", "end", iid=str(index), text=entry["phrase"],
                             values=(command_editor.command_row(entry),))

    def _selected(self):
        selection = self.tree.selection()
        if selection:
            return self.entries[int(selection[0])]
        return None

    def _edit(self):
        entry = self._selected()
        if entry is None:
            self.status.configure(text="Select a command to edit.",
                                  style="Card.Error.TLabel")
            return
        self.app.open_command_editor(entry)

    def _remove(self):
        entry = self._selected()
        if entry is None:
            self.status.configure(text="Select a command to remove.",
                                  style="Card.Error.TLabel")
            return
        ok, message = self.app.remove_command(entry["phrase"])
        if message:
            self.status.configure(text=message, style="Card.Caption.TLabel"
                                  if ok else "Card.Error.TLabel")

    def _refresh_aliases(self):
        self.alias_tree.delete(*self.alias_tree.get_children())
        for heard, target in sorted(self.app.aliases().items()):
            self.alias_tree.insert("", "end", iid=heard, text=heard,
                                   values=(target,))

    def _remove_alias(self):
        selection = self.alias_tree.selection()
        if not selection:
            self.alias_status.configure(text="Select an alias to remove.",
                                        style="Card.Error.TLabel")
            return
        ok, message = self.app.remove_alias(selection[0])
        self.alias_status.configure(text=message, style="Card.Caption.TLabel"
                                    if ok else "Card.Error.TLabel")
