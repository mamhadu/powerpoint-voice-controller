"""Pure helpers of the Activity page (no Tk; unit tested).

The page shows gui_logic.ActivityRecord objects newest first. These helpers
decide which records are visible (filter + search + cap), what the result
chip says, the caption lines of a row, and how to update the rendered rows
without rebuilding them all on every "activity" event.
"""
import gui_logic
import user_aliases

# Filter segments: (key, label)
FILTER_ALL = "all"
FILTER_UNRECOGNISED = "unrecognised"
FILTER_COMMANDS = "commands"
FILTERS = (
    (FILTER_ALL, "All"),
    (FILTER_UNRECOGNISED, "Not understood"),
    (FILTER_COMMANDS, "Commands"),
)

# Rows rendered at once; "Show more" adds another page.
PAGE_SIZE = 100

# Chip kinds (the page maps them to token colours)
CHIP_MATCHED = "matched"            # green
CHIP_UNRECOGNISED = "unrecognised"  # red
CHIP_IGNORED = "ignored"            # grey
CHIP_PENDING = "pending"            # grey, "..."

PENDING_TEXT = "…"
CHOICE_SEARCH_MIN = 8   # show a search box in "Map to..." above this many


def chip(record):
    """(text, kind) of the result chip of RECORD."""
    status = record.status
    if status == gui_logic.ACTIVITY_MATCHED:
        return record.command or "Command", CHIP_MATCHED
    if status == gui_logic.ACTIVITY_UNRECOGNISED:
        return "Not understood", CHIP_UNRECOGNISED
    if status == gui_logic.ACTIVITY_IGNORED:
        return "No action", CHIP_IGNORED
    return PENDING_TEXT, CHIP_PENDING


def heard_text(record):
    """What was heard, quoted ("" when the record has no text)."""
    heard = " ".join(str(record.heard or "").split())
    return f"“{heard}”" if heard else ""


def routes_caption(record):
    """The routes a command took, e.g. "next via slideshow (COM): ok"."""
    return " · ".join(str(route) for route in record.routes if route)


def note_text(record):
    """Extra note of a row ("Voice paused") or ""."""
    if record.paused:
        return "Voice paused"
    return ""


def is_early(record):
    """Fired on a partial result (lightning mark)."""
    return bool(record.early)


def can_map(record):
    """A "Map to..." button is offered for not-understood rows with text."""
    return (record.status == gui_logic.ACTIVITY_UNRECOGNISED
            and bool(str(record.heard or "").strip()))


def mapped_target(record, aliases):
    """Command phrase the heard text of RECORD is mapped to, or None.

    ALIASES is app.commands.aliases() ({normalised heard: command phrase})."""
    if not aliases or not can_map(record):
        return None
    return aliases.get(user_aliases.normalize(record.heard))


def matches_filter(record, kind):
    if kind == FILTER_UNRECOGNISED:
        return record.status == gui_logic.ACTIVITY_UNRECOGNISED
    if kind == FILTER_COMMANDS:
        return record.status == gui_logic.ACTIVITY_MATCHED
    return True


def _fold(text):
    return " ".join(str(text or "").lower().split())


def matches_search(record, query):
    """Case-insensitive substring search over the heard text and the
    matched command name (an empty query matches everything)."""
    query = _fold(query)
    if not query:
        return True
    return query in _fold(record.heard) or query in _fold(record.command)


def visible_records(records, kind=FILTER_ALL, query="", limit=PAGE_SIZE):
    """Records to render, newest first, and the number of matches.

    RECORDS is app.activity.records (oldest first). Returns (shown, total) where
    SHOWN holds at most LIMIT records and TOTAL counts every match."""
    matching = [record for record in reversed(records)
                if matches_filter(record, kind)
                and matches_search(record, query)]
    if limit is not None and limit >= 0:
        return matching[:limit], len(matching)
    return matching, len(matching)


def show_more_text(shown, total):
    """Label of the "Show more" button, or "" when everything is shown."""
    hidden = total - shown
    if hidden <= 0:
        return ""
    return f"Show {min(hidden, PAGE_SIZE)} more ({hidden} older)"


def plan_update(current, desired):
    """How to go from the rendered row ids CURRENT to DESIRED (both newest
    first) without a rebuild when possible.

    Returns one of
      ("same", [], [])               nothing to add or remove
      ("prepend", new_ids, gone_ids) insert NEW_IDS (in order) above the
                                     first row and remove GONE_IDS (the
                                     oldest rows that fell off the cap)
      ("rebuild", [], [])            anything else (filter change, reorder)
    """
    current, desired = list(current), list(desired)
    if current == desired:
        return "same", [], []
    known = set(current)
    added = 0
    while added < len(desired) and desired[added] not in known:
        added += 1
    rest = desired[added:]
    if rest == current[:len(rest)]:
        return "prepend", desired[:added], current[len(rest):]
    return "rebuild", [], []


def filter_choices(choices, query):
    """Command phrases containing every word of QUERY, phrases starting with
    the query first (the order is otherwise kept)."""
    words = _fold(query).split()
    if not words:
        return list(choices)
    hits = [c for c in choices if all(word in _fold(c) for word in words)]
    first = [c for c in hits if _fold(c).startswith(_fold(query))]
    return first + [c for c in hits if c not in first]


def at_bottom(yview, tolerance=0.001):
    """True when a Text/Canvas yview() (first, last) shows the end, i.e.
    new log lines should scroll into view."""
    try:
        return float(yview[1]) >= 1.0 - tolerance
    except (TypeError, ValueError, IndexError):
        return True
