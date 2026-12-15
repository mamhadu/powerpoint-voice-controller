
import sys
import json
import queue
import re
import time
from array import array
import threading
from difflib import SequenceMatcher
from pathlib import Path

import sounddevice as sd
import pyautogui
from pynput import keyboard
from vosk import Model, KaldiRecognizer

import actions
import model_manager
import powerpoint
import user_aliases


# ============================================================
# CONFIGURATION
# ============================================================

APP_NAME = "PowerPoint Voice Controller"
MODEL_NAME = model_manager.MODEL_NAME

PREFERRED_SAMPLE_RATE = 16000
DEVICE_CHECK_INTERVAL = 2.0
RECONNECT_DELAY = 2.0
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


def get_hostapis():
    return sd.query_hostapis()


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


def audio_callback(indata, frames, callback_time, status):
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

        except Exception:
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
        blocksize=8000,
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


CMD_BLACK = "Black screen"
CMD_WHITE = "White screen"
CMD_RESUME = "Resume"

# (phrase, command name, steps). Phrases are matched after filler
# words are removed, so "go to the beginning" == "go to beginning".
# The first phrase listed for a command is its canonical phrase.
COMMANDS = (
    ("next slide", "Next slide", _act(actions.NEXT)),
    ("previous slide", "Previous slide", _act(actions.PREVIOUS)),
    ("first slide", "First slide", _act(actions.FIRST)),
    ("last slide", "Last slide", _act(actions.LAST)),
    ("go to beginning", "Go to beginning", _act(actions.FIRST)),
    ("black screen", CMD_BLACK, _act(actions.BLACK)),
    ("white screen", CMD_WHITE, _act(actions.WHITE)),
    ("resume", CMD_RESUME, _act(actions.RESUME)),
    ("go back", "Go back", _act(actions.BACK)),
    ("start presentation", "Start presentation", _act(actions.START)),
    ("end presentation", "End presentation", _act(actions.END)),
    ("stop presentation", "End presentation", _act(actions.END)),
)

# Words ignored when matching (politeness / articles).
FILLER_WORDS = user_aliases.FILLER_WORDS

# Known Vosk mis-recognitions, per expected word.
WORD_ALIASES = {
    "slide": {"life", "flight", "night", "light", "slides", "slight", "side", "sled", "slice", "sly"},
    "next": {"nest", "nex"},
    "previous": {"previews", "preview", "pervious"},
    "beginning": {"beginnings", "beginning's", "begining"},
    "presentation": {"presentations", "presentation's"},
    "black": {"blank", "blacks"},
    "white": {"whites", "wight"},
    "screen": {"screens"},
    "first": {"fist"},
    "back": {"bach"},
}

# Fuzzy (similarity) matching is only allowed for longer words;
# short words must match exactly or via an alias.
FUZZY_MIN_LENGTH = 6
FUZZY_MIN_RATIO = 0.80

# Extra words (beyond the command itself) tolerated in one utterance,
# so ordinary sentences that merely contain a command are ignored.
MAX_EXTRA_WORDS = 1

# "go to slide N" / "slide N"
GOTO_SLIDE_PREFIX = ("go", "to")
GOTO_SLIDE_WORDS = {"slide", "slides"}
MAX_SLIDE_NUMBER = 999

_UNITS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9,
}
_TEENS = {
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19,
}
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
# Vosk homophones of number words, only trusted as the last number word.
_HOMOPHONES = {"to": 2, "too": 2, "for": 4, "won": 1, "ate": 8}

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
            print(f"[MATCHER] {error}")
            continue

        if result is None:
            continue

        valid = _valid_match(result)

        if valid is not None:
            return valid

        print(f"[MATCHER] Ignoring invalid result: {result!r}")

    return None


def command_choices():
    """Canonical, human-readable command phrases (e.g. for a dropdown)."""
    choices = []
    seen = set()

    for phrase, name, _steps in COMMANDS:
        if name not in seen:
            seen.add(name)
            choices.append(phrase)

    return choices


user_aliases.set_target_validator(
    lambda phrase: phrase in command_choices()
)


def tokenize(text):
    words = re.findall(r"[a-z0-9']+", text.lower())
    return [word for word in words if word not in FILLER_WORDS]


def word_matches(heard, expected):
    if heard == expected:
        return True

    if heard in WORD_ALIASES.get(expected, ()):
        return True

    if len(expected) >= FUZZY_MIN_LENGTH:
        ratio = SequenceMatcher(None, heard, expected).ratio()
        return ratio >= FUZZY_MIN_RATIO

    return False


def parse_number(words):
    """Parse spoken digits/words (1..999) into an int, or None."""
    if not words:
        return None

    if len(words) == 1 and words[0].isdigit():
        value = int(words[0])
        return value if 1 <= value <= MAX_SLIDE_NUMBER else None

    value = 0
    rest = list(words)

    # Optional hundreds: "[one|two|...] hundred" ("a" is a filler word).
    if "hundred" in rest:
        index = rest.index("hundred")

        if index == 0:
            hundreds = 1
        elif index == 1 and rest[0] in _UNITS:
            hundreds = _UNITS[rest[0]]
        else:
            return None

        value = hundreds * 100
        rest = rest[index + 1:]

        if not rest:
            return value

    homophone = _HOMOPHONES
    if len(rest) == 1:
        word = rest[0]

        if word in _UNITS:
            return value + _UNITS[word]

        if word in _TEENS:
            return value + _TEENS[word]

        if word in _TENS:
            return value + _TENS[word]

        if word in homophone:
            return value + homophone[word]

        return None

    if len(rest) == 2 and rest[0] in _TENS:
        last = rest[1]

        if last in _UNITS:
            return value + _TENS[rest[0]] + _UNITS[last]

        if last in homophone:
            return value + _TENS[rest[0]] + homophone[last]

    return None


def match_slide_number(heard):
    """Match "go to slide N" / "slide N" -> (name, steps) or None."""
    words = list(heard)

    if len(words) >= 3 and tuple(words[:2]) == GOTO_SLIDE_PREFIX:
        words = words[2:]
        slide_ok = lambda w: w in GOTO_SLIDE_WORDS or word_matches(w, "slide")
    else:
        slide_ok = lambda w: w in GOTO_SLIDE_WORDS

    if len(words) < 2 or not slide_ok(words[0]):
        return None

    number = parse_number(words[1:])

    if number is None:
        return None

    return f"Go to slide {number}", _act(actions.GOTO, number)


def _match_goto_builtin(heard):
    """"go to the last slide" -> the built-in "last slide" command.

    Only phrases of built-in commands ending in "slide" are accepted after
    "go to", and they must match exactly (no extra words).
    """
    if len(heard) < 3 or tuple(heard[:2]) != GOTO_SLIDE_PREFIX:
        return None

    rest = heard[2:]

    for phrase, _name, _steps in COMMANDS:
        if phrase.endswith(" slide"):
            builtin = _match_phrase(rest, phrase)

            if builtin is not None:
                return builtin

    return None


def _match_phrase(heard, wanted):
    """Match one canonical phrase (by its tokens) against heard tokens."""
    for phrase, command, steps in COMMANDS:
        if wanted is not None and phrase != wanted:
            continue

        expected = phrase.split()
        size = len(expected)
        extra = 0 if wanted is not None else MAX_EXTRA_WORDS

        if not size <= len(heard) <= size + extra:
            continue

        for start in range(len(heard) - size + 1):
            window = heard[start:start + size]

            if all(
                word_matches(h, e) for h, e in zip(window, expected)
            ):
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

    heard = tokenize(text)

    if not heard:
        return None

    target = user_aliases.lookup(" ".join(heard))

    if target is not None:
        aliased = _match_phrase(tokenize(target), target)

        if aliased is not None:
            return aliased

    extra = _match_extra(text)

    if extra is not None:
        return extra

    numbered = match_slide_number(heard)

    if numbered is not None:
        return numbered

    goto_builtin = _match_goto_builtin(heard)

    if goto_builtin is not None:
        return goto_builtin

    return _match_phrase(heard, None)


# ============================================================
# EVENT HOOKS AND COMMAND EXECUTION
# ============================================================

# Optional listeners (set by the GUI). Called on a short-lived worker
# thread so a slow or faulty listener never blocks recognition.
on_command = None    # callable(name: str)
on_unmatched = None  # callable(text: str)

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


def _call_hook(hook, argument):
    try:
        hook(argument)
    except Exception as error:
        print(f"[HOOK] Listener failed: {error}")


def _fire_hook(hook, argument):
    if hook is None:
        return

    threading.Thread(
        target=_call_hook, args=(hook, argument), daemon=True
    ).start()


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

    if name in actions.ACTIONS_WITH_ARG:
        done = bool(function(arg))
    else:
        done = bool(function())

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
    """One log line saying how an action was sent and whether it worked."""
    what = name if arg is None else f"{name} {arg}"
    result = "ok" if done else "not done"
    suffix = f" ({reason})" if reason else ""
    print(f"[CONTROL] {what} via {route}: {result}{suffix}")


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
            print(f"[COMMAND] Step {step!r} failed: {error}")

    return executed


def execute_command(text):
    global last_command_time

    text = text.lower().strip()

    if not text or not recognition_enabled.is_set():
        return

    match = match_command(text)

    if match is None:
        _fire_hook(on_unmatched, text)
        return

    now = time.monotonic()

    if now - last_command_time < COMMAND_COOLDOWN:
        return

    command, steps = match

    if not execute_steps(steps):
        return

    print(f"[COMMAND] {command}")
    last_command_time = now
    _fire_hook(on_command, command)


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
# partial text has been seen this many times in a row.
USE_PARTIAL_RESULTS = True
PARTIAL_STABLE_COUNT = 2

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
        return False

    return True


def _handle_partial(recognizer, state):
    if state.fired is not None:
        return  # this utterance was already handled; wait for its end

    try:
        partial = json.loads(recognizer.PartialResult()).get("partial", "")
    except Exception:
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
        return

    if match is None or not is_early_command(match):
        return

    print(f"[RECOGNIZED] {partial} (early)")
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
        set_audio_state(AUDIO_NOT_READY)
        print(f"[AUDIO ERROR] {exc}")
        return "error"

    print(f"[AUDIO] Sample rate: {sample_rate} Hz")

    recognizer = create_recognizer(model, sample_rate)

    clear_audio_queue()

    print("[AUDIO] Opening recording stream...")

    try:
        with create_audio_stream(device, sample_rate):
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

            selected_device = select_input_device()
            continue

        if result == "device_changed":
            refreshed = refresh_device(selected_device)

            if refreshed:
                selected_device = refreshed
                continue

            selected_device = None
            continue

        time.sleep(RECONNECT_DELAY)

    return
