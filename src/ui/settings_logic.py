"""Pure helpers of the Settings and onboarding pages (no Tk, tested).

- friendly names for the theme and toast-position choices,
- the search filter of the Settings page,
- the onboarding decision and step bookkeeping.
"""
from dataclasses import dataclass, field

import languages
import settings as settings_store

REPO_URL = "https://github.com/mamhadu/powerpoint-voice-controller"
LICENSE_URL = REPO_URL + "/blob/main/LICENSE"

# ------------------------------------------------------------
# Friendly names of fixed-choice settings
# ------------------------------------------------------------

THEME_NAMES = {
    "system": "Use system setting",
    "light": "Light",
    "dark": "Dark",
}


def position_label(key):
    """"top-right" -> "Top right" (unknown keys are prettified too)."""
    words = str(key or "").replace("_", "-").split("-")
    text = " ".join(word for word in words if word)
    return text[:1].upper() + text[1:].lower() if text else ""


def position_labels():
    """Friendly names of settings.OVERLAY_POSITIONS, in their order."""
    return [position_label(key) for key in settings_store.OVERLAY_POSITIONS]


def position_key(label, default="top-right"):
    """Inverse of position_label() for the known positions."""
    for key in settings_store.OVERLAY_POSITIONS:
        if position_label(key) == label or key == label:
            return key
    return default


def language_label(code):
    """Display name of a speech language code ("pt-PT" -> its own name)."""
    return languages.get(code).name


def language_labels():
    return [name for _code, name in languages.names()]


def language_key(label, default=languages.DEFAULT):
    for code, name in languages.names():
        if label in (name, code):
            return code
    return default


def model_storage_text(status):
    """Status line of a speech model row (model_manager.model_status())."""
    if status.get("path") is None:
        return "Not downloaded"
    megabytes = max(1, round(status.get("size", 0) / 1_000_000))
    if not status.get("removable"):
        return f"In use from another folder ({megabytes} MB); not managed here"
    return f"Downloaded, {megabytes} MB"


def log_size_text(size_bytes, enabled):
    """Status line of the diagnostics log row."""
    if size_bytes <= 0:
        used = "Empty"
    elif size_bytes < 1_000_000:
        used = f"{max(1, round(size_bytes / 1000))} KB"
    else:
        used = f"{size_bytes / 1_000_000:.1f} MB"
    state = "On" if enabled else "Off"
    return f"{state} · {used} (at most 3 MB)"


def theme_label(key):
    return THEME_NAMES.get(key, THEME_NAMES["system"])


def theme_labels():
    return [theme_label(key) for key in settings_store.THEMES]


def theme_key(label, default="system"):
    for key in settings_store.THEMES:
        if theme_label(key) == label or key == label:
            return key
    return default


# ------------------------------------------------------------
# Search filter
# ------------------------------------------------------------

@dataclass
class SearchEntry:
    """One searchable row of the Settings page."""
    key: str
    group: str
    title: str
    description: str = ""
    keywords: tuple = field(default_factory=tuple)

    def haystack(self):
        return normalize(" ".join(
            (self.group, self.title, self.description, *self.keywords)))


def normalize(text):
    """Lower-case, punctuation-insensitive, single-spaced text."""
    cleaned = "".join(ch.lower() if ch.isalnum() else " "
                      for ch in str(text or ""))
    return " ".join(cleaned.split())


def matches(entry, query):
    """True when every word of QUERY occurs in the entry's text (prefix or
    substring). An empty query matches everything."""
    words = normalize(query).split()
    if not words:
        return True
    hay = entry.haystack()
    return all(word in hay for word in words)


def visible_groups(entries, query):
    """Ordered {group: [keys]} with only the groups that have a match."""
    groups = {}
    for entry in entries:
        if matches(entry, query):
            groups.setdefault(entry.group, []).append(entry.key)
    return groups


# ------------------------------------------------------------
# Onboarding
# ------------------------------------------------------------

ONBOARDING_STEPS = ("Welcome", "Microphone", "Try it")


def needs_onboarding(settings):
    """True until the first-run setup was finished or skipped."""
    return not bool(getattr(settings, "onboarding_done", False))


def clamp_step(step):
    return max(0, min(len(ONBOARDING_STEPS) - 1, int(step)))


def step_caption(step):
    step = clamp_step(step)
    return f"Step {step + 1} of {len(ONBOARDING_STEPS)}"


def is_success_record(record):
    """An activity record that proves a voice command works."""
    return bool(getattr(record, "understood", False)
                and getattr(record, "command", None))


def update_message(result):
    """Inline text of an "update_check" payload."""
    if not isinstance(result, dict):
        return ""
    message = result.get("message") or ""
    if message:
        return message
    return "An update is available." if result.get("info") else \
        "You have the latest version."
