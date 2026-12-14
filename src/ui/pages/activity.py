"""Activity page (placeholder of the foundation; to be redesigned).

One row per utterance (time, heard text, result), merging the old Live
Capture and Unrecognised tabs. A "not understood" row can be mapped to a
command (alias). The raw engine log is available below the feed.
"""
import tkinter as tk
from tkinter import ttk

import gui_logic
from ui import components as ui
from ui import theme


class ActivityPage(ui.Page):
    title = "Activity"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        px = self.px
        pad = dict(padx=px(24))

        head = ttk.Frame(self, style="Content.TFrame")
        head.pack(fill="x", pady=(px(24), px(16)), **pad)
        ttk.Label(head, text="Activity", style="Title.TLabel").pack(
            side="left")
        ui.IconButton(head, "clear", command=app.clear_activity,
                      text="Clear").pack(side="right")

        card = ui.Card(self)
        card.pack(fill="x", **pad)
        self.tree = ttk.Treeview(card.body, columns=("heard", "result"),
                                 show="headings", height=10,
                                 selectmode="browse")
        for column, text, width in (("heard", "Heard", 320),
                                    ("result", "Result", 220)):
            self.tree.heading(column, text=text)
            self.tree.column(column, width=px(width))
        self.tree.pack(fill="x")

        row = ttk.Frame(card.body, style="CardBody.TFrame")
        row.pack(fill="x", pady=(px(12), 0))
        ttk.Label(row, text="Map to...", style="Card.TLabel").pack(
            side="left")
        self.target = tk.StringVar()
        self.target_combo = ttk.Combobox(
            row, textvariable=self.target, state="readonly", width=28,
            style="Card.TCombobox")
        self.target_combo.pack(side="left", padx=px(8))
        ui.IconButton(row, "map", command=self._map, text="Add alias",
                      surface="card").pack(side="left")
        self.status = ttk.Label(row, style="Card.Caption.TLabel")
        self.status.pack(side="left", padx=(px(12), 0))

        ttk.Label(self, text="Engine log", style="BodyStrong.TLabel").pack(
            anchor="w", pady=(px(24), px(8)), **pad)
        log_frame = ttk.Frame(self, style="Content.TFrame")
        log_frame.pack(fill="both", expand=True, pady=(0, px(24)), **pad)
        self.log = tk.Text(log_frame, height=8, wrap="word", state="disabled",
                           borderwidth=0, highlightthickness=1,
                           font=("Consolas", 10))
        scroll = ttk.Scrollbar(log_frame, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        self._style_log()

        self.subscribe("activity", self._on_record)
        self.subscribe("activity_cleared", lambda _p: self._reload())
        self.subscribe("log", self._append_log)
        self.subscribe("log_cleared", lambda _p: self._clear_log())
        self.subscribe("commands", lambda _p: self._load_targets())
        self._load_targets()
        self._reload()
        for entry in app.log_lines:
            self._append_log(entry)

    # ---- feed ----

    def _row(self, record):
        return (f"{record.stamp}  {record.heard}"
                + ("  (early)" if record.early else ""), record.result_text())

    def _reload(self):
        self.tree.delete(*self.tree.get_children())
        for record in reversed(self.app.activity):
            self.tree.insert("", "end", iid=str(record.id),
                             values=self._row(record))

    def _on_record(self, record):
        iid = str(record.id)
        if self.tree.exists(iid):
            self.tree.item(iid, values=self._row(record))
        else:
            self.tree.insert("", 0, iid=iid, values=self._row(record))

    def _load_targets(self):
        self.target_combo["values"] = self.app.command_choices()

    def _map(self):
        selection = self.tree.selection()
        record = (self.app.activity_log.get(int(selection[0]))
                  if selection else None)
        if record is None or record.status != gui_logic.ACTIVITY_UNRECOGNISED:
            self.status.configure(text="Select a 'Not understood' row first.",
                                  style="Card.Error.TLabel")
            return
        ok, message = self.app.add_alias(record.heard, self.target.get())
        self.status.configure(text=message, style="Card.Caption.TLabel"
                              if ok else "Card.Error.TLabel")

    # ---- log ----

    def _append_log(self, entry):
        self.log.configure(state="normal")
        self.log.insert("end", f"{entry.stamp}  {entry.text}\n", entry.tag)
        if int(self.log.index("end-1c").split(".")[0]) > 5000:
            self.log.delete("1.0", "1000.0")
        self.log.configure(state="disabled")
        self.log.see("end")

    def _clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _style_log(self):
        theme.style_classic(self.log, "field")
        c = theme.palette()
        self.log.tag_configure("recognized", foreground=c["accent_text"])
        self.log.tag_configure("recognized_early",
                               foreground=c["accent_text"],
                               font=("Consolas", 10, "italic"))
        self.log.tag_configure("command", foreground=c["listening"],
                               font=("Consolas", 10, "bold"))
        self.log.tag_configure("error", foreground=c["error"])

    def on_theme_changed(self):
        self._style_log()
