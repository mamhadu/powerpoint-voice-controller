"""User-defined voice aliases ("mis-hear log -> one-click alias" backend).

Maps a normalised heard phrase (for example "next flight") to a canonical
command phrase (for example "next slide"). Stored as JSON in
``user_aliases.json`` inside the application data directory.

All functions are thread-safe. A missing or corrupt file is tolerated.
"""

import json
import os
import threading
from pathlib import Path

import languages

ALIASES_FILE_NAME = "user_aliases.json"

# Words ignored when matching (politeness / articles). The engine's
# tokenizer uses the same set so both sides normalise identically.
FILLER_WORDS = {
    "the", "a", "please", "now", "ok", "okay", "thanks", "thank",
    "you", "uh", "um", "and",
}

_lock = threading.RLock()
_cache = None  # (path, mtime_ns, dict)
_target_validator = None


def set_target_validator(validator):
    """Register a callable(phrase) -> bool used to validate alias targets."""
    global _target_validator
    _target_validator = validator


def normalize(text):
    """Lower-case, strip fillers and punctuation; return a single string.

    Uses the filler words of the active speech language (languages.py);
    FILLER_WORDS above is the English set, kept for reference.
    """
    fillers = languages.current().fillers
    return " ".join(
        word for word in languages.words(text) if word not in fillers
    )


def _data_dir():
    override = os.environ.get("PPVC_DATA_DIR")

    if override:
        return Path(override)

    try:
        from app_paths import app_data_dir
    except ImportError:
        base = os.environ.get("APPDATA") or str(Path.home())
        return Path(base) / "PowerPoint Voice Controller"

    return Path(app_data_dir())


def aliases_path():
    return _data_dir() / ALIASES_FILE_NAME


def _load():
    path = aliases_path()

    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return {}

    global _cache

    if _cache and _cache[0] == path and _cache[1] == mtime:
        return _cache[2]

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

    data = {}

    if isinstance(raw, dict):
        for heard, target in raw.items():
            if isinstance(heard, str) and isinstance(target, str):
                heard_n, target_n = normalize(heard), normalize(target)

                if heard_n and target_n:
                    data[heard_n] = target_n

    _cache = (path, mtime, data)
    return data


def _save(data):
    global _cache

    path = aliases_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True),
        encoding="utf-8",
    )
    os.replace(temp, path)
    _cache = (path, path.stat().st_mtime_ns, dict(data))


def all_aliases():
    """Return a copy of the {heard phrase: command phrase} mapping."""
    with _lock:
        return dict(_load())


def lookup(text):
    """Return the canonical command phrase for the heard text, or None."""
    heard = normalize(text)

    if not heard:
        return None

    with _lock:
        return _load().get(heard)


def add_alias(heard, command_phrase):
    """Store an alias. Raises ValueError for empty or invalid input."""
    heard_n = normalize(heard)
    target_n = normalize(command_phrase)

    if not heard_n:
        raise ValueError("The heard phrase is empty.")

    if not target_n:
        raise ValueError("The command phrase is empty.")

    if _target_validator is not None and not _target_validator(target_n):
        raise ValueError(f"Unknown command phrase: {command_phrase!r}")

    with _lock:
        data = dict(_load())
        data[heard_n] = target_n
        _save(data)

    return heard_n


def remove_alias(heard):
    """Remove an alias; return True if it existed."""
    heard_n = normalize(heard)

    with _lock:
        data = dict(_load())

        if heard_n not in data:
            return False

        del data[heard_n]
        _save(data)

    return True
