import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import actions  # noqa: E402
import power_point_voice_controller as engine  # noqa: E402
import user_aliases  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("PPVC_DATA_DIR", str(tmp_path))
    user_aliases._cache = None
    yield
    user_aliases._cache = None


@pytest.fixture
def keys(monkeypatch):
    log = []
    monkeypatch.setattr(engine.pyautogui, "press", lambda k, *a, **kw: log.append(("press", k)))
    typer = lambda s, *a, **kw: log.append(("type", s))
    monkeypatch.setattr(engine.pyautogui, "typewrite", typer)
    monkeypatch.setattr(engine.pyautogui, "write", typer)
    monkeypatch.setattr(engine.pyautogui, "hotkey", lambda *k, **kw: log.append(("hotkey", k)))
    monkeypatch.setattr(engine, "is_powerpoint_foreground", lambda: True)
    monkeypatch.setattr(engine.powerpoint, "slideshow_running", lambda: False)
    monkeypatch.setattr(engine.powerpoint, "has_presentation", lambda: False)
    monkeypatch.setattr(engine, "COMMAND_COOLDOWN", 0)
    monkeypatch.setattr(engine, "black_screen_active", False)
    monkeypatch.setattr(engine, "white_screen_active", False)
    monkeypatch.setattr(engine, "_key_position", None)
    monkeypatch.setattr(engine, "_key_history", [])
    monkeypatch.setattr(engine, "on_command", None)
    monkeypatch.setattr(engine, "on_unmatched", None)
    engine.recognition_enabled.set()
    return log


def steps_of(text):
    match = engine.match_command(text)
    return match and match[1]


# ---------- slide numbers ----------

@pytest.mark.parametrize(
    "text, number",
    [
        ("go to slide five", 5),
        ("slide five", 5),
        ("go to the slide ten", 10),
        ("slide twelve", 12),
        ("slide twenty", 20),
        ("slide twenty one", 21),
        ("slide twenty-one", 21),
        ("slide ninety nine", 99),
        ("slide one hundred", 100),
        ("slide a hundred", 100),
        ("slide one hundred and five", 105),
        ("slide one hundred twenty three", 123),
        ("slide nine hundred ninety nine", 999),
        ("slide 7", 7),
        ("go to slide 42", 42),
        ("slides three", 3),
        ("slide to", 2),
        ("slide too", 2),
        ("slide for", 4),
        ("slide won", 1),
        ("slide ate", 8),
        ("go to slide twenty for", 24),
        ("slide five please", 5),
    ],
)
def test_slide_number(text, number):
    name, steps = engine.match_command(text)
    assert name == f"Go to slide {number}"
    assert steps == (("action", "goto", number),)


@pytest.mark.parametrize(
    "text",
    [
        "slide zero",
        "slide 0",
        "slide 1000",
        "slide one thousand",
        "slide twenty twenty",
        "slide five six",
        "slide",
        "go to slide",
        "i like slide five",
        "slide five is good",
        "life five",
        "go to the store five",
        "hundred",
    ],
)
def test_slide_number_rejected(text):
    assert engine.match_command(text) is None


def test_action_steps():
    assert steps_of("first slide") == (("action", "first", None),)
    assert steps_of("last slide") == (("action", "last", None),)
    assert steps_of("go to the beginning") == (("action", "first", None),)
    assert steps_of("start presentation") == (("action", "start", None),)
    assert steps_of("next slide") == (("action", "next", None),)
    assert steps_of("previous slide") == (("action", "previous", None),)
    assert steps_of("end presentation") == (("action", "end", None),)
    assert steps_of("black screen") == (("action", "black", None),)
    assert steps_of("white screen") == (("action", "white", None),)
    assert steps_of("resume") == (("action", "resume", None),)
    assert steps_of("go back") == (("action", "back", None),)


def test_all_builtin_steps_are_valid():
    for _phrase, _name, steps in engine.COMMANDS:
        assert steps and all(actions.is_valid_step(s) for s in steps)


# ---------- execution, black screen ----------

def test_execute_slide_number(keys):
    engine.execute_command("go to slide twenty one")
    assert keys == [("type", "21"), ("press", "enter")]


def test_resume_ignored_unless_black(keys):
    engine.execute_command("resume")
    assert keys == []

    engine.execute_command("black screen")
    engine.execute_command("resume")
    assert keys == [("press", "b"), ("press", "b")]
    assert engine.black_screen_active is False

    engine.execute_command("resume")
    assert keys == [("press", "b"), ("press", "b")]


def test_black_twice_does_not_toggle_back(keys):
    engine.execute_command("black screen")
    engine.execute_command("black screen")
    assert keys == [("press", "b")]


def test_other_command_clears_black_state(keys):
    engine.execute_command("black screen")
    engine.execute_command("next slide")
    assert engine.black_screen_active is False
    engine.execute_command("resume")
    assert keys == [("press", "b"), ("press", "right")]


def test_gating_and_cooldown(keys, monkeypatch):
    monkeypatch.setattr(engine, "is_powerpoint_foreground", lambda: False)
    engine.execute_command("next slide")
    assert keys == []

    monkeypatch.setattr(engine, "is_powerpoint_foreground", lambda: True)
    monkeypatch.setattr(engine, "COMMAND_COOLDOWN", 1000)
    monkeypatch.setattr(engine, "last_command_time", 0.0)
    monkeypatch.setattr(engine.time, "monotonic", lambda: 5000.0)
    engine.execute_command("next slide")
    monkeypatch.setattr(engine.time, "monotonic", lambda: 5001.0)
    engine.execute_command("next slide")
    assert keys == [("press", "right")]


def test_disabled_recognition_does_nothing(keys):
    engine.recognition_enabled.clear()
    try:
        engine.execute_command("next slide")
    finally:
        engine.recognition_enabled.set()
    assert keys == []


# ---------- hooks ----------

def test_on_command_and_on_unmatched(keys, monkeypatch):
    got, done = [], threading.Event()

    def hook(kind):
        def inner(value):
            got.append((kind, value))
            done.set()
        return inner

    monkeypatch.setattr(engine, "on_command", hook("cmd"))
    monkeypatch.setattr(engine, "on_unmatched", hook("unmatched"))

    engine.execute_command("next slide")
    assert done.wait(2)
    done.clear()
    engine.execute_command("hello there world")
    assert done.wait(2)
    assert got == [("cmd", "Next slide"), ("unmatched", "hello there world")]


def test_faulty_hook_does_not_break(keys, monkeypatch):
    done = threading.Event()

    def bad(_):
        done.set()
        raise RuntimeError("boom")

    monkeypatch.setattr(engine, "on_command", bad)
    engine.execute_command("next slide")
    assert done.wait(2)
    assert keys == [("press", "right")]


def test_unmatched_not_called_when_disabled_or_alias_hit(keys, monkeypatch):
    calls = []
    monkeypatch.setattr(engine, "on_unmatched", calls.append)
    user_aliases.add_alias("nex fright", "next slide")

    engine.execute_command("nex fright")
    engine.recognition_enabled.clear()
    try:
        engine.execute_command("random words")
    finally:
        engine.recognition_enabled.set()

    threading.Event().wait(0.2)
    assert calls == []
    assert keys == [("press", "right")]


# ---------- aliases ----------

def test_command_choices():
    choices = engine.command_choices()
    assert choices == [
        "next slide", "previous slide", "first slide", "last slide",
        "go to beginning", "black screen", "white screen", "resume",
        "go back", "start presentation", "end presentation",
    ]


def test_alias_lookup_and_match():
    assert engine.match_command("next fright") is None
    user_aliases.add_alias("Next Fright!", "next slide")
    assert user_aliases.all_aliases() == {"next fright": "next slide"}
    assert user_aliases.lookup("the next fright please") == "next slide"
    assert engine.match_command("next fright")[0] == "Next slide"
    assert engine.match_command("next fright now")[0] == "Next slide"
    # exact match on tokens: extra words do not trigger the alias
    assert engine.match_command("next fright is here") is None


def test_alias_for_single_word_and_other_commands():
    user_aliases.add_alias("blackout", "black screen")
    user_aliases.add_alias("carry on", "resume")
    assert engine.match_command("blackout")[0] == "Black screen"
    assert engine.match_command("carry on")[0] == "Resume"


def test_alias_rejects_unknown_target_and_empty():
    with pytest.raises(ValueError):
        user_aliases.add_alias("foo", "launch missiles")
    with pytest.raises(ValueError):
        user_aliases.add_alias("foo", "go to slide 5")
    with pytest.raises(ValueError):
        user_aliases.add_alias("", "next slide")
    assert user_aliases.all_aliases() == {}


def test_aliases_do_not_apply_to_slide_numbers():
    user_aliases.add_alias("slide five", "next slide")
    assert engine.match_command("slide five")[0] == "Next slide"  # explicit alias wins
    user_aliases.remove_alias("slide five")
    assert engine.match_command("slide five")[0] == "Go to slide 5"


def test_remove_alias_and_persistence(tmp_path):
    user_aliases.add_alias("next fright", "next slide")
    assert (tmp_path / "user_aliases.json").exists()
    user_aliases._cache = None
    assert user_aliases.lookup("next fright") == "next slide"
    assert user_aliases.remove_alias("next fright") is True
    assert user_aliases.remove_alias("next fright") is False
    assert user_aliases.lookup("next fright") is None


def test_corrupt_and_missing_file(tmp_path):
    assert user_aliases.all_aliases() == {}
    (tmp_path / "user_aliases.json").write_text("{not json", encoding="utf-8")
    assert user_aliases.all_aliases() == {}
    assert user_aliases.lookup("anything") is None
    assert engine.match_command("next slide")[0] == "Next slide"
    user_aliases.add_alias("x y", "resume")
    assert user_aliases.all_aliases() == {"x y": "resume"}


def test_non_dict_json_tolerated(tmp_path):
    (tmp_path / "user_aliases.json").write_text('["a"]', encoding="utf-8")
    assert user_aliases.all_aliases() == {}


# ---------- white screen / resume (key fallback) ----------

def test_white_screen_and_resume(keys):
    engine.execute_command("white screen")
    engine.execute_command("white screen")  # no toggle back
    engine.execute_command("resume")
    engine.execute_command("resume")        # nothing to resume
    assert keys == [("press", "w"), ("press", "w")]


def test_black_then_white_switches(keys):
    engine.execute_command("black screen")
    engine.execute_command("white screen")
    assert engine.white_screen_active and not engine.black_screen_active
    engine.execute_command("resume")
    assert keys == [("press", "b"), ("press", "b"), ("press", "w"), ("press", "w")]


# ---------- go back (key fallback) ----------

def test_go_back_with_keys(keys):
    engine.execute_command("go back")          # nothing known yet
    engine.execute_command("start presentation")
    engine.execute_command("slide five")
    engine.execute_command("next slide")       # now on 6
    engine.execute_command("last slide")       # jumped from 6
    engine.execute_command("go back")
    engine.execute_command("go back")          # back to 1 (from 5)
    engine.execute_command("go back")          # history empty
    assert keys == [
        ("press", "f5"),
        ("type", "5"), ("press", "enter"),
        ("press", "right"),
        ("press", "end"),
        ("type", "6"), ("press", "enter"),
        ("type", "1"), ("press", "enter"),
    ]


# ---------- executor routing ----------

@pytest.fixture
def com(monkeypatch, keys):
    calls = Calls()
    names = ["next_slide", "previous_slide", "first_slide", "last_slide",
             "black", "white", "back", "start", "end"]
    for name in names:
        monkeypatch.setattr(engine.powerpoint, name,
                            lambda n=name: calls.append(n) or True)
    monkeypatch.setattr(engine.powerpoint, "goto_slide",
                        lambda n: calls.append(("goto_slide", n)) or True)
    resumed = {"ok": False}
    monkeypatch.setattr(engine.powerpoint, "resume",
                        lambda: calls.append("resume") or resumed["ok"])
    monkeypatch.setattr(engine.powerpoint, "slideshow_running", lambda: True)
    calls.resumed = resumed
    return calls


class Calls(list):
    pass


def test_com_used_when_slideshow_running(com, keys):
    for text in ["next slide", "previous slide", "first slide", "last slide",
                 "slide seven", "black screen",
                 "white screen", "go back", "end presentation"]:
        engine.execute_command(text)
    assert com == [
        "next_slide", "previous_slide", "first_slide", "last_slide",
        ("goto_slide", 7), "black", "white",
        "back", "end",
    ]
    assert keys == []


def test_com_works_without_foreground(com, keys, monkeypatch):
    monkeypatch.setattr(engine, "is_powerpoint_foreground", lambda: False)
    engine.execute_command("next slide")
    assert com == ["next_slide"]
    assert keys == []


def test_com_failure_fires_no_hook(com, keys, monkeypatch):
    fired = []
    monkeypatch.setattr(engine, "_fire_hook", lambda hook, arg: fired.append(arg))
    engine.execute_command("resume")  # not blanked: resume() returns False
    assert fired == []
    engine.execute_command("next slide")
    assert fired == ["Next slide"]


def test_com_resume(com, keys):
    com.resumed["ok"] = True
    engine.execute_command("resume")
    assert com == ["resume"]
    assert keys == []


def test_start_uses_com_when_presentation_open(keys, monkeypatch):
    started = []
    monkeypatch.setattr(engine.powerpoint, "has_presentation", lambda: True)
    monkeypatch.setattr(engine.powerpoint, "start", lambda: started.append(1) or True)
    monkeypatch.setattr(engine, "is_powerpoint_foreground", lambda: False)
    engine.execute_command("start presentation")
    assert started == [1]
    assert keys == []


def test_start_falls_back_to_f5(keys):
    engine.execute_command("start presentation")
    assert keys == [("press", "f5")]


def test_nothing_when_other_app_in_front(keys, monkeypatch):
    monkeypatch.setattr(engine, "is_powerpoint_foreground", lambda: False)
    for text in ["next slide", "black screen", "slide three", "start presentation"]:
        engine.execute_command(text)
    assert engine.execute_steps((("press", "x"), ("hotkey", ("ctrl", "s")), ("type", "hi"))) is False
    assert keys == []


def test_execute_steps_raw_keys(keys):
    done = engine.execute_steps((
        ("press", "x"), ("hotkey", ("ctrl", "s")), ("type", "hi"),
        ("bogus",), ("action", "next", None),
    ))
    assert done is True
    assert keys == [("press", "x"), ("hotkey", ("ctrl", "s")), ("type", "hi"),
                    ("press", "right")]


def test_raw_keys_need_foreground_even_with_slideshow(com, keys, monkeypatch):
    monkeypatch.setattr(engine, "is_powerpoint_foreground", lambda: False)
    assert engine.execute_steps((("press", "x"), ("action", "next", None))) is True
    assert keys == []
    assert com == ["next_slide"]


def test_is_powerpoint_foreground_delegates(monkeypatch):
    monkeypatch.setattr(engine.powerpoint, "is_powerpoint_foreground", lambda: True)
    assert engine.is_powerpoint_foreground() is True


# ---------- "go to the ... slide" phrasing of built-in commands ----------

@pytest.mark.parametrize(
    "text, name",
    [
        ("go to the last slide", "Last slide"),
        ("go to the first slide", "First slide"),
        ("go to the next slide", "Next slide"),
        ("go to slide five", "Go to slide 5"),
    ],
)
def test_go_to_builtin_slide_phrases(text, name):
    assert engine.match_command(text)[0] == name


@pytest.mark.parametrize(
    "text",
    ["go to the roadmap slide", "go to the pricing slide",
     "go to the quarterly results slide", "go to five slide",
     "go to the slide", "please go roadmap slide"],
)
def test_title_jumps_are_not_commands(text):
    assert engine.match_command(text) is None


def test_aliases_accept_new_commands():
    user_aliases.add_alias("white out", "white screen")
    user_aliases.add_alias("undo jump", "go back")
    assert engine.match_command("white out")[0] == "White screen"
    assert engine.match_command("undo jump")[0] == "Go back"


# ---------- register_matcher ----------

def test_register_matcher_order_and_validation():
    seen = []

    def custom(text):
        seen.append(text)
        if "save" in text:
            return "Save", [("hotkey", ["ctrl", "s"])]
        if "next" in text:
            return "Custom next", (("press", "pagedown"),)
        if "bad" in text:
            return "Bad", (("explode", 1),)
        if "empty" in text:
            return "Empty", ()
        if "junk" in text:
            return "junk"
        return None

    def broken(text):
        raise RuntimeError("boom")

    engine.register_matcher(broken)
    engine.register_matcher(custom)
    engine.register_matcher(custom)  # registered once
    try:
        assert engine.match_command("save it") == ("Save", (("hotkey", ("ctrl", "s")),))
        # extra matchers come before built-in commands
        assert engine.match_command("next slide") == ("Custom next", (("press", "pagedown"),))
        # invalid results are ignored, built-ins still apply
        assert engine.match_command("bad") is None
        assert engine.match_command("empty") is None
        assert engine.match_command("junk") is None
        # user aliases come first
        user_aliases.add_alias("next please now", "previous slide")
        assert engine.match_command("next please now")[0] == "Previous slide"
        assert seen.count("save it") == 1
    finally:
        engine.unregister_matcher(custom)
        engine.unregister_matcher(broken)

    assert engine.match_command("next slide")[0] == "Next slide"
    assert engine.match_command("save it") is None


def test_matcher_result_executes(keys):
    matcher = lambda text: ("Save", (("hotkey", ("ctrl", "s")),)) if text == "save" else None  # noqa: E731
    engine.register_matcher(matcher)
    try:
        engine.execute_command("save")
    finally:
        engine.unregister_matcher(matcher)
    assert keys == [("hotkey", ("ctrl", "s"))]


# ---------- editing view: PowerPoint reachable, no slideshow ----------

@pytest.fixture
def editing(monkeypatch, keys):
    calls = []
    monkeypatch.setattr(engine.powerpoint, "has_presentation", lambda: True)
    monkeypatch.setattr(
        engine.powerpoint, "edit_navigate",
        lambda name, arg=None: calls.append((name, arg)) or 3,
    )
    return calls


def test_editing_view_navigates_through_com_not_keys(editing, keys):
    for text in ["go to slide three", "next slide", "previous slide",
                 "first slide", "last slide"]:
        engine.execute_command(text)
    assert editing == [("goto", 3), ("next", None), ("previous", None),
                       ("first", None), ("last", None)]
    assert keys == []  # never "3" + Enter into the editing window


def test_editing_view_ignores_slideshow_only_actions(editing, keys, monkeypatch):
    fired = []
    monkeypatch.setattr(engine, "_fire_hook", lambda hook, arg: fired.append(arg))
    for text in ["black screen", "white screen", "end presentation"]:
        engine.execute_command(text)
    assert keys == [] and editing == [] and fired == []


def test_editing_view_failure_is_not_reported_as_done(monkeypatch, keys):
    monkeypatch.setattr(engine.powerpoint, "has_presentation", lambda: True)
    monkeypatch.setattr(engine.powerpoint, "edit_navigate", lambda name, arg=None: False)
    fired = []
    monkeypatch.setattr(engine, "_fire_hook", lambda hook, arg: fired.append(arg))
    engine.execute_command("go to slide nine")
    assert fired == [] and keys == []


def test_route_is_logged(editing, capsys):
    engine.execute_command("go to slide three")
    assert "[CONTROL] goto 3 via editing view (COM): ok" in capsys.readouterr().out
