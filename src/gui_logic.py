"""Pure, display-free helpers for the GUI (unit-tested without Tk).

Nothing here imports tkinter, the engine, a sound card or the network, so
the logic can be tested anywhere.
"""
import datetime
import math
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from ui import tokens

# ------------------------------------------------------------
# Status colours (tray icon dot; theme independent, see ui/tokens.py)
# ------------------------------------------------------------

COLOR_GREY = tokens.STATUS_SOLID["idle"].lower()
COLOR_RED = tokens.STATUS_SOLID["error"].lower()
COLOR_GREEN = tokens.STATUS_SOLID["listening"].lower()
COLOR_AMBER = tokens.STATUS_SOLID["paused"].lower()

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


# ------------------------------------------------------------
# Application state (one word used by the UI, the tray and the tokens)
# ------------------------------------------------------------

APP_LISTENING = "listening"        # running, device ready, voice enabled
APP_PAUSED = "paused"              # running, device ready, voice paused (F8)
APP_STARTING = "starting"          # start requested, worker not up yet
APP_NO_DEVICE = "no_device"        # running, waiting for the microphone
APP_NOT_READY = "not_ready"        # running, device present but not ready
APP_STOPPED = "stopped"            # not running
APP_MODEL_MISSING = "model_missing"  # not running, speech model missing

APP_STATES = (APP_LISTENING, APP_PAUSED, APP_STARTING, APP_NO_DEVICE,
              APP_NOT_READY, APP_STOPPED, APP_MODEL_MISSING)

APP_STATE_TEXT = {
    APP_LISTENING: "Listening",
    APP_PAUSED: "Paused (F8 to resume)",
    APP_STARTING: "Starting...",
    APP_NO_DEVICE: "Waiting for the microphone",
    APP_NOT_READY: "Microphone not ready",
    APP_STOPPED: "Stopped",
    APP_MODEL_MISSING: "Speech model not installed",
}


def app_state(running, audio_state, voice_enabled, model_missing=False,
              starting=False):
    """Collapse the engine flags into one APP_* state."""
    if not running:
        if starting:
            return APP_STARTING
        return APP_MODEL_MISSING if model_missing else APP_STOPPED
    if audio_state == STATE_READY:
        return APP_LISTENING if voice_enabled else APP_PAUSED
    if audio_state == STATE_NOT_READY:
        return APP_NOT_READY
    return APP_NO_DEVICE


def app_state_text(state):
    return APP_STATE_TEXT.get(state, str(state).replace("_", " ").capitalize())


def app_state_tray_color(state):
    """Vivid tray dot colour of an APP_* state (see tokens.STATUS_SOLID)."""
    key = tokens.STATE_COLOR_KEYS.get(state, "idle")
    return tokens.STATUS_SOLID[key].lower()


def tray_tooltip(app_name, version, running, recognition_enabled, audio_state,
                 slide_state=None):
    """Tray tooltip text (Windows limits it to 127 characters).

    With a running slideshow (``slide_state`` from ``powerpoint.state()``)
    the slide position is appended, e.g. "... - Listening - Slide 8/24".
    """
    if not running:
        state = "Stopped"
    elif audio_state == STATE_READY:
        state = "Listening" if recognition_enabled else "Paused (F8)"
    elif audio_state == STATE_NOT_READY:
        state = "Waiting for the microphone (not ready)"
    else:
        state = "Waiting for the microphone"
    position = slide_position(slide_state)
    suffix = f" - Slide {position}" if position else ""
    head = f"{app_name} v{version} - {state}"
    return head[:127 - len(suffix)] + suffix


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


# ------------------------------------------------------------
# Built-in voice commands (help on the Control and Commands tabs)
# ------------------------------------------------------------

BUILTIN_COMMANDS = (
    ("Next slide (please)", "Advances one slide"),
    ("Previous slide (please)", "Goes back one slide"),
    ("Go to slide five / slide 21", "Jumps to that slide number"),
    ("First slide / Go to the beginning", "Jumps to the first slide"),
    ("Last slide", "Jumps to the last slide"),
    ("Go back", "Returns to the slide you jumped from"),
    ("Black screen / White screen", "Blanks the screen black or white"),
    ("Resume", "Brings the slide back after a blank screen"),
    ("Start presentation", "Starts the slideshow"),
    ("End / Stop presentation", "Exits the slideshow"),
)

# Portugal Portuguese ("slide" works wherever "diapositivo" is shown).
BUILTIN_COMMANDS_PT = (
    ("Próximo diapositivo / Diapositivo seguinte / Seguinte",
     "Advances one slide"),
    ("Diapositivo anterior / Anterior", "Goes back one slide"),
    ("Ir para o diapositivo cinco / Diapositivo 21",
     "Jumps to that slide number"),
    ("Primeiro diapositivo / Voltar ao início", "Jumps to the first slide"),
    ("Último diapositivo", "Jumps to the last slide"),
    ("Voltar atrás", "Returns to the slide you jumped from"),
    ("Ecrã preto / Ecrã branco", "Blanks the screen black or white"),
    ("Continuar / Retomar", "Brings the slide back after a blank screen"),
    ("Iniciar apresentação", "Starts the slideshow"),
    ("Terminar / Parar apresentação", "Exits the slideshow"),
)

_BUILTIN_BY_LANGUAGE = {"pt-PT": BUILTIN_COMMANDS_PT}


def builtin_commands(language_code):
    """Help rows (phrase, meaning) for LANGUAGE_CODE (English by default)."""
    return _BUILTIN_BY_LANGUAGE.get(language_code, BUILTIN_COMMANDS)


_BUILTIN_NOTES = {
    "pt-PT": ('In "ir para o diapositivo <number>" say any slide number, for '
              'example "ir para o diapositivo doze" or "slide 21". "Slide" '
              'works wherever "diapositivo" is shown.'),
}
_BUILTIN_NOTE = ('In "go to slide <number>" say any slide number, for '
                 'example "go to slide twelve" or "slide 21". "Go back" '
                 "returns to the slide you jumped from.")


def builtin_note(language_code):
    """Hint under the built-in commands for LANGUAGE_CODE."""
    return _BUILTIN_NOTES.get(language_code, _BUILTIN_NOTE)


# ------------------------------------------------------------
# Recognised text ("... (early)" marks a command fired on a partial result)
# ------------------------------------------------------------

EARLY_SUFFIX = " (early)"


def split_early(text):
    """Return (text_without_suffix, was_early) for a recognised line."""
    text = str(text or "").strip()
    if text.endswith(EARLY_SUFFIX):
        return text[:-len(EARLY_SUFFIX)].rstrip(), True
    return text, False


# ------------------------------------------------------------
# Activity feed: one record per utterance, built from the engine's log
# lines ([RECOGNIZED] / [CONTROL] / [COMMAND]) and its on_unmatched hook.
# ------------------------------------------------------------

LOG_RECOGNIZED = "[RECOGNIZED]"
LOG_COMMAND = "[COMMAND]"
LOG_CONTROL = "[CONTROL]"

# [COMMAND] lines that report a failed step rather than a matched command.
_COMMAND_NOISE = ("Ignoring invalid step", "Step ")

ACTIVITY_PENDING = "pending"            # heard, outcome not known yet
ACTIVITY_MATCHED = "matched"            # a command ran
ACTIVITY_UNRECOGNISED = "unrecognised"  # no command matches the phrase
ACTIVITY_IGNORED = "ignored"            # matched nothing that ran (paused,
                                        # cooldown, PowerPoint not in front)


def log_tag(line):
    """Colour tag of a log line: recognized(_early) | command | error | info."""
    if line.startswith(LOG_RECOGNIZED):
        _text, early = split_early(line[len(LOG_RECOGNIZED):])
        return "recognized_early" if early else "recognized"
    if line.startswith(LOG_COMMAND):
        return "command"
    if "ERROR" in line:
        return "error"
    return "info"


def _same_phrase(a, b):
    return " ".join(str(a or "").lower().split()) == \
        " ".join(str(b or "").lower().split())


@dataclass
class ActivityRecord:
    id: int
    time: float                 # time.time() when it was heard
    heard: str                  # recognised text (without "(early)")
    early: bool = False         # fired on a partial result
    command: str = None         # matched command name, None if none ran
    status: str = ACTIVITY_PENDING
    routes: list = field(default_factory=list)   # "[CONTROL]" details
    note: str = ""              # why it was ignored, e.g. "Voice paused"
    paused: bool = False        # voice was paused (F8) when it was heard

    @property
    def stamp(self):
        return datetime.datetime.fromtimestamp(self.time).strftime("%H:%M:%S")

    @property
    def understood(self):
        return self.status == ACTIVITY_MATCHED

    def result_text(self):
        """Short outcome for a feed row."""
        if self.status == ACTIVITY_MATCHED:
            return self.command or "Command"
        if self.status == ACTIVITY_UNRECOGNISED:
            return "Not understood"
        if self.status == ACTIVITY_IGNORED:
            return self.note or "No action"
        return "..."


class ActivityLog:
    """Utterance records, oldest first (used on the Tk thread only)."""

    PENDING_TIMEOUT = 3.0
    MAX_RECORDS = 500

    def __init__(self, clock=None, max_records=MAX_RECORDS):
        self.clock = clock or time.time
        self.max_records = max_records
        self._records = []
        self._next_id = 1
        self.unread_unrecognised = 0

    # -------- queries --------

    def records(self):
        return list(self._records)

    def __len__(self):
        return len(self._records)

    def get(self, record_id):
        for record in self._records:
            if record.id == record_id:
                return record
        return None

    def unrecognised(self):
        return [r for r in self._records if r.status == ACTIVITY_UNRECOGNISED]

    # -------- building --------

    def _new(self, heard, early=False, paused=False):
        record = ActivityRecord(self._next_id, self.clock(), heard, early,
                                paused=paused)
        self._next_id += 1
        self._records.append(record)
        if len(self._records) > self.max_records:
            del self._records[:len(self._records) - self.max_records]
        return record

    def _latest_pending(self):
        for record in reversed(self._records):
            if record.status == ACTIVITY_PENDING:
                return record
        return None

    def _close(self, record):
        record.status = ACTIVITY_IGNORED
        record.note = "Voice paused" if record.paused else "No action"

    def feed_line(self, line, voice_enabled=True):
        """Process one engine log line. Returns the records that were
        created or changed (possibly empty)."""
        line = str(line or "")
        changed = []

        if line.startswith(LOG_RECOGNIZED):
            heard, early = split_early(line[len(LOG_RECOGNIZED):])
            if not heard:
                return changed
            previous = self._latest_pending()
            if previous is not None:
                self._close(previous)
                changed.append(previous)
            changed.append(self._new(heard, early, paused=not voice_enabled))
            return changed

        if line.startswith(LOG_CONTROL):
            record = self._latest_pending()
            if record is not None:
                record.routes.append(line[len(LOG_CONTROL):].strip())
                changed.append(record)
            return changed

        if line.startswith(LOG_COMMAND):
            name = line[len(LOG_COMMAND):].strip()
            if not name or name.startswith(_COMMAND_NOISE):
                return changed
            record = self._latest_pending() or self._new("")
            record.command = name
            record.status = ACTIVITY_MATCHED
            changed.append(record)
        return changed

    def mark_unmatched(self, text):
        """The engine found no command for TEXT. Returns the record."""
        # The hook arrives through another queue than the log line, so the
        # record may already have been closed by the next utterance.
        record = None
        for candidate in reversed(self._records):
            if (candidate.status in (ACTIVITY_PENDING, ACTIVITY_IGNORED)
                    and _same_phrase(candidate.heard, text)):
                record = candidate
                break
        if record is None:
            record = self._new(str(text or "").strip())
        record.status = ACTIVITY_UNRECOGNISED
        self.unread_unrecognised += 1
        return record

    def expire(self, now=None):
        """Close pending records older than PENDING_TIMEOUT ("No action").
        Returns the closed records."""
        now = self.clock() if now is None else now
        closed = []
        for record in self._records:
            if (record.status == ACTIVITY_PENDING
                    and now - record.time >= self.PENDING_TIMEOUT):
                self._close(record)
                closed.append(record)
        return closed

    def mark_seen(self):
        self.unread_unrecognised = 0

    def remove(self, record_id):
        before = len(self._records)
        self._records = [r for r in self._records if r.id != record_id]
        return len(self._records) != before

    def clear(self):
        self._records.clear()
        self.unread_unrecognised = 0


# ------------------------------------------------------------
# Slideshow state (from powerpoint.state())
# ------------------------------------------------------------

DOT = "·"


def normalize_slide_state(state):
    """Return a cleaned copy of a powerpoint.state() dict, or None.

    None means "no slideshow running" (also for anything malformed).
    """
    if not isinstance(state, dict):
        return None
    try:
        slide = int(state.get("slide"))
        total = int(state.get("total"))
    except (TypeError, ValueError):
        return None
    if total < 1 or slide < 0:
        return None
    return {
        "slide": slide,
        "total": total,
        "title": str(state.get("title") or "").strip(),
        "next_title": str(state.get("next_title") or "").strip(),
        "notes": str(state.get("notes") or "").strip(),
        "black": bool(state.get("black")),
        "white": bool(state.get("white")),
    }


def slide_position(state):
    """"8/24" for a running slideshow, "" otherwise."""
    state = normalize_slide_state(state)
    if state is None or not 1 <= state["slide"] <= state["total"]:
        return ""
    return f"{state['slide']}/{state['total']}"


def slide_readout(state):
    """One-line readout, e.g. "Slide 7/24 · next: Pricing"."""
    state = normalize_slide_state(state)
    position = slide_position(state)
    if not position:
        return "No slideshow running"

    parts = [f"Slide {position}"]
    if state["slide"] >= state["total"]:
        parts.append("last slide")
    elif state["next_title"]:
        parts.append(f"next: {state['next_title']}")
    else:
        parts.append(f"next: slide {state['slide'] + 1}")
    if state["black"]:
        parts.append("black screen")
    elif state["white"]:
        parts.append("white screen")
    return f" {DOT} ".join(parts)


def slide_title_text(state):
    """Title line under the readout ("" when unknown)."""
    state = normalize_slide_state(state)
    if state is None or not state["title"]:
        return ""
    return f"Current: {state['title']}"


def notes_text(state):
    """Text for the speaker notes panel."""
    state = normalize_slide_state(state)
    if state is None:
        return "Speaker notes appear here while a slideshow is running."
    if not state["notes"]:
        return "(This slide has no speaker notes.)"
    # PowerPoint separates paragraphs with a carriage return.
    return state["notes"].replace("\r\n", "\n").replace("\r", "\n")


def flash_text(command_name, state):
    """On-screen flash after a command, e.g. "Next slide · 8/24"."""
    name = str(command_name or "").strip()
    position = slide_position(state)
    if not position:
        return name
    return f"{name} {DOT} {position}" if name else position


# ------------------------------------------------------------
# Speech model download
# ------------------------------------------------------------

MEGABYTE = 1_000_000


def format_megabytes(size):
    try:
        size = max(0, int(size))
    except (TypeError, ValueError):
        size = 0
    return f"{size / MEGABYTE:.1f} MB"


def download_fraction(done, total):
    """Progress 0..1 (0 when the total is unknown)."""
    try:
        done, total = float(done), float(total)
    except (TypeError, ValueError):
        return 0.0
    if total <= 0:
        return 0.0
    return max(0.0, min(1.0, done / total))


def download_progress_text(done, total):
    """E.g. "12.3 MB of 41.0 MB (30 %)"."""
    try:
        total_ok = float(total) > 0
    except (TypeError, ValueError):
        total_ok = False
    if not total_ok:
        return f"{format_megabytes(done)} downloaded"
    percent = int(download_fraction(done, total) * 100)
    return (f"{format_megabytes(done)} of {format_megabytes(total)} "
            f"({percent} %)")


def approx_megabytes(size):
    """Rounded size for prose, e.g. 41_000_000 -> 40."""
    try:
        mb = int(size) / MEGABYTE
    except (TypeError, ValueError):
        return 0
    return int(round(mb / 10.0) * 10) if mb >= 10 else int(round(mb))


def model_intro_text(model_name, size, host="alphacephei.com",
                     language="English"):
    return (
        "Voice commands are recognised offline, on this computer. For that "
        f"the app needs the {language} speech model ({model_name}, about "
        f"{approx_megabytes(size)} MB). It is downloaded once from {host} "
        "and checked with a SHA-256 checksum before it is installed. After "
        "that the app works without an internet connection."
    )


def manual_install_text(url):
    return (
        f"To install it manually, download {url}, extract it and make sure "
        f"this folder contains am\\final.mdl and conf\\model.conf:"
    )


class ProgressThrottle:
    """Limits how often download progress is posted to the Tk thread."""

    def __init__(self, interval=0.1, clock=None):
        import time as _time

        self.interval = interval
        self.clock = clock or _time.monotonic
        self._last = None

    def ready(self, done, total):
        now = self.clock()
        try:
            finished = total and done >= total
        except TypeError:
            finished = False
        if self._last is None or finished or now - self._last >= self.interval:
            self._last = now
            return True
        return False


# ------------------------------------------------------------
# Profiles
# ------------------------------------------------------------

def default_profile_filename(extension):
    return f"voice-controller-profile{extension}"


def ensure_profile_extension(path, extension):
    """Append the profile extension (".ppvc.json") when it is missing."""
    path = str(path or "")
    if not path:
        return path
    lower, ext = path.lower(), extension.lower()
    if lower.endswith(ext):
        return path
    # "name.json" / "name.ppvc" are completed rather than doubled.
    for partial in (".json", ".ppvc"):
        if partial in ext and lower.endswith(partial):
            return path[:-len(partial)] + extension
    return path + extension


def profile_preview_text(profile, file_name):
    """Describe what a profile (dict from profile_io.read_profile) holds."""
    aliases = len(profile.get("aliases") or {})
    commands = len(profile.get("commands") or [])
    settings = len(profile.get("settings") or {})
    version = profile.get("app_version") or "unknown"
    return (
        f"{file_name} (from app version {version}) contains "
        f"{aliases} alias{'' if aliases == 1 else 'es'}, "
        f"{commands} custom command{'' if commands == 1 else 's'} and "
        f"{settings} setting{'' if settings == 1 else 's'}.\n\n"
        "Merge: add the profile's entries and keep your other aliases and "
        "commands.\nReplace: also remove aliases and commands that are not "
        "in the profile."
    )


def profile_has_device(profile, device_fields=("last_device_name",)):
    settings = profile.get("settings") or {}
    return any(str(settings.get(name) or "").strip() for name in device_fields)
