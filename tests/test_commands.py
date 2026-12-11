import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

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
    monkeypatch.setattr(engine, "is_powerpoint_foreground", lambda: True)
    monkeypatch.setattr(engine, "COMMAND_COOLDOWN", 0)
    monkeypatch.setattr(engine, "black_screen_active", False)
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
    assert steps == (("type", str(number)), ("press", "enter"))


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


def test_key_actions():
    assert steps_of("first slide") == (("press", "home"),)
    assert steps_of("last slide") == (("press", "end"),)
    assert steps_of("go to the beginning") == (("press", "home"),)
    assert steps_of("start presentation") == (("press", "f5"),)
    assert steps_of("next slide") == (("press", "right"),)
    assert steps_of("end presentation") == (("press", "esc"),)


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
        "go to beginning", "black screen", "resume",
        "start presentation", "end presentation",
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
