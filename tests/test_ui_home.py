"""Pure logic of the Home page (ui.home_logic)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import gui_logic  # noqa: E402
from gui_logic import DeviceEntry  # noqa: E402
from ui import home_logic as logic  # noqa: E402


@pytest.mark.parametrize("seconds, text", [
    (0, "just now"), (4.9, "just now"), (5, "5 s ago"), (12.7, "12 s ago"),
    (59, "59 s ago"), (60, "1 min ago"), (125, "2 min ago"),
    (3600, "1 h ago"), (7300, "2 h ago"), (86400 * 3, "3 d ago"),
])
def test_relative_time(seconds, text):
    assert logic.relative_time(seconds) == text


def test_relative_time_bad_input():
    assert logic.relative_time(None) == ""
    assert logic.relative_time("x") == ""


def test_command_time_text():
    assert logic.command_time_text(None, 100) == ""
    assert logic.command_time_text({"name": "Next slide", "time": 88},
                                   100) == "12 s ago"
    # A clock going backwards never shows a negative age.
    assert logic.command_time_text({"name": "x", "time": 200},
                                   100) == "just now"


def test_heard_text():
    assert logic.heard_text("") == ""
    assert logic.heard_text(None) == ""
    assert logic.heard_text(" next slide ") == "Heard “next slide”"


@pytest.mark.parametrize("state, text, action, hint, stop", [
    (gui_logic.APP_STOPPED, "Start listening", logic.ACTION_START, "", False),
    (gui_logic.APP_MODEL_MISSING, "Download speech model",
     logic.ACTION_START, "", False),
    (gui_logic.APP_STARTING, "Starting...", logic.ACTION_NONE, "", False),
    (gui_logic.APP_LISTENING, "Pause", logic.ACTION_TOGGLE_PAUSE, "F8", True),
    (gui_logic.APP_PAUSED, "Resume", logic.ACTION_TOGGLE_PAUSE, "F8", True),
    (gui_logic.APP_NO_DEVICE, "Pause", logic.ACTION_TOGGLE_PAUSE, "F8", True),
    (gui_logic.APP_NOT_READY, "Pause", logic.ACTION_TOGGLE_PAUSE, "F8", True),
])
def test_primary_button(state, text, action, hint, stop):
    spec = logic.primary_button(state, voice_enabled=True)
    assert spec["text"] == text
    assert spec["action"] == action
    assert spec["hint"] == hint
    assert spec["show_stop"] is stop
    assert spec["enabled"] is (action != logic.ACTION_NONE)
    assert spec["icon"]


def test_primary_button_every_state_and_unknown():
    for state in gui_logic.APP_STATES:
        assert logic.primary_button(state)["text"]
        assert logic.state_title(state)
        assert logic.state_description(state)
    assert logic.primary_button("weird")["action"] == logic.ACTION_START


def test_primary_button_paused_while_waiting_for_device():
    spec = logic.primary_button(gui_logic.APP_NO_DEVICE, voice_enabled=False)
    assert spec["text"] == "Resume"
    # Listening always means voice is on.
    spec = logic.primary_button(gui_logic.APP_LISTENING, voice_enabled=False)
    assert spec["text"] == "Pause"


def test_state_titles():
    assert logic.state_title(gui_logic.APP_LISTENING) == "Listening"
    assert logic.state_title(gui_logic.APP_PAUSED) == "Paused"


SLIDE = {"slide": 4, "total": 12, "title": "Intro", "next_title": "Pricing",
         "notes": "", "black": False, "white": False}


def test_slide_readout_running():
    assert logic.slide_heading(SLIDE) == "Slide 4 of 12"
    assert logic.slide_current_title(SLIDE) == "Intro"
    assert logic.slide_next_text(SLIDE) == "Next: Pricing"
    assert logic.slide_hint(SLIDE) == ""
    assert logic.screen_tag(SLIDE) == ""


def test_slide_readout_next_without_title_and_last():
    state = dict(SLIDE, next_title="")
    assert logic.slide_next_text(state) == "Next: slide 5"
    state = dict(SLIDE, slide=12)
    assert logic.slide_next_text(state) == "Last slide"


def test_slide_readout_black_white():
    assert logic.screen_tag(dict(SLIDE, black=True)) == "Black screen"
    assert logic.screen_tag(dict(SLIDE, white=True)) == "White screen"


@pytest.mark.parametrize("state", [None, {}, {"slide": "x", "total": 3},
                                   {"slide": 0, "total": 5}])
def test_slide_readout_no_show(state):
    assert logic.slide_heading(state) == "No slideshow running"
    assert logic.slide_current_title(state) == ""
    assert logic.slide_next_text(state) == ""
    assert logic.slide_hint(state)


def test_device_helpers():
    assert logic.device_icon(True) == "headset"
    assert logic.device_icon(False) == "mic"
    assert logic.device_warning(None) == ""
    assert logic.device_warning(DeviceEntry("Mic", {"name": "Mic"}, True)) == ""
    assert "not connected" in logic.device_warning(
        DeviceEntry("Mic (not connected)", {"name": "Mic"}, False))


def test_next_wraplength_hysteresis():
    assert logic.next_wraplength(None, 400) == 400
    assert logic.next_wraplength(0, 50, minimum=120) == 120
    # Shrinks at once.
    assert logic.next_wraplength(400, 388) == 388
    # Does not grow back for a small gain (scrollbar toggling) ...
    assert logic.next_wraplength(388, 400, slack=32) == 388
    # ... but follows a real resize.
    assert logic.next_wraplength(388, 500, slack=32) == 500
