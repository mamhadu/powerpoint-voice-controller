"""Locations of per-user data (settings, aliases) for the app."""
import os
from pathlib import Path

APP_DIR_NAME = "PowerPointVoiceController"


def app_data_dir():
    """Return (and create) %APPDATA%\\PowerPointVoiceController.

    The ``PPVC_DATA_DIR`` environment variable overrides it, which tests use
    to keep their files out of the real profile.
    """
    override = os.environ.get("PPVC_DATA_DIR")
    base = Path(override) if override else (
        Path(os.environ.get("APPDATA", Path.home())) / APP_DIR_NAME
    )
    base.mkdir(parents=True, exist_ok=True)
    return base
