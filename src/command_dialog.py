"""Add/edit dialog for a custom voice command (Commands page).

Non-blocking Toplevel: the result is delivered through ``on_saved(entry)``.
The validation and storage logic lives in command_editor.py.
"""
import tkinter as tk
from tkinter import ttk

import actions
import command_editor
import theme
from ui import components, icons
from ui import theme as ui_theme


def _dialog_base(parent, title, colors, dark):
    top = tk.Toplevel(parent)
    top.title(title)
    pad = ui_theme.px(parent, 24)
    top.configure(background=ui_theme.palette()["base"], padx=pad, pady=pad)
    try:
        if parent.winfo_viewable():
            top.transient(parent)
    except tk.TclError:
        pass
    top.update_idletasks()
    theme.set_dark_title_bar(theme.toplevel_hwnd(top), dark)
    return top


def _center_on(top, parent):
    try:
        top.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width()
                                    - top.winfo_reqwidth()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height()
                                    - top.winfo_reqheight()) // 3
        top.geometry(f"+{max(0, x)}+{max(0, y)}")
    except tk.TclError:
        pass


def _style_listbox(listbox, colors):
    """Colours of the step list (design tokens; COLORS kept for callers)."""
    ui_theme.style_classic(listbox, "field")
    listbox.config(highlightcolor=ui_theme.palette()["border"])


class CommandEditorDialog:
    def __init__(self, parent, colors, on_saved, entry=None, dark=False,
                 on_closed=None):
        """ENTRY: the command dict to edit (None = add a new command)."""
        self.parent = parent
        self.on_saved = on_saved
        self.on_closed = on_closed
        self.original_phrase = entry["phrase"] if entry else None
        self.steps = [command_editor.freeze_step(step)
                      for step in (entry or {}).get("steps", [])]
        self.closed = False

        top = _dialog_base(
            parent, "Edit command" if entry else "Add command", colors, dark
        )
        self.top = top
        top.protocol("WM_DELETE_WINDOW", self.cancel)
        top.bind("<Escape>", lambda _e: self.cancel())
        px = lambda value: ui_theme.px(top, value)  # noqa: E731
        top.columnconfigure(0, weight=1)

        ttk.Label(top, text="Edit command" if entry else "Add command",
                  style="Subtitle.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(top, style="Caption.TLabel",
                  text="Say the phrase during a slideshow and the steps run "
                       "in order.").grid(row=1, column=0, sticky="w",
                                         pady=(px(2), px(16)))

        # ---- phrase and name ----
        card = components.Card(top)
        card.grid(row=2, column=0, sticky="ew")
        form = card.body
        form.columnconfigure(1, weight=1)
        ttk.Label(form, text="Spoken phrase", style="Card.TLabel").grid(
            row=0, column=0, sticky="w", pady=px(2), padx=(0, px(16)))
        self.phrase_var = tk.StringVar(value=(entry or {}).get("phrase", ""))
        self.phrase_entry = ttk.Entry(form, textvariable=self.phrase_var,
                                      width=40, style="Card.TEntry")
        self.phrase_entry.grid(row=0, column=1, sticky="ew", pady=px(2))

        ttk.Label(form, text="Display name", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", pady=(px(8), px(2)),
            padx=(0, px(16)))
        name = (entry or {}).get("name", "")
        if entry and name == entry.get("phrase"):
            name = ""
        self.name_var = tk.StringVar(value=name)
        ttk.Entry(form, textvariable=self.name_var, width=40,
                  style="Card.TEntry").grid(row=1, column=1, sticky="ew",
                                            pady=(px(8), px(2)))
        ttk.Label(
            form, style="Card.Caption.TLabel",
            text="Optional. Shown in the log and the on-screen flash.",
        ).grid(row=2, column=1, sticky="w")

        # ---- step list ----
        steps_card = components.Card(top)
        steps_card.grid(row=3, column=0, sticky="nsew", pady=(px(12), 0))
        top.rowconfigure(3, weight=1)
        steps = steps_card.body
        steps.columnconfigure(0, weight=1)
        steps.rowconfigure(1, weight=1)
        ttk.Label(steps, text="Steps", style="Card.BodyStrong.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, px(8)))
        list_frame = ttk.Frame(steps, style="CardBody.TFrame")
        list_frame.grid(row=1, column=0, sticky="nsew")
        self.step_list = tk.Listbox(
            list_frame, height=5, exportselection=False, activestyle="none",
            borderwidth=0, highlightthickness=1, relief="flat",
            font=ui_theme.font("body"),
        )
        scroll = ttk.Scrollbar(list_frame, command=self.step_list.yview)
        self.step_list.config(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.step_list.pack(side="left", fill="both", expand=True)
        _style_listbox(self.step_list, colors)

        side = ttk.Frame(steps, style="CardBody.TFrame")
        side.grid(row=1, column=1, sticky="n", padx=(px(8), 0))
        for icon, command in (("chevron_up", lambda: self.move(-1)),
                              ("chevron_down", lambda: self.move(1)),
                              ("delete", self.remove_selected)):
            components.IconButton(side, icon, command=command,
                                  surface="card").pack(pady=(0, px(4)))

        # ---- add a step ----
        ttk.Separator(steps, orient="horizontal").grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=px(12))
        add = ttk.Frame(steps, style="CardBody.TFrame")
        add.grid(row=3, column=0, columnspan=2, sticky="ew")
        add.columnconfigure(1, weight=1)
        ttk.Label(add, text="Add a step", style="Card.BodyStrong.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, px(8)))

        ttk.Label(add, text="Slideshow action", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", pady=px(2), padx=(0, px(16)))
        labels = [label for label, _name in command_editor.action_choices()]
        self.action_var = tk.StringVar(value=labels[0])
        self.action_combo = ttk.Combobox(
            add, textvariable=self.action_var, values=labels,
            state="readonly", width=34, style="Card.TCombobox",
        )
        self.action_combo.grid(row=1, column=1, sticky="ew", pady=px(2))
        self.action_combo.bind("<<ComboboxSelected>>",
                               lambda _e: self.update_arg_state())
        components.IconButton(add, "add", text="Add", surface="card",
                              command=self.add_action).grid(
            row=1, column=2, sticky="ew", padx=(px(8), 0), pady=px(2))

        self.arg_label = ttk.Label(add, text="Argument", style="Card.TLabel")
        self.arg_label.grid(row=2, column=0, sticky="w", pady=px(2),
                            padx=(0, px(16)))
        self.arg_var = tk.StringVar()
        self.arg_entry = ttk.Entry(add, textvariable=self.arg_var,
                                   style="Card.TEntry")
        self.arg_entry.grid(row=2, column=1, sticky="ew", pady=px(2))
        self.arg_entry.bind("<Return>", lambda _e: self.add_action())
        self.arg_hint = ttk.Label(add, style="Card.Caption.TLabel")
        self.arg_hint.grid(row=3, column=1, sticky="w")

        ttk.Label(add, text="Key or hotkey", style="Card.TLabel").grid(
            row=4, column=0, sticky="w", pady=(px(8), px(2)),
            padx=(0, px(16)))
        self.keys_var = tk.StringVar()
        keys_entry = ttk.Entry(add, textvariable=self.keys_var,
                               style="Card.TEntry")
        keys_entry.grid(row=4, column=1, sticky="ew", pady=(px(8), px(2)))
        keys_entry.bind("<Return>", lambda _e: self.add_keys())
        components.IconButton(add, "keyboard", text="Add", surface="card",
                              command=self.add_keys).grid(
            row=4, column=2, sticky="ew", padx=(px(8), 0),
            pady=(px(8), px(2)))
        ttk.Label(
            add, style="Card.Caption.TLabel",
            text="e.g. right, f5, ctrl+s, ctrl+shift+s",
        ).grid(row=5, column=1, sticky="w")

        ttk.Label(add, text="Type text", style="Card.TLabel").grid(
            row=6, column=0, sticky="w", pady=(px(8), px(2)),
            padx=(0, px(16)))
        self.text_var = tk.StringVar()
        text_entry = ttk.Entry(add, textvariable=self.text_var,
                               style="Card.TEntry")
        text_entry.grid(row=6, column=1, sticky="ew", pady=(px(8), px(2)))
        text_entry.bind("<Return>", lambda _e: self.add_text())
        components.IconButton(add, "text", text="Add", surface="card",
                              command=self.add_text).grid(
            row=6, column=2, sticky="ew", padx=(px(8), 0),
            pady=(px(8), px(2)))

        self.step_error = tk.StringVar()
        ttk.Label(add, textvariable=self.step_error,
                  style="Card.Error.TLabel", wraplength=px(440)).grid(
            row=7, column=0, columnspan=3, sticky="w")

        note = ttk.Frame(top, style="TFrame")
        note.grid(row=4, column=0, sticky="ew", pady=(px(12), 0))
        icons.make_label(note, "info", size=12,
                         style="Caption.TLabel").pack(side="left", anchor="n",
                                                      pady=(px(2), 0))
        ttk.Label(
            note, style="Caption.TLabel", wraplength=px(480), justify="left",
            text=("Slideshow actions use PowerPoint directly while a "
                  "slideshow runs. Keys and typed text are only sent while "
                  "PowerPoint is the window in front."),
        ).pack(side="left", padx=(px(8), 0))

        # ---- save / cancel ----
        self.error_var = tk.StringVar()
        ttk.Label(top, textvariable=self.error_var, style="Error.TLabel",
                  wraplength=px(480)).grid(row=5, column=0, sticky="w",
                                           pady=(px(6), 0))
        buttons = ttk.Frame(top, style="TFrame")
        buttons.grid(row=6, column=0, sticky="e", pady=(px(12), 0))
        ttk.Button(buttons, text="Save", command=self.save,
                   style="Accent.TButton", width=10).pack(side="left")
        ttk.Button(buttons, text="Cancel", command=self.cancel,
                   width=10).pack(side="left", padx=(px(8), 0))

        theme.restyle_combobox_popdown(self.action_combo, colors)
        self.refresh_steps()
        self.update_arg_state()
        _center_on(top, parent)
        try:
            top.grab_set()
        except tk.TclError:
            pass
        self.phrase_entry.focus_set()

    # ---------- steps ----------

    def selected_action(self):
        return command_editor.action_for_label(self.action_var.get())

    def update_arg_state(self):
        name = self.selected_action()
        needs = command_editor.action_needs_arg(name)
        self.arg_entry.config(state="normal" if needs else "disabled")
        hint = command_editor.ARG_HINTS.get(name, "")
        self.arg_hint.config(text=hint)
        if hint:
            self.arg_hint.grid()
        else:
            self.arg_hint.grid_remove()
        if not needs:
            self.arg_var.set("")
        label = {actions.GOTO: "Slide number"}.get(name, "Argument")
        self.arg_label.config(text=label)

    def refresh_steps(self, select=None):
        self.step_list.delete(0, "end")
        for index, step in enumerate(self.steps, start=1):
            self.step_list.insert(
                "end", f"{index}. {command_editor.describe_steps([step])}"
            )
        if select is not None and 0 <= select < len(self.steps):
            self.step_list.selection_set(select)
            self.step_list.see(select)

    def _add(self, build, *args):
        try:
            step = build(*args)
        except ValueError as exc:
            self.step_error.set(str(exc))
            return False
        self.step_error.set("")
        self.error_var.set("")
        self.steps.append(step)
        self.refresh_steps(select=len(self.steps) - 1)
        return True

    def add_action(self):
        self._add(command_editor.build_action_step, self.selected_action(),
                  self.arg_var.get())

    def add_keys(self):
        if self._add(command_editor.build_key_step, self.keys_var.get()):
            self.keys_var.set("")

    def add_text(self):
        if self._add(command_editor.build_text_step, self.text_var.get()):
            self.text_var.set("")

    def selected_index(self):
        selection = self.step_list.curselection()
        return selection[0] if selection else -1

    def move(self, delta):
        index = self.selected_index()
        if index < 0:
            self.step_error.set("Select a step first.")
            return
        self.steps, index = command_editor.move_step(self.steps, index, delta)
        self.refresh_steps(select=index)

    def remove_selected(self):
        index = self.selected_index()
        if index < 0:
            self.step_error.set("Select a step first.")
            return
        self.steps, index = command_editor.remove_step(self.steps, index)
        self.refresh_steps(select=index)

    # ---------- save / close ----------

    def save(self):
        try:
            entry = command_editor.save_command(
                self.phrase_var.get(), self.steps, self.name_var.get(),
                original_phrase=self.original_phrase,
            )
        except ValueError as exc:
            self.error_var.set(str(exc))
            return
        except OSError as exc:
            self.error_var.set(f"Could not save the command: {exc}")
            return
        self.close()
        if self.on_saved is not None:
            self.on_saved(entry)

    def cancel(self):
        self.close()

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self.top.grab_release()
            self.top.destroy()
        except tk.TclError:
            pass
        if self.on_closed is not None:
            self.on_closed()


class ImportModeDialog:
    """Asks Merge or Replace (and whether to take the profile's microphone).

    ``on_choice(mode, include_device)`` is called with mode "merge" or
    "replace"; nothing is called when the user cancels.
    """

    def __init__(self, parent, colors, text, on_choice, offer_device=False,
                 dark=False):
        self.on_choice = on_choice
        self.closed = False
        top = _dialog_base(parent, "Import profile", colors, dark)
        self.top = top
        top.resizable(False, False)
        top.protocol("WM_DELETE_WINDOW", self.cancel)
        top.bind("<Escape>", lambda _e: self.cancel())

        ttk.Label(top, text="Import profile", style="Subtitle.TLabel").pack(
            anchor="w", pady=(0, ui_theme.px(top, 8)))
        ttk.Label(top, text=text, wraplength=ui_theme.px(top, 440),
                  justify="left").pack(anchor="w")
        self.device_var = tk.BooleanVar(value=False)
        if offer_device:
            ttk.Checkbutton(
                top, variable=self.device_var,
                text="Also use the microphone saved in the profile",
                style="Switch.TCheckbutton",
            ).pack(anchor="w", pady=(ui_theme.px(top, 12), 0))

        buttons = ttk.Frame(top, style="TFrame")
        buttons.pack(fill="x", pady=(ui_theme.px(top, 20), 0))
        ttk.Button(buttons, text="Cancel", command=self.cancel).pack(
            side="right")
        ttk.Button(buttons, text="Replace",
                   command=lambda: self.choose("replace")).pack(
            side="right", padx=(0, 8))
        merge = ttk.Button(buttons, text="Merge", style="Accent.TButton",
                           command=lambda: self.choose("merge"))
        merge.pack(side="right", padx=(0, 8))

        _center_on(top, parent)
        try:
            top.grab_set()
        except tk.TclError:
            pass
        merge.focus_set()

    def choose(self, mode):
        include_device = bool(self.device_var.get())
        self.close()
        self.on_choice(mode, include_device)

    def cancel(self):
        self.close()

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self.top.grab_release()
            self.top.destroy()
        except tk.TclError:
            pass
