"""Pure helpers of the Home page (no Tk): texts and button behaviour.

Kept apart from ui/pages/home.py so they can be unit tested without a
display.
"""
import gui_logic

# What the primary button does.
ACTION_START = "start"          # app.start() (also opens the model dialog)
ACTION_TOGGLE_PAUSE = "pause"   # app.toggle_pause() (same as F8)
ACTION_NONE = "none"            # disabled (starting)

PAUSE_HINT = "F8"

STATE_TITLES = {
    gui_logic.APP_LISTENING: "Listening",
    gui_logic.APP_PAUSED: "Paused",
    gui_logic.APP_STARTING: "Starting...",
    gui_logic.APP_NO_DEVICE: "Waiting for the microphone",
    gui_logic.APP_NOT_READY: "Microphone not ready",
    gui_logic.APP_STOPPED: "Not listening",
    gui_logic.APP_MODEL_MISSING: "Speech model needed",
}

STATE_DESCRIPTIONS = {
    gui_logic.APP_LISTENING: "Say a command, for example \"next slide\".",
    gui_logic.APP_PAUSED: "Voice commands are paused. Press F8 to resume.",
    gui_logic.APP_STARTING: "Loading the speech recognition model...",
    gui_logic.APP_NO_DEVICE: "Connect or choose a microphone below.",
    gui_logic.APP_NOT_READY: "The microphone is not delivering audio yet.",
    gui_logic.APP_STOPPED: "Start listening to control your slideshow.",
    gui_logic.APP_MODEL_MISSING:
        "Download the offline speech model (one time) to start.",
}

RUNNING_STATES = (gui_logic.APP_LISTENING, gui_logic.APP_PAUSED,
                  gui_logic.APP_NO_DEVICE, gui_logic.APP_NOT_READY)


def state_title(state):
    """Short title of an App state ("Listening", "Paused", ...)."""
    return STATE_TITLES.get(state, gui_logic.app_state_text(state))


def state_description(state):
    """One-line explanation under the state title."""
    return STATE_DESCRIPTIONS.get(state, "")


def primary_button(state, voice_enabled=True):
    """Spec of the Start/Pause button for an App STATE.

    Returns a dict: text, icon, hint ("" for none), action (ACTION_*),
    enabled (bool) and show_stop (whether the secondary Stop is shown).
    """
    if state == gui_logic.APP_MODEL_MISSING:
        return dict(text="Download speech model", icon="download", hint="",
                    action=ACTION_START, enabled=True, show_stop=False)
    if state == gui_logic.APP_STARTING:
        return dict(text="Starting...", icon="mic", hint="",
                    action=ACTION_NONE, enabled=False, show_stop=False)
    if state in RUNNING_STATES:
        paused = (state == gui_logic.APP_PAUSED
                  or (state != gui_logic.APP_LISTENING and not voice_enabled))
        if paused:
            return dict(text="Resume", icon="play", hint=PAUSE_HINT,
                        action=ACTION_TOGGLE_PAUSE, enabled=True,
                        show_stop=True)
        return dict(text="Pause", icon="pause", hint=PAUSE_HINT,
                    action=ACTION_TOGGLE_PAUSE, enabled=True, show_stop=True)
    # stopped (and anything unknown)
    return dict(text="Start listening", icon="mic", hint="",
                action=ACTION_START, enabled=True, show_stop=False)


def relative_time(seconds):
    """"just now", "12 s ago", "3 min ago", "2 h ago", "3 d ago"."""
    try:
        seconds = float(seconds)
    except (TypeError, ValueError):
        return ""
    if seconds < 5:
        return "just now"
    if seconds < 60:
        return f"{int(seconds)} s ago"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    return f"{int(seconds // 86400)} d ago"


def command_time_text(command, now):
    """Relative time of a last-command dict ({"name", "time"}) or ""."""
    if not command or command.get("time") is None:
        return ""
    return relative_time(max(0.0, now - command["time"]))


def heard_text(text):
    """Caption with the last recognised text ("" when nothing heard)."""
    text = str(text or "").strip()
    return f"Heard “{text}”" if text else ""


def slide_heading(state):
    """"Slide 4 of 12" or "No slideshow running"."""
    state = gui_logic.normalize_slide_state(state)
    if state is None or not gui_logic.slide_position(state):
        return "No slideshow running"
    return f"Slide {state['slide']} of {state['total']}"


def slide_current_title(state):
    """Title of the current slide ("" when unknown or no slideshow)."""
    state = gui_logic.normalize_slide_state(state)
    if state is None or not gui_logic.slide_position(state):
        return ""
    return state["title"]


def slide_next_text(state):
    """"Next: Pricing", "Next: slide 5", "Last slide" or "" (no show)."""
    state = gui_logic.normalize_slide_state(state)
    if state is None or not gui_logic.slide_position(state):
        return ""
    if state["slide"] >= state["total"]:
        return "Last slide"
    if state["next_title"]:
        return f"Next: {state['next_title']}"
    return f"Next: slide {state['slide'] + 1}"


def slide_hint(state):
    """Caption shown when no slideshow is running ("" otherwise)."""
    state = gui_logic.normalize_slide_state(state)
    if state is None or not gui_logic.slide_position(state):
        return "Start a slideshow in PowerPoint (F5) to control it by voice."
    return ""


def screen_tag(state):
    """"Black screen", "White screen" or ""."""
    state = gui_logic.normalize_slide_state(state)
    if state is None:
        return ""
    if state["black"]:
        return "Black screen"
    if state["white"]:
        return "White screen"
    return ""


def device_icon(bluetooth):
    """Icon name for the selected microphone (headset for Bluetooth)."""
    return "headset" if bluetooth else "mic"


def device_warning(entry):
    """Warning text for a disconnected entry ("" when fine)."""
    if entry is not None and not getattr(entry, "connected", True):
        return ("This microphone is not connected. Plug it in or pick "
                "another one.")
    return ""


def next_wraplength(current, available, slack=32, minimum=120):
    """Wrap length for a label given the AVAILABLE width (pixels).

    Shrinks at once (no clipping) but only grows when the space grew by
    more than SLACK. The hysteresis breaks the feedback loop of a
    ScrollFrame whose scrollbar appears when the wrapped text gets taller
    (narrower) and disappears when it gets shorter (wider), which would
    otherwise re-layout forever at some window widths.
    """
    available = max(int(minimum), int(available))
    if not current or available < current or available > current + slack:
        return available
    return current
