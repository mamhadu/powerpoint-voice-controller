"""Display-free helpers of the Commands page (search, grouping, row text).

No tkinter here, so everything is unit-tested without a display
(tests/test_ui_commands.py).
"""
import re

import command_map
import languages
from user_aliases import normalize

# Built-in commands are grouped by the first matching keyword of their
# phrase (lower case). The order of GROUPS is the display order.
GROUPS = ("Navigation", "Screen", "Slideshow", "Other")

_GROUP_KEYWORDS = (
    ("Screen", ("black screen", "white screen", "resume", "blank",
                "ecrã", "continuar", "retomar")),
    ("Slideshow", ("presentation", "slideshow", "slide show",
                   "apresentação")),
    ("Navigation", ("next", "previous", "slide", "first", "last",
                    "beginning", "go back", "back",
                    "diapositivo", "seguinte", "anterior", "primeiro",
                    "último", "início", "voltar")),
)

STEP_SEPARATOR = "  →  "   # "  ->  " with a real arrow

def normalize_query(text):
    """Lower-case search words (punctuation and quotes ignored)."""
    return languages.words(text or "")


def matches(query, *fields):
    """True when every word of QUERY occurs in one of FIELDS.

    QUERY is a string or the list from normalize_query(); an empty query
    matches everything. Words match as substrings ("sli" finds "slide").
    """
    words = normalize_query(query) if isinstance(query, str) else list(query)
    if not words:
        return True
    haystack = " ".join(" ".join(normalize_query(field)) for field in fields)
    return all(word in haystack for word in words)


def builtin_group(phrase):
    """Group name of a built-in command phrase."""
    text = " ".join(normalize_query(phrase))
    for group, keywords in _GROUP_KEYWORDS:
        if any(keyword in text for keyword in keywords):
            return group
    return "Other"


def group_builtins(builtins):
    """[(group, [(phrase, meaning), ...]), ...] in GROUPS order.

    Empty groups are left out; the order inside a group is kept.
    """
    groups = {name: [] for name in GROUPS}
    for phrase, meaning in builtins:
        groups[builtin_group(phrase)].append((phrase, meaning))
    return [(name, groups[name]) for name in GROUPS if groups[name]]


def filter_builtins(builtins, query):
    """group_builtins() limited to the rows matching QUERY."""
    rows = [(phrase, meaning) for phrase, meaning in builtins
            if matches(query, phrase, meaning)]
    return group_builtins(rows)


def steps_text(steps):
    """Readable step list: "Next slide -> Press Ctrl+S"."""
    return STEP_SEPARATOR.join(command_map.describe_step(step)
                               for step in steps or ())


def command_name(entry):
    """Display name when it differs from the phrase, else ""."""
    phrase = entry.get("phrase", "")
    name = (entry.get("name") or "").strip()
    return name if name and name != phrase else ""


def filter_commands(entries, query):
    """Custom command dicts matching QUERY (phrase, name or steps)."""
    words = normalize_query(query)
    return [entry for entry in entries
            if matches(words, entry.get("phrase", ""), entry.get("name", ""),
                       steps_text(entry.get("steps")))]


def filter_aliases(aliases, query):
    """Sorted [(heard, target)] of the ALIASES dict matching QUERY."""
    words = normalize_query(query)
    return [(heard, target) for heard, target in sorted(aliases.items())
            if matches(words, heard, target)]


def builtin_phrases(builtins):
    """Normalised phrases spoken for the built-ins ("next slide", ...).

    Expands "a / b" alternatives and drops optional "(...)" parts, so a
    custom command can be flagged as overriding a built-in.
    """
    phrases = set()
    for phrase, _meaning in builtins:
        for part in str(phrase).split("/"):
            part = normalize(re.sub(r"\([^)]*\)", " ", part))
            if part:
                phrases.add(part)
    return phrases


def overrides_builtin(phrase, builtin_set, choices=()):
    """True when a custom PHRASE equals a built-in phrase.

    BUILTIN_SET comes from builtin_phrases(); CHOICES are the engine's
    built-in command phrases (App.command_choices()). Phrases are compared
    the way the recogniser does (filler words such as "the" ignored).
    """
    text = normalize(phrase)
    if not text:
        return False
    return text in builtin_set or text in {normalize(c) for c in choices}


def summary(total, shown):
    """Header count text: "3", "1 of 3" while filtering."""
    if shown == total:
        return str(total)
    return f"{shown} of {total}"
