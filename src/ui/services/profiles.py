"""Export and import of profiles (settings, aliases, custom commands)."""
import os
from tkinter import filedialog, messagebox

import gui_logic
import profile_io
from command_dialog import ImportModeDialog


def _filetypes():
    return [
        ("Voice Controller profile", f"*{profile_io.PROFILE_EXTENSION}"),
        ("All files", "*.*"),
    ]


class Profiles:
    """Ask for a file and export or import. Emits "profile" with
    dict(ok=bool, message=str) for each result."""

    def __init__(self, app):
        self.app = app

    def _result(self, ok, message):
        self.app.emit("profile", {"ok": ok, "message": message})
        return ok, message

    def export(self, include_device=False):
        """Returns (ok, message); (False, "") when cancelled."""
        path = filedialog.asksaveasfilename(
            parent=self.app.root, title="Export profile",
            defaultextension=profile_io.PROFILE_EXTENSION,
            filetypes=_filetypes(),
            initialfile=gui_logic.default_profile_filename(
                profile_io.PROFILE_EXTENSION),
        )
        if not path:
            return False, ""
        path = gui_logic.ensure_profile_extension(
            path, profile_io.PROFILE_EXTENSION)
        try:
            saved = profile_io.export_profile(path,
                                              include_device=include_device)
        except OSError as exc:
            return self._result(False, f"Could not export the profile: {exc}")
        return self._result(True, f"Profile exported to {saved}")

    def start_import(self):
        """Ask for a file, then Merge/Replace; the result arrives as a
        "profile" event (settings/aliases/commands events follow)."""
        root = self.app.root
        path = filedialog.askopenfilename(
            parent=root, title="Import profile", filetypes=_filetypes())
        if not path:
            return
        try:
            profile = profile_io.read_profile(path, strict=False)
        except profile_io.ProfileError as exc:
            self._result(False, str(exc))
            messagebox.showerror("Import profile", str(exc), parent=root)
            return
        ImportModeDialog(
            root, self.app.legacy_colors(),
            gui_logic.profile_preview_text(profile, os.path.basename(path)),
            on_choice=lambda mode, device: self.run_import(path, mode, device),
            offer_device=gui_logic.profile_has_device(profile),
            dark=self.app.theme_name == "dark",
        )

    def run_import(self, path, mode, include_device):
        root = self.app.root
        try:
            summary = profile_io.import_profile(
                path, mode=mode, include_device=include_device)
        except (profile_io.ProfileError, OSError) as exc:
            message = (str(exc) if isinstance(exc, profile_io.ProfileError)
                       else f"The profile could not be imported: {exc}")
            self._result(False, message)
            messagebox.showerror("Import profile", message, parent=root)
            return
        self.app.reload_settings()
        self.app.emit("aliases", None)
        self.app.emit("commands", None)
        self._result(not summary.errors, f"Profile imported ({mode}).")
        messagebox.showinfo("Profile imported", summary.text(), parent=root)
