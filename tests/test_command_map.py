import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import command_map  # noqa: E402
import vocabulary  # noqa: E402


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("PPVC_DATA_DIR", str(tmp_path))
    command_map._cache = None
    yield tmp_path
    command_map._cache = None


@pytest.fixture
def notifications():
    calls = []
    listener = lambda: calls.append(1)  # noqa: E731
    vocabulary.add_listener(listener)
    yield calls
    vocabulary.remove_listener(listener)


SAVE = [("hotkey", ("ctrl", "s"))]


def test_empty_when_missing():
    assert command_map.all_commands() == []
    assert command_map.get("save") is None
    assert command_map.match("save") is None
    assert command_map.phrases() == []


def test_add_get_match_and_normalisation(data_dir):
    entry = command_map.add_command("Save the File, please!", SAVE)
    assert entry == {"phrase": "save file", "name": "save file", "steps": [["hotkey", ["ctrl", "s"]]]}
    assert command_map.get("SAVE FILE") == entry
    assert command_map.match("please save the file") == ("save file", (("hotkey", ("ctrl", "s")),))
    assert command_map.match("save") is None
    assert command_map.match("") is None
    assert command_map.phrases() == ["save file"]
    assert (data_dir / "command_map.json").exists()
    assert not list(data_dir.glob("*.tmp"))


def test_name_and_multi_step():
    steps = [("action", "goto", 3), ("press", "b"), ("type", "hi")]
    command_map.add_command("agenda", steps, name="Show agenda")
    name, got = command_map.match("agenda")
    assert name == "Show agenda"
    assert got == (("action", "goto", 3), ("press", "b"), ("type", "hi"))


def test_replace_existing():
    command_map.add_command("save file", SAVE)
    command_map.add_command("the save file", [("press", "f12")], name="Save as")
    assert len(command_map.all_commands()) == 1
    assert command_map.match("save file") == ("Save as", (("press", "f12"),))


def test_remove():
    command_map.add_command("save file", SAVE)
    assert command_map.remove_command("Save File") is True
    assert command_map.remove_command("save file") is False
    assert command_map.all_commands() == []


@pytest.mark.parametrize(
    "phrase, steps",
    [
        ("", SAVE),
        ("the please", SAVE),
        ("5", SAVE),
        ("12 34", SAVE),
        ("save", []),
        ("save", None),
        ("save", "ctrl+s"),
        ("save", [("hotkey", ())]),
        ("save", [("action", "dance", None)]),
        ("save", [("press", "")]),
        ("save", [SAVE[0], ("bogus",)]),
    ],
)
def test_invalid_rejected(phrase, steps):
    with pytest.raises(ValueError):
        command_map.add_command(phrase, steps)
    assert command_map.all_commands() == []


def test_digits_allowed_with_words():
    command_map.add_command("chapter 2", SAVE)
    assert command_map.match("chapter 2") is not None


def test_corrupt_file_tolerated(data_dir):
    (data_dir / "command_map.json").write_text("{not json", encoding="utf-8")
    assert command_map.all_commands() == []
    command_map.add_command("save file", SAVE)
    assert command_map.phrases() == ["save file"]


def test_invalid_entries_in_file_ignored(data_dir):
    (data_dir / "command_map.json").write_text(
        json.dumps(
            [
                {"phrase": "good one", "steps": [["press", "right"]]},
                {"phrase": "bad steps", "steps": [["fly", "away"]]},
                {"phrase": "", "steps": [["press", "right"]]},
                "junk",
            ]
        ),
        encoding="utf-8",
    )
    assert command_map.phrases() == ["good one"]


def test_persisted_and_reloaded(data_dir):
    command_map.add_command("save file", SAVE, name="Säve")
    command_map._cache = None
    assert command_map.match("save file") == ("Säve", (("hotkey", ("ctrl", "s")),))
    assert "Säve" in (data_dir / "command_map.json").read_text(encoding="utf-8")


def test_vocabulary_notifications(notifications):
    command_map.add_command("save file", SAVE)
    assert len(notifications) == 1
    command_map.remove_command("save file")
    assert len(notifications) == 2
    command_map.remove_command("save file")  # nothing removed
    assert len(notifications) == 2
    with pytest.raises(ValueError):
        command_map.add_command("", SAVE)
    assert len(notifications) == 2


def test_register_with_fake_engine(notifications):
    class FakeEngine:
        def __init__(self):
            self.matchers = []

        def register_matcher(self, fn):
            self.matchers.append(fn)

    engine = FakeEngine()
    try:
        assert command_map.register(engine) is True
        assert engine.matchers == [command_map.match]
        assert notifications  # provider registration notifies
        command_map.add_command("Save File", SAVE)
        assert "save file" in vocabulary.extra_phrases()
        assert engine.matchers[0]("save file")[0] == "save file"
    finally:
        vocabulary.unregister_provider(command_map.phrases)


def test_register_without_matcher_support():
    try:
        assert command_map.register(object()) is False
        command_map.add_command("save file", SAVE)
        assert "save file" in vocabulary.extra_phrases()
    finally:
        vocabulary.unregister_provider(command_map.phrases)


@pytest.mark.parametrize(
    "text, step",
    [
        ("right", ("press", "right")),
        (" Right ", ("press", "right")),
        ("ctrl+shift+s", ("hotkey", ("ctrl", "shift", "s"))),
        ("Control + S", ("hotkey", ("ctrl", "s"))),
        ("ctrl++", ("hotkey", ("ctrl", "+"))),
        ("+", ("press", "+")),
        ("page down", ("press", "pagedown")),
        ("type:hello world", ("type", "hello world")),
        ("Type:Hi", ("type", "Hi")),
    ],
)
def test_parse_keys(text, step):
    assert command_map.parse_keys(text) == step


@pytest.mark.parametrize("text", ["", "   ", "type:", "notakey", "ctrl+notakey", "ctrl+"])
def test_parse_keys_invalid(text):
    with pytest.raises(ValueError):
        command_map.parse_keys(text)


def test_parse_keys_without_pyautogui(monkeypatch):
    monkeypatch.setitem(sys.modules, "pyautogui", None)  # import fails
    assert command_map.parse_keys("anything") == ("press", "anything")
    with pytest.raises(ValueError):
        command_map.parse_keys("ctrl+")


def test_parse_keys_steps_are_valid():
    import actions

    for text in ("right", "ctrl+s", "type:x"):
        assert actions.is_valid_step(command_map.parse_keys(text))


def test_format_keys_roundtrip():
    for text in ("right", "ctrl+shift+s", "type:hello"):
        assert command_map.format_keys(command_map.parse_keys(text)) == text
    with pytest.raises(ValueError):
        command_map.format_keys(("action", "next", None))


def test_describe_step():
    assert command_map.describe_step(("press", "right")) == "Press Right"
    assert command_map.describe_step(("hotkey", ("ctrl", "shift", "s"))) == "Press Ctrl+Shift+S"
    assert command_map.describe_step(["hotkey", ["ctrl", "s"]]) == "Press Ctrl+S"
    assert command_map.describe_step(("type", "hi")) == 'Type "hi"'
    assert command_map.describe_step(("action", "next", None)) == "Next slide"
    assert command_map.describe_step(("action", "goto", 4)) == "Go to slide 4"
    assert command_map.describe_step(("action", "goto_title", "Pricing")).startswith("Invalid step")
    assert command_map.describe_step(("bogus",)).startswith("Invalid step")
