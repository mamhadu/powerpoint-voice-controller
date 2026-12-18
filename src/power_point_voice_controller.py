
import contextlib
import functools
import json
import queue
import sys
import threading
import time
from array import array
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

import pyautogui
import sounddevice as sd
from pynput import keyboard
from vosk import KaldiRecognizer, Model

import actions
import app_log
import engine_events as events
import languages
import model_manager
import powerpoint
import user_aliases

log = app_log.get(__name__)

# ============================================================
# CONFIGURATION
# ============================================================

APP_NAME = "PowerPoint Voice Controller"
MODEL_NAME = model_manager.MODEL_NAME

PREFERRED_SAMPLE_RATE = 16000
# Audio arrives in blocks of this length. Short blocks let a command fire
# soon after it is spoken (each partial result needs a new block).
AUDIO_BLOCK_SECONDS = 0.1
DEVICE_CHECK_INTERVAL = 2.0
RECONNECT_DELAY = 2.0
# An open stream that delivers no audio for this long is treated as lost
# (e.g. a Bluetooth headset switched off while listening).
STREAM_STALL_SECONDS = 3.0
# PortAudio reads the device list once; rescan_devices() re-reads it at
# most this often.
RESCAN_MIN_INTERVAL = 1.0
COMMAND_COOLDOWN = 1.0
AUDIO_QUEUE_MAX_SIZE = 50

# WDM-KS caused device connection errors on the previous setup.
EXCLUDED_HOST_APIS = ("WDM-KS",)

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys._MEIPASS)
else:
    # Running from source: this file lives in <repo>/src/
    APP_DIR = Path(__file__).resolve().parent.parent

# The speech model is not bundled in the exe: model_manager looks for it in
# the bundle (older builds), the repository's models folder (from source) and
# %APPDATA%\PowerPointVoiceController\models (downloaded on first run).

audio_queue = queue.Queue(maxsize=AUDIO_QUEUE_MAX_SIZE)

recognition_enabled = threading.Event()
recognition_enabled.set()

device_selection_requested = threading.Event()
stop_event = threading.Event()

last_command_time = 0.0

# Recording device state, shown by the GUI indicator:
#   none      - no device available
#   not_ready - device found but its stream is not open yet
#   ready     - stream open and listening
AUDIO_NONE = "none"
AUDIO_NOT_READY = "not_ready"
AUDIO_READY = "ready"

audio_state = AUDIO_NONE


def set_audio_state(state):
    global audio_state
    audio_state = state
    if state != AUDIO_READY:
        reset_audio_level()


# ============================================================
# VOSK MODEL
# ============================================================

def load_model():
    """Load the Vosk model.

    Raises model_manager.ModelMissingError when no model is installed, so the
    GUI can offer to download it.
    """
    print(f"Application directory: {APP_DIR}")

    model_path = model_manager.require_model()

    print(f"Model directory: {model_path}")
    print("Loading Vosk model...")

    model = Model(str(model_path))

    print("Vosk model loaded successfully.")
    return model


# ============================================================
# DEVICE CLASSIFICATION
# ============================================================

def is_bluetooth_device(name):
    name = name.lower()

    markers = (
        "hands-free",
        "handsfree",
        "bthhfenum",
        "bluetooth",
        "ag audio",
    )

    return any(marker in name for marker in markers)


# ============================================================
# PORTAUDIO DEVICE LIST
# ============================================================

# PortAudio builds its device list when it is initialised and never updates
# it, so a microphone connected later is invisible until it is
# re-initialised. That is only allowed while no stream is open, and no other
# PortAudio call may run meanwhile: every device query and stream opening
# takes this lock.
_portaudio_lock = threading.RLock()
_open_streams = 0
_last_rescan = 0.0


def _with_portaudio_lock(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        with _portaudio_lock:
            return func(*args, **kwargs)
    return wrapper


def rescan_devices(force=False):
    """Make PortAudio re-read the recording devices (connected or removed
    since it started). Does nothing while a stream is open, or when the last
    rescan was less than RESCAN_MIN_INTERVAL ago (unless FORCE). Returns
    True when the list was re-read. About 80 ms: call it off the Tk thread
    when it repeats."""
    global _last_rescan
    with _portaudio_lock:
        if _open_streams:
            return False
        now = time.monotonic()
        if not force and now - _last_rescan < RESCAN_MIN_INTERVAL:
            return False
        _last_rescan = now
        try:
            sd._terminate()
            sd._initialize()
        except Exception as exc:
            log.warning("rescan_devices failed", exc_info=True)
            print(f"[AUDIO WARNING] Could not rescan the devices: {exc}")
            try:
                sd._initialize()
            except Exception:
                log.debug("rescan_devices failed", exc_info=True)
                pass
            return False
    return True


@contextlib.contextmanager
def open_audio_stream(device, sample_rate):
    """Open and start the input stream; rescans wait until it is closed."""
    global _open_streams
    with _portaudio_lock:
        stream = create_audio_stream(device, sample_rate)
        _open_streams += 1
    try:
        with stream:
            yield stream
    finally:
        with _portaudio_lock:
            _open_streams -= 1


@_with_portaudio_lock
def get_hostapis():
    return sd.query_hostapis()


@_with_portaudio_lock
def get_all_input_devices():
    """
    Enumerate recording devices.

    WDM-KS is excluded because it previously returned
    device-not-connected errors. WASAPI is preferred.
    """

    devices = sd.query_devices()
    hostapis = get_hostapis()

    result = []

    for index, device in enumerate(devices):
        if device["max_input_channels"] < 1:
            continue

        hostapi_name = hostapis[device["hostapi"]]["name"]

        if any(
            excluded in hostapi_name.upper()
            for excluded in EXCLUDED_HOST_APIS
        ):
            continue

        result.append({
            "index": index,
            "name": device["name"],
            "hostapi": hostapi_name,
            "samplerate": float(device["default_samplerate"]),
            "channels": int(device["max_input_channels"]),
        })

    # If all available endpoints were WDM-KS, allow them as a
    # last resort rather than reporting no devices.
    if not result:
        for index, device in enumerate(devices):
            if device["max_input_channels"] < 1:
                continue

            hostapi_name = hostapis[device["hostapi"]]["name"]

            result.append({
                "index": index,
                "name": device["name"],
                "hostapi": hostapi_name,
                "samplerate": float(device["default_samplerate"]),
                "channels": int(device["max_input_channels"]),
            })

    return result


# ============================================================
# WINDOWS DEFAULT INPUT
# ============================================================

@_with_portaudio_lock
def get_default_input_device():
    """
    Get the Windows WASAPI default recording device.

    If WASAPI is unavailable, use PortAudio's default input.
    """

    devices = sd.query_devices()
    hostapis = get_hostapis()

    for hostapi in hostapis:
        if "WASAPI" not in hostapi["name"].upper():
            continue

        index = hostapi["default_input_device"]

        if index is None or index < 0 or index >= len(devices):
            break

        device = devices[index]

        if device["max_input_channels"] < 1:
            break

        return {
            "index": index,
            "name": device["name"],
            "hostapi": hostapi["name"],
            "samplerate": float(device["default_samplerate"]),
            "channels": int(device["max_input_channels"]),
        }

    # Fallback if no WASAPI default endpoint is available.
    default_index = sd.default.device[0]

    if default_index is not None and default_index >= 0:
        index = int(default_index)

        if index < len(devices):
            device = devices[index]
            hostapi_name = hostapis[device["hostapi"]]["name"]

            if device["max_input_channels"] > 0:
                return {
                    "index": index,
                    "name": device["name"],
                    "hostapi": hostapi_name,
                    "samplerate": float(device["default_samplerate"]),
                    "channels": int(device["max_input_channels"]),
                }

    return None


def same_device(first, second):
    """
    Compare physical endpoint identity, not its temporary index.
    """

    if first is None or second is None:
        return False

    return (
        first["name"].strip().lower()
        == second["name"].strip().lower()
        and first["hostapi"].strip().lower()
        == second["hostapi"].strip().lower()
    )


def refresh_device(selected):
    """
    Resolve a selected endpoint again because PortAudio device
    indexes can change after Bluetooth connections/disconnections.
    """

    for device in get_all_input_devices():
        if same_device(selected, device):
            return device

    return None


# ============================================================
# DEVICE SELECTION HOOK
# ============================================================

# The GUI sets this to a callable returning a device dict (or None
# when stopped). It is called whenever a device is needed.
device_chooser = None


def select_input_device():
    if device_chooser is None:
        return None

    return device_chooser()


# ============================================================
# AUDIO LEVEL
# ============================================================

LEVEL_ATTACK = 0.6   # smoothing weight when the level rises (fast)
LEVEL_DECAY = 0.15   # smoothing weight when the level falls (slow)

_audio_level = 0.0


def compute_level(data):
    """Peak level of little-endian int16 mono PCM, normalised to 0.0..1.0.

    A trailing odd byte is ignored. Cheap enough for the PortAudio callback.
    """
    n = len(data) - (len(data) % 2)
    if n <= 0:
        return 0.0

    samples = array("h")
    samples.frombytes(bytes(data[:n]))
    if sys.byteorder == "big":
        samples.byteswap()

    peak = max(max(samples), -min(samples))
    return min(peak / 32768.0, 1.0)


def update_audio_level(data):
    global _audio_level
    try:
        target = compute_level(data)
    except Exception:
        log.debug("update_audio_level failed", exc_info=True)
        return
    weight = LEVEL_ATTACK if target > _audio_level else LEVEL_DECAY
    _audio_level += (target - _audio_level) * weight


def reset_audio_level():
    global _audio_level
    _audio_level = 0.0


def get_audio_level():
    """Smoothed microphone level, 0.0..1.0 (0.0 when no stream is running)."""
    return _audio_level


# ============================================================
# AUDIO STREAM
# ============================================================

def clear_audio_queue():
    while True:
        try:
            audio_queue.get_nowait()
        except queue.Empty:
            break


_last_audio_time = 0.0   # time.monotonic() of the last audio block


def audio_callback(indata, frames, callback_time, status):
    global _last_audio_time
    _last_audio_time = time.monotonic()

    if status:
        print(f"[AUDIO WARNING] {status}")

    update_audio_level(indata)

    try:
        audio_queue.put_nowait(bytes(indata))
    except queue.Full:
        try:
            audio_queue.get_nowait()
        except queue.Empty:
            pass

        try:
            audio_queue.put_nowait(bytes(indata))
        except queue.Full:
            pass


@_with_portaudio_lock
def get_supported_sample_rate(device):
    rates = [
        PREFERRED_SAMPLE_RATE,
        int(device["samplerate"]),
    ]

    checked = set()

    for rate in rates:
        if rate in checked:
            continue

        checked.add(rate)

        extra_settings = None

        if "WASAPI" in device["hostapi"].upper():
            extra_settings = sd.WasapiSettings(exclusive=False)

        try:
            sd.check_input_settings(
                device=device["index"],
                channels=1,
                dtype="int16",
                samplerate=rate,
                extra_settings=extra_settings,
            )

            return rate

        except (sd.PortAudioError, ValueError) as exc:
            # Expected: e.g. 16 kHz is not offered, the next rate is tried.
            log.debug("%s Hz not supported by %s: %s", rate, device["name"], exc)
            continue

    raise RuntimeError(
        f"No supported mono sample rate for {device['name']}"
    )


def create_audio_stream(device, sample_rate):
    extra_settings = None

    if "WASAPI" in device["hostapi"].upper():
        extra_settings = sd.WasapiSettings(exclusive=False)

    return sd.RawInputStream(
        device=device["index"],
        samplerate=sample_rate,
        blocksize=max(160, int(sample_rate * AUDIO_BLOCK_SECONDS)),
        dtype="int16",
        channels=1,
        callback=audio_callback,
        extra_settings=extra_settings,
    )


# ============================================================
# POWERPOINT COMMAND HANDLING
# ============================================================

def is_powerpoint_foreground():
    """True when the foreground window belongs to POWERPNT.EXE."""
    return powerpoint.is_powerpoint_foreground()


# ============================================================
# TOLERANT COMMAND MATCHING
# ============================================================

# A command produces a tuple of steps in the format of actions.py.
def _act(name, arg=None):
    return (actions.action(name, arg),)


# Matching tables of the active speech language (languages.py). They are
# replaced as ONE object by set_language(), so a match running on the
# recognition thread never mixes two languages: each match reads _tables
# once and uses that snapshot throughout.
@dataclass(frozen=True)
class _Tables:
    language: languages.Language
    # (phrase, command name, steps). Phrases are matched after filler words
    # are removed, so "go to the beginning" == "go to beginning". The first
    # phrase listed for a command is its canonical phrase.
    commands: tuple
    fillers: frozenset           # politeness / articles, ignored
    word_aliases: dict           # known Vosk mis-recognitions per word
    goto_prefixes: tuple         # "go to" ...
    slide_words: frozenset       # "slide" ...


def _make_tables(language):
    return _Tables(
        language=language,
        commands=tuple((phrase, name, _act(action))
                       for phrase, name, action in language.commands),
        fillers=language.fillers,
        word_aliases=language.word_aliases,
        goto_prefixes=language.goto_prefixes,
        slide_words=language.slide_words,
    )


_tables = _make_tables(languages.current())

# Fuzzy (similarity) matching is only allowed for longer words;
# short words must match exactly or via an alias.
FUZZY_MIN_LENGTH = 6
FUZZY_MIN_RATIO = 0.80

# Extra words (beyond the command itself) tolerated in one utterance,
# so ordinary sentences that merely contain a command are ignored.
MAX_EXTRA_WORDS = 1

MAX_SLIDE_NUMBER = languages.MAX_SLIDE_NUMBER


def current_language():
    """The Language the matching tables belong to."""
    return _tables.language


def builtin_commands():
    """(phrase, command name, steps) of the active language."""
    return _tables.commands


def set_language(code):
    """Switch the spoken language (commands, grammar and model) to CODE.

    Returns the Language now active. The recogniser picks up the new grammar
    between utterances; a different model needs the capture restarted (the
    GUI does that) because the loaded Vosk model belongs to one language.
    """
    global _tables
    language = languages.set_current(code)
    _tables = _make_tables(language)          # one assignment: atomic
    try:
        import vocabulary
        vocabulary.changed()
    except Exception:
        log.debug("set_language failed", exc_info=True)
        pass
    return language


# Extra matchers (e.g. the custom command map): fn(text) -> (name, steps)
# or None. Consulted after user aliases, before the built-in commands.
_extra_matchers = []
_matchers_lock = threading.Lock()


def register_matcher(matcher):
    """Add an extra matcher fn(text) -> (name, steps) | None."""
    with _matchers_lock:
        if matcher not in _extra_matchers:
            _extra_matchers.append(matcher)


def unregister_matcher(matcher):
    with _matchers_lock:
        if matcher in _extra_matchers:
            _extra_matchers.remove(matcher)


def _valid_match(result):
    """Return (name, steps-tuple) if RESULT is a well-formed match, else None."""
    try:
        name, steps = result
    except (TypeError, ValueError):
        return None

    if not isinstance(name, str) or not name.strip():
        return None

    if not isinstance(steps, (tuple, list)) or not steps:
        return None

    if not all(actions.is_valid_step(step) for step in steps):
        return None

    return name, tuple(_freeze_step(step) for step in steps)


def _freeze_step(step):
    """Turn a (possibly list based) step into nested tuples."""
    return tuple(
        tuple(part) if isinstance(part, list) else part for part in step
    )


def _match_extra(text):
    with _matchers_lock:
        matchers = list(_extra_matchers)

    for matcher in matchers:
        try:
            result = matcher(text)
        except Exception as error:
            log.warning("_match_extra failed", exc_info=True)
            print(f"[MATCHER] {error}")
            continue

        if result is None:
            continue

        valid = _valid_match(result)

        if valid is not None:
            return valid

        print(f"[MATCHER] Ignoring invalid result: {result!r}")

    return None


def command_choices(t=None):
    """Canonical, human-readable command phrases (e.g. for a dropdown)."""
    t = t or _tables
    choices = []
    seen = set()

    for phrase, name, _steps in t.commands:
        if name not in seen:
            seen.add(name)
            choices.append(phrase)

    return choices


user_aliases.set_target_validator(
    lambda phrase: phrase in command_choices()
)


def tokenize(text, t=None):
    fillers = (t or _tables).fillers
    return [word for word in languages.words(text) if word not in fillers]


def word_matches(heard, expected, t=None):
    if heard == expected:
        return True

    if heard in (t or _tables).word_aliases.get(expected, ()):
        return True

    # Accents are optional (typed phrases, or a model spelling without them).
    if languages.fold(heard) == languages.fold(expected):
        return True

    if len(expected) >= FUZZY_MIN_LENGTH:
        ratio = SequenceMatcher(None, heard, expected).ratio()
        return ratio >= FUZZY_MIN_RATIO

    return False


def parse_number(words, t=None):
    """Parse spoken digits/words (1..999) in the active language, or None."""
    return (t or _tables).language.parse_number(list(words))


def _goto_rest(heard, t):
    """Words after a "go to" prefix of the active language, or None."""
    for prefix in t.goto_prefixes:
        size = len(prefix)
        if len(heard) > size and tuple(heard[:size]) == prefix:
            return list(heard[size:])
    return None


def _is_slide_word(word, t, fuzzy=False):
    if word in t.slide_words:
        return True
    return fuzzy and any(word_matches(word, target, t)
                         for target in t.language.slide_targets)


def match_slide_number(heard, t=None):
    """Match "go to slide N" / "slide N" -> (name, steps) or None."""
    t = t or _tables
    words = list(heard)
    rest = _goto_rest(words, t)

    if rest is not None and len(rest) >= 1:
        words = rest
        fuzzy = True
    else:
        fuzzy = False

    if len(words) < 2 or not _is_slide_word(words[0], t, fuzzy):
        return None

    number = parse_number(words[1:], t)

    if number is None:
        return None

    return f"Go to slide {number}", _act(actions.GOTO, number)


def _match_goto_builtin(heard, t):
    """"go to the last slide" -> the built-in "last slide" command.

    Only phrases of built-in commands ending in a slide word are accepted
    after "go to", and they must match exactly (no extra words).
    """
    rest = _goto_rest(heard, t)
    if rest is None or not rest:
        return None

    for phrase, _name, _steps in t.commands:
        tokens = tokenize(phrase, t)
        if len(tokens) > 1 and tokens[-1] in t.slide_words:
            builtin = _match_phrase(rest, phrase, t)

            if builtin is not None:
                return builtin

    return None


def _match_phrase(heard, wanted, t):
    """Match one canonical phrase (by its tokens) against heard tokens."""
    for phrase, command, steps in t.commands:
        if wanted is not None and phrase != wanted:
            continue

        expected = tokenize(phrase, t)
        size = len(expected)
        extra = 0 if wanted is not None else MAX_EXTRA_WORDS

        if not size <= len(heard) <= size + extra:
            continue

        for start in range(len(heard) - size + 1):
            window = heard[start:start + size]

            if all(
                word_matches(h, e, t)
                for h, e in zip(window, expected, strict=True)
            ):
                return command, steps

    return None


def _command_name_in_any_language(phrase):
    """Command name of a built-in PHRASE of any speech language, or None."""
    for language in languages.LANGUAGES:
        for candidate, name, _action in language.commands:
            if candidate == phrase:
                return name
    return None


def _command_by_name(name, t):
    """(command, steps) of the active language's built-in NAME, or None."""
    if name is None:
        return None
    for _phrase, command, steps in t.commands:
        if command == name:
            return command, steps
    return None


def match_command(text):
    """
    Return (command_name, steps) for the utterance, or None.

    steps is a tuple of steps in the actions.py format. Order:
    user aliases (exact match on the filler-stripped words), extra
    matchers (register_matcher), slide numbers, then built-in commands.
    For built-in commands every word of a phrase
    must be matched in order and contiguously, allowing known recognition
    variants, and the utterance may contain at most MAX_EXTRA_WORDS other
    words.
    """

    t = _tables      # one snapshot for the whole match (see _Tables)
    heard = tokenize(text, t)

    if not heard:
        return None

    target = user_aliases.lookup(" ".join(heard))

    if target is not None:
        aliased = _match_phrase(tokenize(target, t), target, t)

        if aliased is None:
            # The alias was made in another speech language ("next slide"
            # while Portuguese is active): run the same command.
            aliased = _command_by_name(_command_name_in_any_language(target), t)

        if aliased is not None:
            return aliased

    extra = _match_extra(text)

    if extra is not None:
        return extra

    numbered = match_slide_number(heard, t)

    if numbered is not None:
        return numbered

    goto_builtin = _match_goto_builtin(heard, t)

    if goto_builtin is not None:
        return goto_builtin

    return _match_phrase(heard, None, t)


# ============================================================
# EVENT HOOKS AND COMMAND EXECUTION
# ============================================================

# Optional listener (set by the GUI): called with each engine_events event,
# in order, on the engine's thread. It must return quickly (the GUI only
# queues the event); an exception in it is logged and ignored.
on_event = None      # callable(event: engine_events.EngineEvent)

# Screen state set by this app (used by the key fallback, where "b" and
# "w" toggle, and by "resume").
black_screen_active = False
white_screen_active = False

# Key fallback slide tracking: the slide we believe is showing (None when
# unknown) and the slides we jumped from, for "go back".
_key_position = None
_key_history = []

# Action name -> powerpoint.py function name.
_COM_FUNCTIONS = {
    actions.NEXT: "next_slide",
    actions.PREVIOUS: "previous_slide",
    actions.FIRST: "first_slide",
    actions.LAST: "last_slide",
    actions.GOTO: "goto_slide",
    actions.BLACK: "black",
    actions.WHITE: "white",
    actions.RESUME: "resume",
    actions.BACK: "back",
    actions.START: "start",
    actions.END: "end",
}

_SIMPLE_KEYS = {
    actions.NEXT: "right",
    actions.PREVIOUS: "left",
    actions.FIRST: "home",
    actions.LAST: "end",
    actions.START: "f5",
    actions.END: "esc",
}


def _emit(event):
    """Give EVENT to the on_event listener, if any."""
    listener = on_event
    if listener is None:
        return
    try:
        listener(event)
    except Exception as error:
        log.warning("on_event listener failed for %r", event, exc_info=True)
        print(f"[HOOK] Listener failed: {error}")


def _set_screen(black=False, white=False):
    global black_screen_active, white_screen_active
    black_screen_active = black
    white_screen_active = white


def _type_slide_number(number):
    pyautogui.typewrite(str(number), interval=0.05)
    pyautogui.press("enter")


def _key_jump(target):
    """Record a key-fallback jump from the current slide to TARGET."""
    global _key_position

    if _key_position is not None and _key_position != target:
        _key_history.append(_key_position)
        del _key_history[:-50]

    _key_position = target


def _run_key_action(name, arg):
    """Key-press fallback for an action. Returns True if keys were sent."""
    global _key_position

    if name == actions.BLACK:
        if black_screen_active:
            return False
        if white_screen_active:
            pyautogui.press("w")
        pyautogui.press("b")
        _set_screen(black=True)
        return True

    if name == actions.WHITE:
        if white_screen_active:
            return False
        if black_screen_active:
            pyautogui.press("b")
        pyautogui.press("w")
        _set_screen(white=True)
        return True

    if name == actions.RESUME:
        if black_screen_active:
            pyautogui.press("b")
        elif white_screen_active:
            pyautogui.press("w")
        else:
            return False
        _set_screen()
        return True

    if name == actions.BACK:
        if not _key_history:
            return False
        target = _key_history.pop()
        _type_slide_number(target)
        _key_position = target
        _set_screen()
        return True

    if name == actions.GOTO:
        try:
            number = int(arg)
        except (TypeError, ValueError):
            return False
        _type_slide_number(number)
        _key_jump(number)
        _set_screen()
        return True

    key = _SIMPLE_KEYS.get(name)

    if key is None:
        return False

    pyautogui.press(key)
    _set_screen()

    if name == actions.NEXT and _key_position is not None:
        _key_position += 1
    elif name == actions.PREVIOUS and _key_position is not None:
        _key_position = max(1, _key_position - 1)
    elif name == actions.FIRST:
        _key_jump(1)
    elif name == actions.LAST:
        _key_jump(None)
    elif name in (actions.START, actions.END):
        _key_history.clear()
        _key_position = 1 if name == actions.START else None

    return True


def _run_com_action(name, arg):
    """Run an action through PowerPoint COM. Returns True on success."""
    function = getattr(powerpoint, _COM_FUNCTIONS[name])

    done = bool(function(arg) if name in actions.ACTIONS_WITH_ARG else function())

    if done:
        if name == actions.BLACK:
            _set_screen(black=True)
        elif name == actions.WHITE:
            _set_screen(white=True)
        else:
            _set_screen()

    return done


def run_action(name, arg=None):
    """
    Execute one semantic action. Returns True if something was done.

    Uses PowerPoint COM when a slideshow is running (START: when no show
    runs and PowerPoint has a presentation open). Otherwise falls back to
    key presses, but only when PowerPoint is the foreground process.
    """
    if name not in _COM_FUNCTIONS:
        return False

    if name == actions.START:
        use_com = (
            not powerpoint.slideshow_running()
            and powerpoint.has_presentation()
        )
    else:
        use_com = powerpoint.slideshow_running()

    if use_com:
        done = _run_com_action(name, arg)
        _log_route(name, arg, "slideshow (COM)", done)
        return done

    if powerpoint.has_presentation():
        # PowerPoint is reachable but no slideshow runs: the presentation
        # is in the editing window, where slideshow keys ("3" + Enter,
        # "b", ...) do nothing useful or even edit the deck. Navigate the
        # editing window through COM instead; other actions do nothing.
        if name in _EDIT_VIEW_ACTIONS:
            done = bool(powerpoint.edit_navigate(_EDIT_VIEW_ACTIONS[name], arg))
        else:
            done = False
        _log_route(name, arg, "editing view (COM)", done)
        return done

    # COM cannot reach PowerPoint (for example a file opened in Protected
    # View): fall back to key presses, only when PowerPoint is in front.
    if not is_powerpoint_foreground():
        _log_route(name, arg, "keys", False, "PowerPoint is not in front")
        return False

    done = _run_key_action(name, arg)
    _log_route(name, arg, "keys", done)
    return done


# Actions that also work in PowerPoint's editing window (no slideshow).
_EDIT_VIEW_ACTIONS = {
    actions.NEXT: "next",
    actions.PREVIOUS: "previous",
    actions.FIRST: "first",
    actions.LAST: "last",
    actions.GOTO: "goto",
}


def _log_route(name, arg, route, done, reason=""):
    """Report how an action was sent and whether it worked."""
    what = name if arg is None else f"{name} {arg}"
    event = events.Routed(what, route, done, reason)
    print(f"[CONTROL] {event.describe()}")
    _emit(event)


def execute_steps(steps):
    """Run a tuple of steps (actions.py format); True if any step ran."""
    executed = False

    for step in steps:
        if not actions.is_valid_step(step):
            print(f"[COMMAND] Ignoring invalid step: {step!r}")
            continue

        kind = step[0]

        try:
            if kind == "action":
                executed = run_action(step[1], step[2]) or executed
                continue

            if not is_powerpoint_foreground():
                continue

            if kind == "press":
                pyautogui.press(step[1])
            elif kind == "hotkey":
                pyautogui.hotkey(*step[1])
            elif kind == "type":
                pyautogui.typewrite(step[1], interval=0.05)

            executed = True

        except Exception as error:
            log.warning("execute_steps failed", exc_info=True)
            print(f"[COMMAND] Step {step!r} failed: {error}")

    return executed


def execute_command(text):
    global last_command_time

    text = text.lower().strip()

    if not text or not recognition_enabled.is_set():
        return

    match = match_command(text)

    if match is None:
        _emit(events.Unmatched(text))
        return

    now = time.monotonic()

    if now - last_command_time < COMMAND_COOLDOWN:
        return

    command, steps = match

    if not execute_steps(steps):
        return

    print(f"[COMMAND] {command}")
    last_command_time = now
    _emit(events.CommandRan(command))


# ============================================================
# KEYBOARD SHORTCUTS
# ============================================================

def on_key_press(key):
    if key == keyboard.Key.f8:
        if recognition_enabled.is_set():
            recognition_enabled.clear()
            print("[VOICE] Recognition DISABLED")
        else:
            recognition_enabled.set()
            print("[VOICE] Recognition ENABLED")



def start_hotkey_listener():
    listener = keyboard.Listener(on_press=on_key_press)
    listener.daemon = True
    listener.start()
    return listener


# ============================================================
# SPEECH RECOGNITION
# ============================================================

# Imported here (not at the top) to keep this section self-contained.
import grammar  # noqa: E402
import vocabulary  # noqa: E402

# Restrict the recogniser to the app's vocabulary (see grammar.py). Set to
# False to troubleshoot with the model's full open vocabulary.
USE_GRAMMAR = True

# Act on partial results: a short command (one that cannot be extended by
# further words, unlike "go to slide twenty ...") fires as soon as the same
# partial text has been seen this many times in a row, i.e. once it has not
# changed for (PARTIAL_STABLE_COUNT - 1) audio blocks: 0.3 s with 0.1 s
# blocks. (With the old 0.5 s blocks it took 0.5 to 1 s.)
USE_PARTIAL_RESULTS = True
PARTIAL_STABLE_COUNT = 4

UNKNOWN_TOKEN = grammar.UNKNOWN

# Set from any thread when the vocabulary changes; the recognition thread
# applies the new grammar (Vosk recognisers are not thread-safe).
_grammar_dirty = threading.Event()


def _on_vocabulary_changed():
    _grammar_dirty.set()


vocabulary.add_listener(_on_vocabulary_changed)


def clean_recognized_text(text):
    """Strip "[unk]" tokens and extra whitespace; "" means silence."""
    words = str(text or "").split()
    return " ".join(word for word in words if word != UNKNOWN_TOKEN).strip()


def create_recognizer(model, sample_rate):
    """Create the Kaldi recogniser, restricted to the grammar if enabled."""
    if USE_GRAMMAR:
        _grammar_dirty.clear()

        try:
            recognizer = KaldiRecognizer(
                model, sample_rate, grammar.grammar_json()
            )
            print("[VOICE] Restricted command grammar enabled.")
            return recognizer
        except Exception as error:
            log.warning("create_recognizer failed", exc_info=True)
            print(f"[VOICE] Grammar unavailable, using full vocabulary: {error}")

    return KaldiRecognizer(model, sample_rate)


class _UtteranceState:
    """Partial-result bookkeeping for the utterance being decoded."""

    def __init__(self, recognizer=None):
        self.recognizer = recognizer
        self.reset()

    def reset(self):
        self.last_partial = ""
        self.stable_count = 0
        self.evaluated = None   # partial text already checked for a match
        self.fired = None       # text executed early in this utterance


_utterance = _UtteranceState()


def _state_for(recognizer):
    global _utterance

    if _utterance.recognizer is not recognizer:
        _utterance = _UtteranceState(recognizer)

    return _utterance


def _apply_grammar(recognizer, state):
    """Apply the rebuilt grammar. Only call on the recognition thread."""
    _grammar_dirty.clear()

    try:
        # SetGrammar is ignored while an utterance is being decoded.
        recognizer.Reset()
        recognizer.SetGrammar(grammar.grammar_json())
        print("[VOICE] Command grammar updated.")
    except Exception as error:
        log.warning("_apply_grammar failed", exc_info=True)
        print(f"[VOICE] Could not update the grammar: {error}")

    state.reset()


def is_early_command(match):
    """True if a match may fire on a partial result.

    Commands whose last word could still be extended (slide numbers,
    typed text) must wait for the final result.
    """
    if not isinstance(match, tuple) or len(match) < 2:
        return False

    try:
        for step in match[1]:
            kind = step[0]

            if kind == "type":
                return False

            if kind == "action" and step[1] == "goto":
                return False
    except Exception:
        log.debug("is_early_command failed", exc_info=True)
        return False

    return True


def _handle_partial(recognizer, state):
    if state.fired is not None:
        return  # this utterance was already handled; wait for its end

    try:
        partial = json.loads(recognizer.PartialResult()).get("partial", "")
    except Exception:
        log.debug("_handle_partial failed", exc_info=True)
        return

    partial = clean_recognized_text(partial).lower()

    if not partial:
        state.last_partial = ""
        state.stable_count = 0
        return

    if partial == state.last_partial:
        state.stable_count += 1
    else:
        state.last_partial = partial
        state.stable_count = 1

    if state.stable_count < PARTIAL_STABLE_COUNT:
        return

    if partial == state.evaluated or not recognition_enabled.is_set():
        return

    state.evaluated = partial

    try:
        match = match_command(partial)
    except Exception:
        log.debug("_handle_partial failed", exc_info=True)
        return

    if match is None or not is_early_command(match):
        return

    print(f"[RECOGNIZED] {partial} (early)")
    _emit(events.Heard(partial, early=True))
    state.fired = partial
    execute_command(partial)


def process_audio_queue(recognizer):
    try:
        data = audio_queue.get(timeout=0.25)
    except queue.Empty:
        return

    state = _state_for(recognizer)

    if (
        USE_GRAMMAR
        and _grammar_dirty.is_set()
        and not state.last_partial
        and state.fired is None
    ):
        # Between utterances: nothing in progress is lost.
        _apply_grammar(recognizer, state)

    if recognizer.AcceptWaveform(data):
        result = json.loads(recognizer.Result())
        recognized_text = clean_recognized_text(result.get("text", ""))
        fired_early = state.fired
        state.reset()

        if not recognized_text:
            return  # silence or only out-of-grammar speech ("[unk]")

        if fired_early is not None:
            # Already executed from a partial result; do not run it twice.
            return

        print(f"[RECOGNIZED] {recognized_text}")
        _emit(events.Heard(recognized_text))
        execute_command(recognized_text)

    elif USE_PARTIAL_RESULTS:
        _handle_partial(recognizer, state)


# ============================================================
# RECORDING LOOP
# ============================================================

def run_device(device, model):
    print()
    print("[AUDIO] Preparing selected recording device...")
    print(f"        Name:     {device['name']}")
    print(f"        Host API: {device['hostapi']}")
    print(f"        Index:    {device['index']}")

    if is_bluetooth_device(device["name"]):
        print("[BLUETOOTH] Bluetooth headset microphone selected.")
        print(
            "[BLUETOOTH] Opening its capture endpoint. "
            "Windows may activate Hands-Free mode."
        )
    else:
        print("[AUDIO] Using the selected microphone directly.")

    set_audio_state(AUDIO_NOT_READY)

    try:
        sample_rate = get_supported_sample_rate(device)
    except Exception as exc:
        log.warning("run_device failed", exc_info=True)
        set_audio_state(AUDIO_NOT_READY)
        print(f"[AUDIO ERROR] {exc}")
        return "error"

    print(f"[AUDIO] Sample rate: {sample_rate} Hz")

    recognizer = create_recognizer(model, sample_rate)

    clear_audio_queue()

    print("[AUDIO] Opening recording stream...")

    global _last_audio_time

    try:
        with open_audio_stream(device, sample_rate):
            _last_audio_time = time.monotonic()
            set_audio_state(AUDIO_READY)
            print("[AUDIO] Recording started successfully.")
            print("[VOICE] Waiting for commands...")
            print("[HOTKEY] F8 = Toggle voice recognition")

            last_check = time.monotonic()

            while not stop_event.is_set():

                if device_selection_requested.is_set():
                    device_selection_requested.clear()
                    print("[DEVICE] Reopening device selector...")
                    return "select_device"

                process_audio_queue(recognizer)

                now = time.monotonic()

                if now - _last_audio_time >= STREAM_STALL_SECONDS:
                    set_audio_state(AUDIO_NONE)
                    print(
                        f"[AUDIO] No audio for {STREAM_STALL_SECONDS:.0f}s; "
                        "the device was probably disconnected."
                    )
                    return "device_lost"

                if now - last_check >= DEVICE_CHECK_INTERVAL:
                    last_check = now

                    current_device = refresh_device(device)

                    if current_device is None:
                        set_audio_state(AUDIO_NONE)
                        print("[AUDIO] Selected device is no longer available.")
                        return "device_lost"

                    if current_device["index"] != device["index"]:
                        print("[AUDIO] Device index changed.")
                        return "device_changed"

        return "stopped"

    except Exception as exc:
        log.warning("run_device failed", exc_info=True)
        set_audio_state(AUDIO_NOT_READY)
        print(f"[AUDIO ERROR] {exc}")
        return "error"

    finally:
        reset_audio_level()


# ============================================================
# MAIN AUDIO CONTROL LOOP
# ============================================================

def run_audio_recognition(model, selected_device):

    while not stop_event.is_set():

        if selected_device is None:
            selected_device = select_input_device()

            if selected_device is None:
                break

        result = run_device(selected_device, model)

        if result == "stopped":
            break

        if result == "select_device":
            selected_device = select_input_device()
            continue

        if result in ("device_lost", "error"):
            # Keep waiting for the chosen device to become ready
            # instead of switching to another one.
            if result == "device_lost":
                set_audio_state(AUDIO_NONE)

            print(
                f"[AUDIO] Waiting for the device to become ready "
                f"(retry in {RECONNECT_DELAY:.0f}s)..."
            )

            if stop_event.wait(RECONNECT_DELAY):
                break

            rescan_devices(force=True)   # see a reconnected device
            selected_device = select_input_device()
            continue

        if result == "device_changed":
            rescan_devices(force=True)
            refreshed = refresh_device(selected_device)

            if refreshed:
                selected_device = refreshed
                continue

            selected_device = None
            continue

        time.sleep(RECONNECT_DELAY)

    return
