"""Aliases (heard phrase -> command) and custom commands."""
from tkinter import messagebox

import command_map
import power_point_voice_controller as engine
import user_aliases
from command_dialog import CommandEditorDialog


class Commands:
    """Read and change aliases and custom commands. Emits "aliases" and
    "commands" after a change."""

    def __init__(self, app):
        self.app = app
        self.editor = None             # the open CommandEditorDialog

    # -------- aliases --------

    @staticmethod
    def aliases():
        """{heard phrase: command phrase}."""
        return user_aliases.all_aliases()

    @staticmethod
    def choices():
        """Command phrases an alias can point to (built-in and custom)."""
        return engine.command_choices()

    def add_alias(self, phrase, target):
        """Map a heard PHRASE to command TARGET. Returns (ok, message)."""
        if not phrase:
            return False, "Select a heard phrase first."
        if not target:
            return False, "Choose the command it should trigger."
        try:
            heard = user_aliases.add_alias(phrase, target)
        except ValueError as exc:
            return False, str(exc)
        except OSError as exc:
            return False, f"Could not save the alias: {exc}"
        self.app.activity.misheard.remove(phrase)
        self.app.emit("aliases", None)
        return True, f'Saved: "{heard}" now means "{target}".'

    def remove_alias(self, heard):
        try:
            user_aliases.remove_alias(heard)
        except (ValueError, OSError) as exc:
            return False, f"Could not remove the alias: {exc}"
        self.app.emit("aliases", None)
        return True, f'Removed the alias "{heard}".'

    # -------- custom commands --------

    @staticmethod
    def custom():
        """Custom command dicts {"phrase", "name", "steps"}."""
        return command_map.all_commands()

    def open_editor(self, entry=None, on_saved=None):
        """Open the add (ENTRY None) / edit dialog. ON_SAVED(entry) runs
        after a save; "commands" is emitted too."""
        if self.editor is not None and not self.editor.closed:
            self.editor.top.lift()
            return

        def saved(new_entry):
            self.app.emit("commands", None)
            if on_saved is not None:
                on_saved(new_entry)

        def closed():
            self.editor = None

        self.editor = CommandEditorDialog(
            self.app.root, self.app.legacy_colors(), on_saved=saved,
            entry=entry, dark=self.app.theme_name == "dark", on_closed=closed,
        )

    def remove_command(self, phrase, confirm=True):
        """Remove a custom command. Returns (ok, message); (False, "") when
        the user cancelled the confirmation."""
        if confirm and not messagebox.askyesno(
                "Remove command", f'Remove the command "{phrase}"?',
                parent=self.app.root):
            return False, ""
        try:
            command_map.remove_command(phrase)
        except OSError as exc:
            return False, f"Could not remove the command: {exc}"
        self.app.emit("commands", None)
        return True, f'Removed the command "{phrase}".'
