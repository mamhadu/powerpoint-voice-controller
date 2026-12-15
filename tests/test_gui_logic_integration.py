"""Tests for the gui_logic helpers behind the model download, slide readout,
custom commands and profile features."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import gui_logic as g  # noqa: E402

STATE = {"slide": 7, "total": 24, "title": "Roadmap", "next_title": "Pricing",
         "notes": "Mention Q3.\rThen pause.", "black": False, "white": False}


# ---------------- early results ----------------

@pytest.mark.parametrize("raw, expected", [
    ("next slide (early)", ("next slide", True)),
    ("  next slide (early)  ", ("next slide", True)),
    ("next slide", ("next slide", False)),
    ("early", ("early", False)),
    ("", ("", False)),
    (None, ("", False)),
])
def test_split_early(raw, expected):
    assert g.split_early(raw) == expected


# ---------------- slide state ----------------

def test_normalize_slide_state():
    state = g.normalize_slide_state(dict(STATE, slide="7", title=None))
    assert state["slide"] == 7 and state["title"] == ""
    for bad in (None, "x", {}, {"slide": 1}, {"slide": "a", "total": 3},
                {"slide": 1, "total": 0}):
        assert g.normalize_slide_state(bad) is None


def test_slide_position():
    assert g.slide_position(STATE) == "7/24"
    assert g.slide_position(None) == ""
    assert g.slide_position(dict(STATE, slide=0)) == ""   # not started yet
    assert g.slide_position(dict(STATE, slide=30)) == ""


def test_slide_readout():
    assert g.slide_readout(STATE) == "Slide 7/24 \u00b7 next: Pricing"
    assert g.slide_readout(None) == "No slideshow running"
    assert g.slide_readout(dict(STATE, next_title="")) == (
        "Slide 7/24 \u00b7 next: slide 8")
    assert g.slide_readout(dict(STATE, slide=24)) == (
        "Slide 24/24 \u00b7 last slide")
    assert g.slide_readout(dict(STATE, black=True)).endswith("black screen")
    assert g.slide_readout(dict(STATE, white=True)).endswith("white screen")


def test_slide_title_text():
    assert g.slide_title_text(STATE) == "Current: Roadmap"
    assert g.slide_title_text(dict(STATE, title="")) == ""
    assert g.slide_title_text(None) == ""


def test_notes_text():
    assert g.notes_text(STATE) == "Mention Q3.\nThen pause."
    assert "no speaker notes" in g.notes_text(dict(STATE, notes=""))
    assert "slideshow is running" in g.notes_text(None)


def test_flash_text():
    assert g.flash_text("Next slide", STATE) == "Next slide \u00b7 7/24"
    assert g.flash_text("End presentation", None) == "End presentation"
    assert g.flash_text("", STATE) == "7/24"


def test_tray_tooltip_with_slide_position():
    tip = g.tray_tooltip("App", "1.0", True, True, g.STATE_READY, STATE)
    assert tip == "App v1.0 - Listening - Slide 7/24"
    assert g.tray_tooltip("App", "1.0", False, True, g.STATE_NONE, None) == (
        "App v1.0 - Stopped")
    long_tip = g.tray_tooltip("A" * 300, "1", True, True, g.STATE_READY, STATE)
    assert len(long_tip) <= 127
    assert long_tip.endswith(" - Slide 7/24")


# ---------------- built-in command help ----------------

def test_builtin_commands_list_new_commands():
    phrases = " | ".join(p.lower() for p, _ in g.BUILTIN_COMMANDS)
    for expected in ("white screen", "go back", "resume",
                     "next slide", "start presentation"):
        assert expected in phrases
    assert "pricing" not in phrases


# ---------------- model download ----------------

def test_download_progress_text():
    assert g.download_progress_text(12_300_000, 41_000_000) == (
        "12.3 MB of 41.0 MB (30 %)")
    assert g.download_progress_text(5_000_000, 0) == "5.0 MB downloaded"
    assert g.download_progress_text(5_000_000, None) == "5.0 MB downloaded"


def test_download_fraction_is_clamped():
    assert g.download_fraction(50, 100) == 0.5
    assert g.download_fraction(150, 100) == 1.0
    assert g.download_fraction(10, 0) == 0.0
    assert g.download_fraction("x", 1) == 0.0


def test_format_and_approx_megabytes():
    assert g.format_megabytes(0) == "0.0 MB"
    assert g.format_megabytes(None) == "0.0 MB"
    assert g.approx_megabytes(41_000_000) == 40
    assert g.approx_megabytes(4_400_000) == 4


def test_model_texts_mention_what_users_need():
    intro = g.model_intro_text("vosk-model-x", 41_000_000)
    for part in ("vosk-model-x", "40 MB", "alphacephei.com", "SHA-256",
                 "once"):
        assert part in intro
    manual = g.manual_install_text("https://example.org/m.zip")
    assert "https://example.org/m.zip" in manual
    assert "am\\final.mdl" in manual


def test_progress_throttle():
    now = [0.0]
    throttle = g.ProgressThrottle(interval=0.1, clock=lambda: now[0])
    assert throttle.ready(0, 100)            # first report always
    now[0] = 0.05
    assert not throttle.ready(10, 100)
    now[0] = 0.2
    assert throttle.ready(20, 100)
    now[0] = 0.21
    assert throttle.ready(100, 100)          # finished always reported
    assert g.ProgressThrottle(clock=lambda: 0.0).ready(1, None)  # no total


# ---------------- profiles ----------------

EXT = ".ppvc.json"


@pytest.mark.parametrize("path, expected", [
    ("C:/x/mine", "C:/x/mine.ppvc.json"),
    ("C:/x/mine.ppvc.json", "C:/x/mine.ppvc.json"),
    ("C:/x/mine.PPVC.JSON", "C:/x/mine.PPVC.JSON"),
    ("C:/x/mine.json", "C:/x/mine.ppvc.json"),
    ("C:/x/mine.ppvc", "C:/x/mine.ppvc.json"),
    ("", ""),
])
def test_ensure_profile_extension(path, expected):
    assert g.ensure_profile_extension(path, EXT) == expected


def test_default_profile_filename():
    assert g.default_profile_filename(EXT).endswith(EXT)


def test_profile_preview_text():
    text = g.profile_preview_text(
        {"app_version": "1.2.3", "aliases": {"a": "b"},
         "commands": [{}, {}], "settings": {"theme": "dark"}},
        "p.ppvc.json",
    )
    assert "1 alias," in text
    assert "2 custom commands" in text
    assert "1 setting." in text
    assert "1.2.3" in text and "Merge" in text and "Replace" in text


def test_profile_has_device():
    assert g.profile_has_device({"settings": {"last_device_name": "Mic"}})
    assert not g.profile_has_device({"settings": {"last_device_name": ""}})
    assert not g.profile_has_device({"settings": {}})
    assert not g.profile_has_device({})
