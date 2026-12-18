"""Persistent user settings stored as JSON in the app data directory."""
import json
import os
import tempfile
from dataclasses import asdict, dataclass, fields

import languages
from app_paths import app_data_dir

SETTINGS_FILE = "settings.json"
THEMES = ("system", "light", "dark")
OVERLAY_POSITIONS = ("top-right", "top-left", "top-center", "bottom-right",
                     "bottom-left", "bottom-center")

# String settings restricted to a fixed set of values.
CHOICES = {
    "theme": THEMES,
    "overlay_position": OVERLAY_POSITIONS,
    "language": languages.CODES,
}


@dataclass
class Settings:
    last_device_name: str = ""
    last_device_hostapi: str = ""
    auto_start: bool = True
    minimize_to_tray: bool = True
    start_minimized: bool = False
    theme: str = "system"
    sound_enabled: bool = True
    flash_enabled: bool = True
    check_updates: bool = True
    diagnostics_log: bool = True      # write logs/app.log (app_log.py)
    # Redesigned UI (ui/ package)
    onboarding_done: bool = False     # first-run onboarding completed
    overlay_position: str = "top-right"
    show_notes: bool = True           # speaker notes on the Home page
    language: str = languages.DEFAULT  # spoken command language (languages.py)


def settings_path():
    return app_data_dir() / SETTINGS_FILE


def _valid(name, default, value):
    if isinstance(default, bool):
        return isinstance(value, bool)
    if isinstance(default, str):
        if not isinstance(value, str):
            return False
        return value in CHOICES[name] if name in CHOICES else True
    return False


def load():
    """Load settings; missing/corrupt file or bad keys fall back to defaults."""
    settings = Settings()
    try:
        with open(settings_path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return settings

    if not isinstance(data, dict):
        return settings

    for field in fields(Settings):
        if field.name in data and _valid(field.name, field.default, data[field.name]):
            setattr(settings, field.name, data[field.name])
    return settings


def save(settings):
    """Atomically write settings. Returns True on success, False on failure."""
    path = settings_path()
    tmp_name = None
    try:
        fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(asdict(settings), f, indent=2, ensure_ascii=False)
        os.replace(tmp_name, path)
        return True
    except OSError:
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        return False
