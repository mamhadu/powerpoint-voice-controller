import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import gui_logic  # noqa: E402
from gui_logic import ActivityRecord  # noqa: E402
from ui import activity_logic as al  # noqa: E402


def rec(id_, heard="next slide", status=gui_logic.ACTIVITY_PENDING,
        command=None, early=False, routes=(), paused=False, note=""):
    return ActivityRecord(id_, 1000.0 + id_, heard, early, command, status,
                          list(routes), note, paused)


def sample():
    return [
        rec(1, "next slide", gui_logic.ACTIVITY_MATCHED, "Next slide"),
        rec(2, "next flight", gui_logic.ACTIVITY_UNRECOGNISED),
        rec(3, "black screen", gui_logic.ACTIVITY_IGNORED, note="No action"),
        rec(4, "previous", gui_logic.ACTIVITY_MATCHED, "Previous slide"),
        rec(5, "go back please", gui_logic.ACTIVITY_PENDING),
    ]


# ---- chip ----

def test_chip_text_and_kind_per_status():
    assert al.chip(rec(1, status=gui_logic.ACTIVITY_MATCHED,
                       command="Next slide")) == ("Next slide", al.CHIP_MATCHED)
    assert al.chip(rec(1, status=gui_logic.ACTIVITY_MATCHED)) == (
        "Command", al.CHIP_MATCHED)
    assert al.chip(rec(1, status=gui_logic.ACTIVITY_UNRECOGNISED)) == (
        "Not understood", al.CHIP_UNRECOGNISED)
    assert al.chip(rec(1, status=gui_logic.ACTIVITY_IGNORED,
                       note="Voice paused", paused=True)) == (
        "No action", al.CHIP_IGNORED)
    assert al.chip(rec(1)) == ("…", al.CHIP_PENDING)


def test_notes_quotes_routes_and_early():
    paused = rec(1, status=gui_logic.ACTIVITY_IGNORED, paused=True,
                 note="Voice paused")
    assert al.note_text(paused) == "Voice paused"
    assert al.note_text(rec(2)) == ""
    assert al.heard_text(rec(1, "  next   slide ")) == "“next slide”"
    assert al.heard_text(rec(1, "")) == ""
    routed = rec(1, routes=["next via slideshow (COM): ok", "", "key: ok"])
    assert al.routes_caption(routed) == \
        "next via slideshow (COM): ok · key: ok"
    assert al.is_early(rec(1, early=True)) and not al.is_early(rec(1))


# ---- mapping ----

def test_can_map_and_mapped_target():
    unrec = rec(1, "Next Flight", gui_logic.ACTIVITY_UNRECOGNISED)
    assert al.can_map(unrec)
    assert not al.can_map(rec(2, "", gui_logic.ACTIVITY_UNRECOGNISED))
    assert not al.can_map(rec(3, status=gui_logic.ACTIVITY_MATCHED))
    aliases = {"next flight": "next slide"}
    assert al.mapped_target(unrec, aliases) == "next slide"
    assert al.mapped_target(unrec, {}) is None
    assert al.mapped_target(rec(4, "next flight"), aliases) is None


# ---- filter and search ----

def test_filters():
    records = sample()
    ids = lambda kind: [r.id for r in al.visible_records(records, kind)[0]]
    assert ids(al.FILTER_ALL) == [5, 4, 3, 2, 1]
    assert ids(al.FILTER_UNRECOGNISED) == [2]
    assert ids(al.FILTER_COMMANDS) == [4, 1]


def test_search_matches_heard_and_command_case_insensitively():
    records = sample()

    def ids(query, kind=al.FILTER_ALL):
        return [r.id for r in al.visible_records(records, kind, query)[0]]

    assert ids("NEXT") == [2, 1]
    assert ids("previous slide") == [4]          # command name
    assert ids("  go   back ") == [5]
    assert ids("") == [5, 4, 3, 2, 1]
    assert ids("next", al.FILTER_COMMANDS) == [1]
    assert ids("zebra") == []


def test_visible_records_cap_and_total():
    records = [rec(i) for i in range(1, 501)]
    shown, total = al.visible_records(records, limit=200)
    assert total == 500 and len(shown) == 200 and shown[0].id == 500
    shown, total = al.visible_records(records, limit=None)
    assert len(shown) == 500
    assert al.show_more_text(200, 500) == "Show 100 more (300 older)"
    assert al.show_more_text(450, 500) == "Show 50 more (50 older)"
    assert al.show_more_text(500, 500) == ""


# ---- incremental updates ----

def test_plan_update():
    assert al.plan_update([3, 2, 1], [3, 2, 1]) == ("same", [], [])
    assert al.plan_update([3, 2, 1], [4, 3, 2, 1]) == ("prepend", [4], [])
    # cap: the oldest row falls off
    assert al.plan_update([3, 2, 1], [5, 4, 3]) == ("prepend", [5, 4], [2, 1])
    assert al.plan_update([], [2, 1]) == ("prepend", [2, 1], [])
    # cleared
    assert al.plan_update([2, 1], []) == ("prepend", [], [2, 1])
    # a record left the filter in the middle, or an older one joined
    assert al.plan_update([3, 2, 1], [3, 1])[0] == "rebuild"
    assert al.plan_update([3, 1], [3, 2, 1])[0] == "rebuild"


def test_filter_choices_and_at_bottom():
    choices = ["next slide", "previous slide", "black screen", "first slide",
               "slide sorter"]
    assert al.filter_choices(choices, "") == choices
    assert al.filter_choices(choices, "SLIDE") == [
        "slide sorter", "next slide", "previous slide", "first slide"]
    assert al.filter_choices(choices, "sli pre") == ["previous slide"]
    assert al.filter_choices(choices, "zzz") == []
    assert al.at_bottom((0.2, 1.0))
    assert not al.at_bottom((0.1, 0.8))
    assert al.at_bottom(None)
