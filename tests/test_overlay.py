"""Pure parts of the command toast (no display needed)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import overlay  # noqa: E402
import settings  # noqa: E402
from ui import icons  # noqa: E402

AREA = (0, 40, 1920, 1040)       # e.g. a taskbar at the top
SIZE = (200, 60)
M = overlay.MARGIN


# ---------------- icons ----------------

@pytest.mark.parametrize("name, icon", [
    ("Next slide", "next"),
    ("Previous slide", "previous"),
    ("Go back", "previous"),
    ("First slide", "slide"),
    ("Last slide", "slide"),
    ("Go to beginning", "slide"),
    ("Go to slide 7", "slide"),
    ("Black screen", "window"),
    ("White screen", "window"),
    ("Resume", "play"),
    ("Start presentation", "play"),
    ("End presentation", "stop"),
    ("Open my demo", "check"),
    ("", "check"),
    (None, "check"),
])
def test_icon_for_command(name, icon):
    assert overlay.icon_for_command(name) == icon


def test_icon_for_failure_is_error():
    assert overlay.icon_for_command("Next slide", error=True) == "error"


def test_every_mapped_icon_exists():
    names = {icon for _, icon in overlay._ICON_RULES} | {"check", "error"}
    for name in names:
        assert icons.glyph(name), name


# ---------------- detail line ----------------

def test_toast_detail():
    assert overlay.toast_detail({"slide": 4, "total": 12}) == "Slide 4 of 12"
    assert overlay.toast_detail(None) == ""
    assert overlay.toast_detail({"slide": 0, "total": 12}) == ""
    assert overlay.toast_detail({"slide": "x"}) == ""


# ---------------- position ----------------

def test_positions_match_settings():
    assert overlay.POSITIONS == settings.OVERLAY_POSITIONS
    assert overlay.DEFAULT_POSITION == settings.Settings().overlay_position


@pytest.mark.parametrize("position, expected", [
    ("top-left", (M, 40 + M)),
    ("top-center", ((1920 - 200) // 2, 40 + M)),
    ("top-right", (1920 - M - 200, 40 + M)),
    ("bottom-left", (M, 1040 - M - 60)),
    ("bottom-center", ((1920 - 200) // 2, 1040 - M - 60)),
    ("bottom-right", (1920 - M - 200, 1040 - M - 60)),
])
def test_toast_origin_for_each_position(position, expected):
    assert overlay.toast_origin(position, AREA, SIZE) == expected


def test_toast_origin_on_a_secondary_monitor_left_of_primary():
    area = (-1920, 0, 0, 1040)
    assert overlay.toast_origin("top-right", area, SIZE) == (-M - 200, M)
    assert overlay.toast_origin("bottom-left", area, SIZE) == (
        -1920 + M, 1040 - M - 60)


def test_toast_origin_unknown_position_falls_back_to_top_right():
    assert overlay.toast_origin("middle", AREA, SIZE) == overlay.toast_origin(
        "top-right", AREA, SIZE)


def test_toast_origin_stays_inside_a_tiny_work_area():
    x, y = overlay.toast_origin("bottom-right", (0, 0, 150, 50), SIZE)
    assert (x, y) == (0, 0)


def test_slide_offset_moves_away_from_the_edge():
    d = overlay.SLIDE_DISTANCE
    assert 8 <= d <= 16
    for position in overlay.POSITIONS:
        dx, dy = overlay.slide_offset(position)
        assert dx == 0
        assert dy == (-d if position.startswith("top") else d)


# ---------------- animation ----------------

def test_animation_timing_constants():
    assert overlay.FRAME_MS <= 17                  # ~60 fps
    assert 120 <= overlay.FADE_IN_MS <= 180
    assert 1000 <= overlay.HOLD_MS <= 1500
    assert 160 <= overlay.FADE_OUT_MS <= 240
    assert overlay.frame_count(overlay.FADE_IN_MS) == 10
    assert overlay.frame_count(overlay.FADE_OUT_MS) == 13


def test_toast_frame_fade_in_slide_hold_fade_out():
    alpha, travel = overlay.toast_frame(0)
    assert alpha == 0.0 and travel == 1.0

    previous = -1.0
    for step in range(overlay.frame_count(overlay.FADE_IN_MS)):
        alpha, travel = overlay.toast_frame(step * overlay.FRAME_MS)
        assert alpha > previous and 0 <= travel <= 1
        previous = alpha

    hold = overlay.FADE_IN_MS + overlay.HOLD_MS / 2
    assert overlay.toast_frame(hold) == (overlay.MAX_ALPHA, 0.0)

    start_out = overlay.FADE_IN_MS + overlay.HOLD_MS
    middle = overlay.toast_frame(start_out + overlay.FADE_OUT_MS / 2)[0]
    assert 0 < middle < overlay.MAX_ALPHA
    assert overlay.toast_frame(overlay.TOTAL_MS) == (0.0, 0.0)
    assert overlay.toast_done(overlay.TOTAL_MS)
    assert not overlay.toast_done(overlay.TOTAL_MS - 1)


def test_toast_frame_without_slide_has_no_travel():
    assert overlay.toast_frame(30, slide=False)[1] == 0.0


def test_restart_while_fading_in_keeps_going():
    assert overlay.restart_elapsed(50) == 50


def test_restart_while_holding_restarts_the_hold():
    assert overlay.restart_elapsed(900) == overlay.FADE_IN_MS


@pytest.mark.parametrize("into_fade", [10, 60, 120, 190])
def test_restart_while_fading_out_keeps_the_opacity(into_fade):
    elapsed = overlay.FADE_IN_MS + overlay.HOLD_MS + into_fade
    before = overlay.toast_frame(elapsed)[0]
    restarted = overlay.restart_elapsed(elapsed)
    assert 0 <= restarted <= overlay.FADE_IN_MS
    after = overlay.toast_frame(restarted, slide=False)[0]
    assert after == pytest.approx(before, abs=1e-6)


def test_ease_curves():
    assert overlay.ease_out(0) == 0 and overlay.ease_out(1) == 1
    assert overlay.ease_in(0) == 0 and overlay.ease_in(1) == 1
    assert overlay.ease_out(0.5) > 0.5 > overlay.ease_in(0.5)
