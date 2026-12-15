import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import gui_logic  # noqa: E402
import theme  # noqa: E402
from ui import tokens  # noqa: E402

HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
SURFACES = ("base", "card", "card_hover", "layer2", "nav_selected",
            "nav_hover")


def test_palettes_have_the_same_keys_and_valid_colours():
    light, dark = tokens.PALETTES["light"], tokens.PALETTES["dark"]
    assert set(light) == set(dark)
    for colors in (light, dark):
        assert all(HEX.match(value) for value in colors.values())
    for key in ("accent", "on_accent", "base", "layer1", "layer2", "card",
                "border", "text_primary", "text_secondary", "text_disabled",
                "listening", "paused", "idle", "error"):
        assert key in light


def test_palette_falls_back_to_light_and_returns_a_copy():
    assert tokens.palette("nonsense") == tokens.PALETTES["light"]
    copy = tokens.palette("dark")
    copy["accent"] = "#000000"
    assert tokens.PALETTES["dark"]["accent"] != "#000000"


@pytest.mark.parametrize("name", tokens.THEMES)
@pytest.mark.parametrize("text", ("text_primary", "text_secondary"))
@pytest.mark.parametrize("surface", SURFACES)
def test_body_text_contrast_is_at_least_4_5(name, text, surface):
    c = tokens.PALETTES[name]
    assert tokens.contrast_ratio(c[text], c[surface]) >= 4.5


@pytest.mark.parametrize("name", tokens.THEMES)
def test_accent_and_status_text_contrast(name):
    c = tokens.PALETTES[name]
    assert tokens.contrast_ratio(c["on_accent"], c["accent"]) >= 4.5
    assert tokens.contrast_ratio(c["caution_fg"], c["caution_bg"]) >= 4.5
    assert tokens.contrast_ratio(c["badge_fg"], c["badge_bg"]) >= 4.5
    assert tokens.contrast_ratio(c["toast_fg"], c["toast_bg"]) >= 4.5
    for key in ("accent_text", "error", "listening"):
        assert tokens.contrast_ratio(c[key], c["card"]) >= 4.5, key


def test_contrast_ratio_reference_values():
    assert tokens.contrast_ratio("#000000", "#FFFFFF") == pytest.approx(21.0)
    assert tokens.contrast_ratio("#777777", "#777777") == pytest.approx(1.0)


def test_mix():
    assert tokens.mix("#000000", "#FFFFFF", 0) == "#000000"
    assert tokens.mix("#000000", "#FFFFFF", 1) == "#FFFFFF"
    assert tokens.mix("#000000", "#FFFFFF", 0.5) == "#808080"


def test_spacing_scale_is_the_8pt_grid():
    assert tokens.SPACING == (4, 8, 12, 16, 24, 32)
    assert sorted(tokens.SPACE.values()) == list(tokens.SPACING)


def test_every_app_state_has_a_colour():
    for state in gui_logic.APP_STATES:
        assert state in tokens.STATE_COLOR_KEYS
        for name in tokens.THEMES:
            assert HEX.match(tokens.state_color(state, name))
    assert tokens.state_color("listening", "dark") == \
        tokens.PALETTES["dark"]["listening"]
    assert tokens.state_color("whatever") == tokens.PALETTES["light"]["idle"]


def test_tray_colours_come_from_the_tokens():
    assert gui_logic.COLOR_GREEN == tokens.STATUS_SOLID["listening"].lower()
    assert gui_logic.app_state_tray_color("paused") == \
        tokens.STATUS_SOLID["paused"].lower()
    assert gui_logic.app_state_tray_color("not_ready") == gui_logic.COLOR_RED


def test_font_spec_prefers_segoe_ui_variable():
    families = ["Segoe UI", "Segoe UI Semibold", "Segoe UI Variable Text",
                "Segoe UI Variable Text Semibold", "Segoe UI Variable Display",
                "Segoe UI Variable Display Semib"]
    assert tokens.font_spec("body", families) == (
        "Segoe UI Variable Text", -14, "normal")
    assert tokens.font_spec("body_strong", families) == (
        "Segoe UI Variable Text Semibold", -14, "normal")
    # Windows truncates long family names to 31 characters.
    assert tokens.font_spec("title", families) == (
        "Segoe UI Variable Display Semib", -28, "normal")


def test_font_spec_fallbacks_and_scaling():
    assert tokens.font_spec("title", ["Segoe UI"]) == ("Segoe UI", -28, "bold")
    assert tokens.font_spec("caption", [], scale=1.5) == (
        "Segoe UI", -18, "normal")
    assert tokens.font_spec("unknown-role", ["Segoe UI"])[1] == -14
    for role in tokens.TYPE_RAMP:
        family, size, weight = tokens.font_spec(role, ["Segoe UI"])
        assert size < 0 and weight in ("normal", "bold")


def test_legacy_dialog_palette_is_built_from_tokens():
    for name in tokens.THEMES:
        legacy = theme.palette(name)
        assert legacy["bg"] == tokens.PALETTES[name]["base"]
        assert legacy["select_bg"] == tokens.PALETTES[name]["accent"]
