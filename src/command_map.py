"""User-defined voice commands ("command map").

Maps a spoken phrase (for example "save file") to a list of steps in the
format described in ``actions.py`` (for example ``[("hotkey", ("ctrl", "s"))]``).
Stored as JSON in ``command_map.json`` inside the application data directory.

Phrases are normalised the same way as user aliases: lower-case words with
filler words ("the", "please", ...) removed.

All functions are thread-safe. A missing or corrupt file is tolerated; invalid
entries in the file are ignored.
"""

import json
import os
import threading

import actions
import vocabulary
from app_paths import app_data_dir
from user_aliases import normalize

COMMANDS_FILE_NAME = "command_map.json"

_lock = threading.RLock()
_cache = None  # (path, mtime_ns, {phrase: entry})


# ---------------------------------------------------------------- storage

def commands_path():
    return app_data_dir() / COMMANDS_FILE_NAME


def _to_json_step(step):
    """Return STEP as JSON-friendly lists (tuples become lists)."""
    return [list(part) if isinstance(part, (tuple, list)) else part for part in step]


def _to_tuple_step(step):
    """Return STEP as nested tuples (the engine's format)."""
    return tuple(tuple(part) if isinstance(part, list) else part for part in step)


def _clean_phrase(phrase):
    """Normalise PHRASE; raise ValueError if it cannot be a command phrase."""
    phrase_n = normalize(phrase)

    if not phrase_n:
        raise ValueError("The phrase is empty.")

    if all(word.isdigit() for word in phrase_n.split()):
        raise ValueError("The phrase cannot consist of numbers only.")

    return phrase_n


def _clean_steps(steps):
    """Validate STEPS; return them as a list of JSON-friendly lists."""
    if isinstance(steps, (str, bytes)) or not isinstance(steps, (list, tuple)):
        raise ValueError("Steps must be a list.")

    if not steps:
        raise ValueError("A command needs at least one step.")

    cleaned = []

    for index, step in enumerate(steps, start=1):
        if not actions.is_valid_step(step):
            raise ValueError(f"Step {index} is not valid: {step!r}")
        cleaned.append(_to_json_step(step))

    return cleaned


def _make_entry(phrase, steps, name=None):
    phrase_n = _clean_phrase(phrase)
    steps_c = _clean_steps(steps)
    name_c = str(name).strip() if name is not None else ""
    return {"phrase": phrase_n, "name": name_c or phrase_n, "steps": steps_c}


def _load():
    global _cache

    path = commands_path()

    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return {}

    if _cache and _cache[0] == path and _cache[1] == mtime:
        return _cache[2]

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

    if isinstance(raw, dict):
        raw = raw.get("commands", [])

    data = {}

    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            try:
                entry = _make_entry(item.get("phrase", ""), item.get("steps"), item.get("name"))
            except (ValueError, TypeError):
                continue
            data[entry["phrase"]] = entry

    _cache = (path, mtime, data)
    return data


def _save(data):
    global _cache

    path = commands_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    entries = [data[key] for key in sorted(data)]
    temp.write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)
    _cache = (path, path.stat().st_mtime_ns, dict(data))


def _copy(entry):
    return {
        "phrase": entry["phrase"],
        "name": entry["name"],
        "steps": [_to_json_step(step) for step in entry["steps"]],
    }


# ---------------------------------------------------------------- public API

def all_commands():
    """Return all commands as a list of dicts sorted by phrase."""
    with _lock:
        data = _load()
        return [_copy(data[key]) for key in sorted(data)]


def get(phrase):
    """Return the command dict for PHRASE (normalised), or None."""
    phrase_n = normalize(phrase)

    with _lock:
        entry = _load().get(phrase_n)
        return _copy(entry) if entry else None


def phrases():
    """Return the list of command phrases (for the recogniser vocabulary)."""
    with _lock:
        return sorted(_load())


def add_command(phrase, steps, name=None):
    """Store a command, replacing one with the same phrase.

    Returns the stored dict. Raises ValueError for an empty or numbers-only
    phrase, an empty step list or any invalid step.
    """
    entry = _make_entry(phrase, steps, name)

    with _lock:
        data = dict(_load())
        data[entry["phrase"]] = entry
        _save(data)

    vocabulary.changed()
    return _copy(entry)


def remove_command(phrase):
    """Remove a command; return True if it existed."""
    phrase_n = normalize(phrase)

    with _lock:
        data = dict(_load())

        if phrase_n not in data:
            return False

        del data[phrase_n]
        _save(data)

    vocabulary.changed()
    return True


def match(text):
    """Engine matcher: return (name, tuple_of_steps) for TEXT or None."""
    phrase_n = normalize(text)

    if not phrase_n:
        return None

    with _lock:
        entry = _load().get(phrase_n)

    if entry is None:
        return None

    return entry["name"], tuple(_to_tuple_step(step) for step in entry["steps"])


def register(engine_module):
    """Hook the command map into the engine and the recogniser vocabulary.

    Calls ``engine_module.register_matcher(match)`` when the engine offers it
    and registers ``phrases`` as a vocabulary provider. Returns True if the
    matcher was registered with the engine.
    """
    registered = False
    register_matcher = getattr(engine_module, "register_matcher", None)

    if callable(register_matcher):
        register_matcher(match)
        registered = True

    vocabulary.register_provider(phrases)
    return registered


# ---------------------------------------------------------------- key parsing

_KEY_SYNONYMS = {
    "control": "ctrl",
    "windows": "win",
    "escape": "esc",
    "spacebar": "space",
    "arrowright": "right",
    "arrowleft": "left",
    "arrowup": "up",
    "arrowdown": "down",
    "del": "delete",
}


def _known_keys():
    try:
        import pyautogui
    except Exception:
        return None

    return set(getattr(pyautogui, "KEYBOARD_KEYS", ()) or ()) or None


def _clean_key(key, known):
    key = "".join(str(key).split()).lower()
    key = _KEY_SYNONYMS.get(key, key)

    if not key:
        raise ValueError("Empty key name.")

    if known is not None and key not in known:
        raise ValueError(f"Unknown key: {key!r}")

    return key


def parse_keys(text):
    """Turn a human key description into a step.

    "right"         -> ("press", "right")
    "Ctrl+Shift+S"  -> ("hotkey", ("ctrl", "shift", "s"))
    "type:hello"    -> ("type", "hello")

    Key names are checked against ``pyautogui.KEYBOARD_KEYS`` (any non-empty
    name is accepted if pyautogui cannot be imported). Raises ValueError.
    """
    text = str(text)
    stripped = text.strip()

    if stripped.lower().startswith("type:"):
        typed = stripped[len("type:"):]
        if not typed:
            raise ValueError("Nothing to type.")
        return ("type", typed)

    if not stripped:
        raise ValueError("No key given.")

    known = _known_keys()

    if "+" in stripped and stripped != "+":
        parts = stripped.split("+")
        # "ctrl++" means ctrl and the plus key.
        if stripped.endswith("++"):
            parts = parts[:-2] + ["+"]
        keys = tuple(_clean_key(part, known) for part in parts)
        if len(keys) == 1:
            return ("press", keys[0])
        return ("hotkey", keys)

    return ("press", _clean_key(stripped, known))


def format_keys(step):
    """Inverse of parse_keys for press/hotkey/type steps (for edit boxes)."""
    kind = step[0]

    if kind == "press":
        return step[1]
    if kind == "hotkey":
        return "+".join(step[1])
    if kind == "type":
        return "type:" + step[1]
    raise ValueError(f"Cannot format step as keys: {step!r}")


def _key_label(key):
    return key.upper() if len(key) == 1 else key.capitalize()


_ACTION_LABELS = {
    actions.NEXT: "Next slide",
    actions.PREVIOUS: "Previous slide",
    actions.FIRST: "First slide",
    actions.LAST: "Last slide",
    actions.BLACK: "Black screen",
    actions.WHITE: "White screen",
    actions.RESUME: "Resume",
    actions.BACK: "Back to previous position",
    actions.START: "Start slideshow",
    actions.END: "End slideshow",
}


def describe_step(step):
    """Return a short human-readable description of STEP."""
    if not actions.is_valid_step(step):
        return f"Invalid step: {step!r}"

    kind = step[0]

    if kind == "action":
        name, arg = step[1], step[2]
        if name == actions.GOTO:
            return f"Go to slide {arg}"
        if name == actions.GOTO_TITLE:
            return f'Go to slide "{arg}"'
        return _ACTION_LABELS.get(name, name)
    if kind == "press":
        return f"Press {_key_label(step[1])}"
    if kind == "hotkey":
        return "Press " + "+".join(_key_label(key) for key in step[1])
    return f'Type "{step[1]}"'
