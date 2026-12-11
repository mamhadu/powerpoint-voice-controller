"""Pure, display-free helpers for the GUI (unit-tested without Tk).

Nothing here imports tkinter, the engine, a sound card or the network, so
the logic can be tested anywhere.
"""
import math
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

# ------------------------------------------------------------
# Status colours (indicator light, tray icon dot)
# ------------------------------------------------------------

COLOR_GREY = "#9a9a9a"
COLOR_RED = "#e03b3b"
COLOR_GREEN = "#2fb344"
COLOR_AMBER = "#f0a020"

# Same string values as the engine's AUDIO_* constants.
STATE_NONE = "none"
STATE_NOT_READY = "not_ready"
STATE_READY = "ready"


def status_color(running, audio_state):
    """Colour of the status light: grey = no device, red = not ready,
    green = listening."""
    if not running:
        return COLOR_GREY
    if audio_state == STATE_READY:
        return COLOR_GREEN
    if audio_state == STATE_NOT_READY:
        return COLOR_RED
    return COLOR_GREY


def status_text(running, audio_state):
    if not running:
        return "No device available"
    if audio_state == STATE_READY:
        return "Device ready"
    if audio_state == STATE_NOT_READY:
        return "Device not ready"
    return "No device available"


def tray_status_color(running, audio_state):
    """Colour of the dot overlaid on the tray icon (same as the light)."""
    return status_color(running, audio_state)


def tray_tooltip(app_name, version, running, recognition_enabled, audio_state):
    """Tray tooltip text (Windows limits it to 127 characters)."""
    if not running:
        state = "Stopped"
    elif audio_state == STATE_READY:
        state = "Listening" if recognition_enabled else "Paused (F8)"
    elif audio_state == STATE_NOT_READY:
        state = "Waiting for the microphone (not ready)"
    else:
        state = "Waiting for the microphone"
    return f"{app_name} v{version} - {state}"[:127]


# ------------------------------------------------------------
# Microphone level meter
# ------------------------------------------------------------

METER_FLOOR_DB = -60.0
SPEECH_ZONE_DB = (-36.0, -12.0)   # where normal speech should peak
WARN_DB = -12.0                   # above this the bar turns amber
HOT_DB = -3.0                     # above this the bar turns red (clipping)


def level_to_db(level):
    """Linear peak level (0..1) to dB, clamped to METER_FLOOR_DB..0."""
    try:
        level = float(level)
    except (TypeError, ValueError):
        return METER_FLOOR_DB
    if not level > 0.0:
        return METER_FLOOR_DB
    return max(METER_FLOOR_DB, min(0.0, 20.0 * math.log10(level)))


def db_to_fraction(db):
    """Position (0..1) of a dB value on the meter scale."""
    return max(0.0, min(1.0, (db - METER_FLOOR_DB) / -METER_FLOOR_DB))


def level_to_fraction(level, ready=True):
    """Meter fill (0..1) for a linear level; 0 when the stream is not ready."""
    if not ready:
        return 0.0
    return db_to_fraction(level_to_db(level))


def meter_zone(level, ready=True):
    """'off' | 'ok' | 'warn' | 'hot' - decides the bar colour."""
    if not ready:
        return "off"
    db = level_to_db(level)
    if db >= HOT_DB:
        return "hot"
    if db >= WARN_DB:
        return "warn"
    return "ok"


# ------------------------------------------------------------
# Remembered recording device
# ------------------------------------------------------------

def device_key(device):
    """Identity of a recording endpoint: (name, host API), case-insensitive."""
    return (
        str(device.get("name", "")).strip().lower(),
        str(device.get("hostapi", "")).strip().lower(),
    )


def remembered_device(name, hostapi):
    """Stub device for the saved selection; None means 'Windows default'."""
    if not isinstance(name, str) or not name.strip():
        return None
    return {"name": name.strip(), "hostapi": str(hostapi or "").strip(),
            "index": None}


@dataclass
class DeviceEntry:
    label: str
    device: dict      # None = Windows default
    connected: bool = True


def device_label(device, bluetooth=False, is_default=False):
    kind = " (Bluetooth)" if bluetooth else ""
    marker = " [default]" if is_default else ""
    return f"{device['name']}{kind} - {device['hostapi']}{marker}"


def build_device_entries(devices, default_device, selected,
                         default_label, is_bluetooth=None):
    """Build the combobox entries and the index to select.

    Entry 0 is always the Windows default. When the remembered device is
    not among the connected ones an extra "<name> (not connected)" entry is
    appended and selected, so the app never silently picks another device.
    Returns (entries, selected_index).
    """
    is_bluetooth = is_bluetooth or (lambda _name: False)
    default_key = device_key(default_device) if default_device else None
    selected_key = device_key(selected) if selected else None

    entries = [DeviceEntry(default_label, None)]
    selected_index = 0

    for device in devices:
        key = device_key(device)
        entries.append(DeviceEntry(
            device_label(
                device,
                bluetooth=is_bluetooth(device["name"]),
                is_default=key == default_key,
            ),
            device,
        ))
        if selected_key is not None and key == selected_key:
            selected_index = len(entries) - 1

    if selected_key is not None and selected_index == 0:
        stub = {"name": selected["name"],
                "hostapi": selected.get("hostapi", ""), "index": None}
        entries.append(
            DeviceEntry(f"{selected['name']} (not connected)", stub, False)
        )
        selected_index = len(entries) - 1

    return entries, selected_index


# ------------------------------------------------------------
# Mis-hear log
# ------------------------------------------------------------

class MisheardLog:
    """Recent unmatched phrases, newest first, deduplicated with a count."""

    MAX_WORDS = 8
    MAX_ENTRIES = 50

    def __init__(self, max_entries=MAX_ENTRIES, max_words=MAX_WORDS):
        self.max_entries = max_entries
        self.max_words = max_words
        self._items = {}          # phrase -> count, oldest first
        self._lock = threading.Lock()

    @staticmethod
    def _clean(text):
        return " ".join(str(text or "").lower().split())

    def add(self, text):
        """Record a phrase. Returns False when it was ignored."""
        phrase = self._clean(text)
        if not phrase or len(phrase.split()) > self.max_words:
            return False
        with self._lock:
            count = self._items.pop(phrase, 0) + 1
            self._items[phrase] = count          # re-inserted = newest
            while len(self._items) > self.max_entries:
                del self._items[next(iter(self._items))]
        return True

    def items(self):
        """[(phrase, count)] newest first."""
        with self._lock:
            return list(reversed(list(self._items.items())))

    def remove(self, text):
        with self._lock:
            return self._items.pop(self._clean(text), None) is not None

    def clear(self):
        with self._lock:
            self._items.clear()

    def __len__(self):
        with self._lock:
            return len(self._items)


# ------------------------------------------------------------
# On-screen flash
# ------------------------------------------------------------

def flash_alpha(elapsed, hold=0.6, fade=0.4, max_alpha=0.92):
    """Opacity of the flash `elapsed` seconds after it appeared; 0 when over."""
    if elapsed < 0:
        return max_alpha
    if elapsed < hold:
        return max_alpha
    if elapsed >= hold + fade:
        return 0.0
    return max_alpha * (1.0 - (elapsed - hold) / fade)


# ------------------------------------------------------------
# Resources and update messages
# ------------------------------------------------------------

def base_dir():
    """Folder that contains assets/: sys._MEIPASS when frozen, else the repo."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def asset_path(name):
    return base_dir() / "assets" / name


def update_banner_text(info):
    return f"Version {info.version} is available"


def update_check_message(info, current_version):
    """Text for the 'Check for updates now' result label."""
    if info is not None:
        return update_banner_text(info)
    if str(current_version).endswith("-dev"):
        return "Development build: update check skipped."
    return "You are up to date (or GitHub could not be reached)."
