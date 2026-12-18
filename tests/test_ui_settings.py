from pathlib import Path
from types import SimpleNamespace

import settings as settings_store
from ui import pages
from ui import settings_logic as logic
from ui.pages import onboarding

ROOT = Path(__file__).resolve().parent.parent

ENTRIES = [
    logic.SearchEntry("theme", "Appearance", "App theme",
                      "Light or dark colours.", ("dark mode",)),
    logic.SearchEntry("auto_start", "Startup and window",
                      "Start listening when the app opens",
                      "Reconnects to the last microphone."),
    logic.SearchEntry("sound_enabled", "Feedback", "Confirmation sound",
                      "Play a short sound.", ("beep", "chime")),
    logic.SearchEntry("overlay_position", "Feedback", "Toast position",
                      "Corner of the screen.", ("overlay",)),
]


# ------------------------------------------------------------ friendly names

def test_position_labels_are_friendly_and_cover_every_position():
    labels = logic.position_labels()
    assert labels[0] == "Top right"
    assert "Bottom center" in labels
    assert len(labels) == len(settings_store.OVERLAY_POSITIONS)
    assert len(set(labels)) == len(labels)


def test_position_key_round_trips():
    for key in settings_store.OVERLAY_POSITIONS:
        assert logic.position_key(logic.position_label(key)) == key
    assert logic.position_key("top-left") == "top-left"
    assert logic.position_key("Somewhere") == "top-right"


def test_theme_labels_round_trip():
    assert logic.theme_label("system") == "Use system setting"
    for key in settings_store.THEMES:
        assert logic.theme_key(logic.theme_label(key)) == key
    assert logic.theme_label("bogus") == "Use system setting"
    assert logic.theme_key("nope") == "system"


# ------------------------------------------------------------ search

def found(query):
    """Keys of the entries the search shows for QUERY, in order."""
    return [key for keys in logic.visible_groups(ENTRIES, query).values()
            for key in keys]


def test_empty_query_shows_everything():
    assert found("") == [e.key for e in ENTRIES]
    assert found("   ") == [e.key for e in ENTRIES]


def test_search_matches_title_description_keywords_and_group():
    assert found("theme") == ["theme"]
    assert found("MICROPHONE") == ["auto_start"]
    assert found("beep") == ["sound_enabled"]
    assert found("feedback") == [
        "sound_enabled", "overlay_position"]


def test_search_needs_every_word_and_ignores_punctuation():
    assert found("dark mode") == ["theme"]
    assert found("dark sound") == []
    assert found("sound!") == ["sound_enabled"]
    assert found("pos") == ["overlay_position"]


def test_visible_groups_hides_empty_groups_and_keeps_order():
    groups = logic.visible_groups(ENTRIES, "o")
    assert list(groups) == ["Appearance", "Startup and window", "Feedback"]
    groups = logic.visible_groups(ENTRIES, "toast")
    assert groups == {"Feedback": ["overlay_position"]}
    assert logic.visible_groups(ENTRIES, "zzz") == {}


# ------------------------------------------------------------ onboarding

def test_should_show_first_until_onboarding_done():
    app = SimpleNamespace(settings=settings_store.Settings())
    assert onboarding.should_show_first(app) is True
    app.settings.onboarding_done = True
    assert onboarding.should_show_first(app) is False


def test_onboarding_is_not_in_the_sidebar():
    assert "onboarding" not in [spec.key for spec in pages.nav_pages()]
    assert pages.get("onboarding") is not None


def test_step_helpers():
    assert logic.clamp_step(-1) == 0
    assert logic.clamp_step(9) == len(logic.ONBOARDING_STEPS) - 1
    assert logic.step_caption(0) == "Step 1 of 3"


def test_is_success_record():
    ok = SimpleNamespace(understood=True, command="Next slide")
    pending = SimpleNamespace(understood=False, command=None)
    assert logic.is_success_record(ok)
    assert not logic.is_success_record(pending)
    assert not logic.is_success_record(
        SimpleNamespace(understood=True, command=None))


def test_update_message():
    assert logic.update_message({"message": "Up to date."}) == "Up to date."
    assert logic.update_message({"message": "", "info": object()}) == \
        "An update is available."
    assert logic.update_message({"message": "", "info": None}) == \
        "You have the latest version."
    assert logic.update_message(None) == ""


def test_log_size_text():
    from ui import settings_logic

    assert settings_logic.log_size_text(0, True) == "On · Empty (at most 3 MB)"
    assert settings_logic.log_size_text(1, False).startswith("Off · 1 KB")
    assert settings_logic.log_size_text(250_400, True).startswith("On · 250 KB")
    assert settings_logic.log_size_text(2_345_678, True).startswith("On · 2.3 MB")


def test_diagnostics_log_setting_turns_logging_off_and_on(app):
    import app_log

    try:
        app.set_setting("diagnostics_log", True)
        assert app_log.is_active()
        app.set_setting("diagnostics_log", False)
        assert not app_log.is_active()
        assert app.settings.diagnostics_log is False
    finally:
        app_log.close()
