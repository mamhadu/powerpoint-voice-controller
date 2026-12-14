"""Display-free logic behind the custom command editor (Commands tab).

Builds and validates steps (actions.py format) from what the user typed,
reorders step lists and saves commands through command_map. No tkinter here,
so everything is unit-tested without a display.
"""
import actions
import command_map
from user_aliases import normalize

MAX_SLIDE_NUMBER = 999

ACTION_LABELS = {
    actions.NEXT: "Next slide",
    actions.PREVIOUS: "Previous slide",
    actions.FIRST: "First slide",
    actions.LAST: "Last slide",
    actions.GOTO: "Go to slide number...",
    actions.GOTO_TITLE: "Go to slide with title...",
    actions.BLACK: "Black screen",
    actions.WHITE: "White screen",
    actions.RESUME: "Resume (leave black/white screen)",
    actions.BACK: "Go back (to the slide you jumped from)",
    actions.START: "Start slideshow",
    actions.END: "End slideshow",
}

ARG_HINTS = {
    actions.GOTO: "slide number, e.g. 5",
    actions.GOTO_TITLE: "title words, e.g. pricing",
}


def action_choices():
    """[(label, action name)] in the order of actions.ACTIONS."""
    return [(ACTION_LABELS.get(name, name), name) for name in actions.ACTIONS]


def action_for_label(label):
    for text, name in action_choices():
        if text == label:
            return name
    return None


def action_needs_arg(name):
    return name in actions.ACTIONS_WITH_ARG


def build_action_step(name, arg_text=""):
    """Return ("action", NAME, ARG); raise ValueError with a user message."""
    if name not in actions.ACTIONS:
        raise ValueError("Choose an action first.")

    arg_text = str(arg_text or "").strip()

    if name == actions.GOTO:
        try:
            number = int(arg_text)
        except ValueError:
            raise ValueError("Enter the slide number (1 to 999).") from None
        if not 1 <= number <= MAX_SLIDE_NUMBER:
            raise ValueError("The slide number must be between 1 and 999.")
        return actions.action(name, number)

    if name == actions.GOTO_TITLE:
        if not arg_text:
            raise ValueError("Enter (part of) the slide title.")
        return actions.action(name, arg_text)

    return actions.action(name)


def build_key_step(text):
    """Parse "right", "ctrl+shift+s", ... into a press/hotkey step.

    Raises ValueError with command_map's message for unknown keys.
    """
    text = str(text or "").strip()
    if not text:
        raise ValueError("Enter a key such as right, f5 or ctrl+s.")
    if text.lower().startswith("type:"):
        raise ValueError("Use the 'Type text' field to type text.")
    return command_map.parse_keys(text)


def build_text_step(text):
    text = str(text or "")
    if not text.strip():
        raise ValueError("Enter the text to type.")
    return actions.type_text(text)


def freeze_step(step):
    """Step as nested tuples (lists from JSON become tuples)."""
    return tuple(tuple(part) if isinstance(part, list) else part for part in step)


def move_step(steps, index, delta):
    """Move steps[index] by DELTA; return (new_list, new_index)."""
    steps = list(steps)
    if not 0 <= index < len(steps):
        return steps, index
    target = max(0, min(len(steps) - 1, index + delta))
    item = steps.pop(index)
    steps.insert(target, item)
    return steps, target


def remove_step(steps, index):
    """Remove steps[index]; return (new_list, index to select or -1)."""
    steps = list(steps)
    if not 0 <= index < len(steps):
        return steps, -1
    del steps[index]
    if not steps:
        return steps, -1
    return steps, min(index, len(steps) - 1)


def describe_steps(steps):
    return "; ".join(command_map.describe_step(step) for step in steps)


def command_row(entry):
    """Listbox text for a stored command dict."""
    phrase = entry.get("phrase", "")
    name = entry.get("name") or phrase
    label = f'"{phrase}"'
    if name and name != phrase:
        label += f"  ({name})"
    return f"{label}  ->  {describe_steps(entry.get('steps') or [])}"


def save_command(phrase, steps, name="", original_phrase=None):
    """Validate and store a command; return the stored dict.

    ORIGINAL_PHRASE is the phrase of the command being edited (None when
    adding). Refuses to overwrite a different existing command and removes
    the old entry when an edited command's phrase changes. Raises ValueError
    (validation, message for the user) or OSError (file could not be saved).
    """
    phrase_n = normalize(phrase)
    original_n = normalize(original_phrase) if original_phrase else None

    if phrase_n and phrase_n != original_n and command_map.get(phrase_n):
        raise ValueError(
            f'A command for "{phrase_n}" already exists. Edit that one '
            "instead, or choose another phrase."
        )

    entry = command_map.add_command(
        phrase, [freeze_step(step) for step in steps], name=name or None
    )

    if original_n and original_n != entry["phrase"]:
        command_map.remove_command(original_n)

    return entry
