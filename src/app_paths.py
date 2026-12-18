"""Locations of per-user data (settings, aliases) for the app."""
import os
from pathlib import Path

APP_DIR_NAME = "PowerPointVoiceController"

# Written into the data folder so "Reset the app" can tell it is the app's
# own before deleting it (see app_reset).
MARKER_FILE = ".ppvc-data"

# Everything the app itself keeps in its data folder.
APP_FILES = frozenset({
    MARKER_FILE, "settings.json", "user_aliases.json", "command_map.json",
    "models", "logs",
})


def holds_only_app_files(folder):
    """True when FOLDER contains nothing but the app's own files (and
    leftover *.tmp files of an interrupted save)."""
    try:
        return all(entry.name in APP_FILES or entry.suffix == ".tmp"
                   for entry in Path(folder).iterdir())
    except OSError:
        return False


def is_app_data_folder(folder):
    """True when FOLDER carries the marker or holds only the app's files."""
    folder = Path(folder)
    return (folder / MARKER_FILE).is_file() or holds_only_app_files(folder)


def app_data_dir():
    """Return (and create) %APPDATA%\\PowerPointVoiceController.

    The ``PPVC_DATA_DIR`` environment variable overrides it, which tests use
    to keep their files out of the real profile. The marker file is added
    only to a folder the app created, its usual folder or one that holds
    nothing else, never to an unrelated folder an override points at.
    """
    override = os.environ.get("PPVC_DATA_DIR")
    base = Path(override) if override else (
        Path(os.environ.get("APPDATA", Path.home())) / APP_DIR_NAME
    )
    base.mkdir(parents=True, exist_ok=True)
    marker = base / MARKER_FILE
    if not marker.exists() and (base.name == APP_DIR_NAME
                                or holds_only_app_files(base)):
        try:
            marker.write_text(
                "PowerPoint Voice Controller data folder. \"Reset the app\" "
                "deletes this folder.\n", encoding="utf-8")
        except OSError:
            pass
    return base
