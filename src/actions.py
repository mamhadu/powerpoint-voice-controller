"""Shared vocabulary for what a voice command does.

A matched command produces a tuple of *steps*. The engine's executor runs them
in order. Three kinds of step exist:

    ("action", NAME, ARG)   a semantic slideshow action, see ACTIONS below.
                            Executed through PowerPoint COM when a slideshow is
                            running, otherwise mapped to key presses (only when
                            the PowerPoint process is in the foreground).
    ("press", KEY)          press one key (pyautogui key name, e.g. "right").
    ("hotkey", KEYS)        press a key combination, KEYS is a tuple such as
                            ("ctrl", "shift", "s").
    ("type", TEXT)          type text.

Custom user commands (command map) use exactly the same step format.
"""

NEXT = "next"
PREVIOUS = "previous"
FIRST = "first"
LAST = "last"
GOTO = "goto"              # ARG: slide number (int, 1-based)
GOTO_TITLE = "goto_title"  # ARG: spoken title text (str)
BLACK = "black"
WHITE = "white"
RESUME = "resume"
BACK = "back"              # return to the slide you jumped from
START = "start"
END = "end"

ACTIONS = (
    NEXT, PREVIOUS, FIRST, LAST, GOTO, GOTO_TITLE,
    BLACK, WHITE, RESUME, BACK, START, END,
)

# Actions that need an argument.
ACTIONS_WITH_ARG = (GOTO, GOTO_TITLE)

STEP_KINDS = ("action", "press", "hotkey", "type")


def action(name, arg=None):
    if name not in ACTIONS:
        raise ValueError(f"Unknown action: {name!r}")
    return ("action", name, arg)


def press(key):
    return ("press", str(key))


def hotkey(*keys):
    return ("hotkey", tuple(str(k) for k in keys))


def type_text(text):
    return ("type", str(text))


def is_valid_step(step):
    """Return True if STEP is a well-formed step tuple/list."""
    if not isinstance(step, (tuple, list)) or not step:
        return False

    kind = step[0]

    if kind == "action":
        return len(step) == 3 and step[1] in ACTIONS
    if kind == "press":
        return len(step) == 2 and isinstance(step[1], str) and bool(step[1])
    if kind == "hotkey":
        return (
            len(step) == 2
            and isinstance(step[1], (tuple, list))
            and len(step[1]) > 0
            and all(isinstance(k, str) and k for k in step[1])
        )
    if kind == "type":
        return len(step) == 2 and isinstance(step[1], str)
    return False
