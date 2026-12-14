import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import gui_logic  # noqa: E402
from ui import commands_logic as logic  # noqa: E402

BUILTINS = gui_logic.BUILTIN_COMMANDS

ENTRIES = [
    {"phrase": "save file", "name": "Save", "steps": [["hotkey", ["ctrl", "s"]]]},
    {"phrase": "jump ahead", "name": "jump ahead",
     "steps": [["action", "next", None], ["action", "next", None]]},
    {"phrase": "agenda", "name": "Agenda", "steps": [["action", "goto", 3]]},
]


# ---------------------------------------------------------------- search

def test_normalize_query_ignores_case_punctuation_and_quotes():
    assert logic.normalize_query('  "Next  SLIDE!" ') == ["next", "slide"]
    assert logic.normalize_query("") == []
    assert logic.normalize_query(None) == []


def test_matches_requires_every_word_as_substring():
    assert logic.matches("", "anything")
    assert logic.matches("sli", "Next slide")
    assert logic.matches("next black", "Next slide", "Black screen")
    assert not logic.matches("next white", "Next slide", "Black screen")
    assert logic.matches(["go", "slide"], "Go to slide five")


# ---------------------------------------------------------------- built-ins

def test_builtin_groups_cover_every_command_once_in_order():
    groups = logic.group_builtins(BUILTINS)
    names = [name for name, _rows in groups]
    assert names == [g for g in logic.GROUPS if g in names]
    flat = [row for _name, rows in groups for row in rows]
    assert sorted(flat) == sorted(BUILTINS)


def test_builtin_grouping_is_sensible():
    assert logic.builtin_group("Next slide (please)") == "Navigation"
    assert logic.builtin_group("Go to slide five / slide 21") == "Navigation"
    assert logic.builtin_group("Go back") == "Navigation"
    assert logic.builtin_group("Black screen / White screen") == "Screen"
    assert logic.builtin_group("Resume") == "Screen"
    assert logic.builtin_group("Start presentation") == "Slideshow"
    assert logic.builtin_group("End / Stop presentation") == "Slideshow"
    assert logic.builtin_group("Do a dance") == "Other"


def test_filter_builtins_searches_phrase_and_meaning():
    result = logic.filter_builtins(BUILTINS, "blank")
    assert [name for name, _ in result] == ["Screen"]
    result = logic.filter_builtins(BUILTINS, "exits")
    assert result == [("Slideshow", [("End / Stop presentation",
                                      "Exits the slideshow")])]
    assert logic.filter_builtins(BUILTINS, "zzz") == []
    assert logic.filter_builtins(BUILTINS, "") == logic.group_builtins(BUILTINS)


# ---------------------------------------------------------------- custom

def test_steps_text_is_readable():
    assert logic.steps_text(ENTRIES[1]["steps"]) == (
        "Next slide" + logic.STEP_SEPARATOR + "Next slide")
    assert logic.steps_text(ENTRIES[0]["steps"]) == "Press Ctrl+S"
    assert logic.steps_text([]) == ""


def test_command_name_only_when_different():
    assert logic.command_name(ENTRIES[0]) == "Save"
    assert logic.command_name(ENTRIES[1]) == ""
    assert logic.command_name({"phrase": "x"}) == ""


def test_filter_commands_by_phrase_name_and_steps():
    phrases = lambda q: [e["phrase"] for e in logic.filter_commands(ENTRIES, q)]  # noqa: E731
    assert phrases("") == ["save file", "jump ahead", "agenda"]
    assert phrases("save") == ["save file"]
    assert phrases("AGENDA") == ["agenda"]
    assert phrases("ctrl") == ["save file"]          # step text
    assert phrases("slide 3") == ["agenda"]          # "Go to slide 3"
    assert phrases("nothing here") == []


def test_overrides_builtin():
    builtin = logic.builtin_phrases(BUILTINS)
    assert "next slide" in builtin
    assert "white screen" in builtin
    assert "go to beginning" in builtin            # "the" is a filler word
    assert logic.overrides_builtin("Next slide", builtin)
    assert logic.overrides_builtin("go to the beginning", builtin)
    assert not logic.overrides_builtin("save file", builtin)
    assert not logic.overrides_builtin("", builtin)
    assert logic.overrides_builtin("stop presentation", set(),
                                   choices=["stop presentation"])


# ---------------------------------------------------------------- aliases

def test_filter_aliases_sorted_and_searched():
    aliases = {"nest slide": "next slide", "black": "black screen",
               "previous": "previous slide"}
    assert logic.filter_aliases(aliases, "") == sorted(aliases.items())
    assert logic.filter_aliases(aliases, "next") == [("nest slide",
                                                      "next slide")]
    assert logic.filter_aliases(aliases, "screen") == [("black",
                                                        "black screen")]


def test_summary():
    assert logic.summary(3, 3) == "3"
    assert logic.summary(3, 1) == "1 of 3"
