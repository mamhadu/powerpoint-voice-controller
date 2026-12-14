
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
import win32gui
from pynput import keyboard
from vosk import Model, KaldiRecognizer

import model_manager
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
    try:
        hwnd = win32gui.GetForegroundWindow()

        if not hwnd:
            return False

        title = win32gui.GetWindowText(hwnd)

        return "powerpoint" in title.lower()

    except Exception:
        return False


# ============================================================
# TOLERANT COMMAND MATCHING
# ============================================================

# A command action is a tuple of steps: ("press", key) presses a key,
# ("type", text) types text.
PRESS_RIGHT = (("press", "right"),)
PRESS_LEFT = (("press", "left"),)
PRESS_HOME = (("press", "home"),)
PRESS_END = (("press", "end"),)
PRESS_ESC = (("press", "esc"),)
PRESS_F5 = (("press", "f5"),)
PRESS_B = (("press", "b"),)

CMD_BLACK = "Black screen"
CMD_RESUME = "Resume"

# (phrase, command name, steps). Phrases are matched after filler
# words are removed, so "go to the beginning" == "go to beginning".
# The first phrase listed for a command is its canonical phrase.
COMMANDS = (
    ("next slide", "Next slide", PRESS_RIGHT),
    ("previous slide", "Previous slide", PRESS_LEFT),
    ("first slide", "First slide", PRESS_HOME),
    ("last slide", "Last slide", PRESS_END),
    ("go to beginning", "Go to beginning", PRESS_HOME),
    ("black screen", CMD_BLACK, PRESS_B),
    ("resume", CMD_RESUME, PRESS_B),
    ("start presentation", "Start presentation", PRESS_F5),
    ("end presentation", "End presentation", PRESS_ESC),
    ("stop presentation", "End presentation", PRESS_ESC),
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
    "screen": {"screens"},
    "first": {"fist"},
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

    return (
        f"Go to slide {number}",
        (("type", str(number)), ("press", "enter")),
    )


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

    steps is a tuple of ("press", key) / ("type", text) actions.
    User aliases are consulted first (exact match on the filler-stripped
    words). Otherwise every word of a command phrase must be matched in
    order and contiguously, allowing known recognition variants, and the
    utterance may contain at most MAX_EXTRA_WORDS other words.
    """

    heard = tokenize(text)

    if not heard:
        return None

    target = user_aliases.lookup(" ".join(heard))

    if target is not None:
        aliased = _match_phrase(tokenize(target), target)

        if aliased is not None:
            return aliased

    numbered = match_slide_number(heard)

    if numbered is not None:
        return numbered

    return _match_phrase(heard, None)


# ============================================================
# EVENT HOOKS AND COMMAND EXECUTION
# ============================================================

# Optional listeners (set by the GUI). Called on a short-lived worker
# thread so a slow or faulty listener never blocks recognition.
on_command = None    # callable(name: str)
on_unmatched = None  # callable(text: str)

# True while this app has put the slideshow on a black screen.
black_screen_active = False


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


def _run_steps(steps):
    for kind, value in steps:
        if kind == "press":
            pyautogui.press(value)
        elif kind == "type":
            pyautogui.typewrite(value, interval=0.05)


def execute_command(text):
    global last_command_time, black_screen_active

    text = text.lower().strip()

    if not text or not recognition_enabled.is_set():
        return

    match = match_command(text)

    if match is None:
        _fire_hook(on_unmatched, text)
        return

    if not is_powerpoint_foreground():
        return

    now = time.monotonic()

    if now - last_command_time < COMMAND_COOLDOWN:
        return

    command, steps = match

    # "b" toggles the black screen, so only send it when it matters.
    if command == CMD_RESUME and not black_screen_active:
        return

    if command == CMD_BLACK and black_screen_active:
        return

    print(f"[COMMAND] {command}")
    _run_steps(steps)
    last_command_time = now
    black_screen_active = command == CMD_BLACK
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
    slide titles, typed text) must wait for the final result.
    """
    if not isinstance(match, tuple) or len(match) < 2:
        return False

    try:
        for step in match[1]:
            kind = step[0]

            if kind == "type":
                return False

            if kind == "action" and step[1] in ("goto", "goto_title"):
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
