import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import gui_logic  # noqa: E402
import overlay  # noqa: E402


def test_overlay_style_never_activates_and_is_click_through():
    style = overlay.no_focus_ex_style(0)
    assert style & overlay.WS_EX_NOACTIVATE
    assert style & overlay.WS_EX_TOOLWINDOW
    assert style & overlay.WS_EX_TRANSPARENT
    assert style & overlay.WS_EX_LAYERED


def test_overlay_style_keeps_existing_flags():
    assert overlay.no_focus_ex_style(0x100) & 0x100


def test_overlay_style_constants_match_win32():
    assert overlay.WS_EX_NOACTIVATE == 0x08000000
    assert overlay.WS_EX_TOOLWINDOW == 0x80
    assert overlay.WS_EX_TRANSPARENT == 0x20


def test_tray_image_has_status_dot():
    pytest.importorskip("PIL")
    import tray

    base = tray.load_base_icon()
    grey = tray.make_tray_image(base, gui_logic.COLOR_GREY)
    green = tray.make_tray_image(base, gui_logic.COLOR_GREEN)
    assert grey.size == (64, 64) and green.size == (64, 64)
    # the dot sits in the bottom-right corner
    assert grey.getpixel((52, 52))[:3] == (0x9a, 0x9a, 0x9a)
    assert green.getpixel((52, 52))[:3] == (0x2f, 0xb3, 0x44)
