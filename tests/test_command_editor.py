import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import actions  # noqa: E402
import command_editor as ce  # noqa: E402
import command_map  # noqa: E402


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("PPVC_DATA_DIR", str(tmp_path))
    command_map._cache = None
    yield tmp_path
    command_map._cache = None


# ---------------- actions ----------------

def test_action_choices_cover_every_action_once():
    names = [name for _label, name in ce.action_choices()]
    assert names == list(actions.ACTIONS)
    labels = [label for label, _name in ce.action_choices()]
    assert len(set(labels)) == len(labels)
    for label, name in ce.action_choices():
        assert ce.action_for_label(label) == name
    assert ce.action_for_label("nonsense") is None


def test_only_goto_actions_need_an_argument():
    assert ce.action_needs_arg(actions.GOTO)
    assert ce.action_needs_arg(actions.GOTO_TITLE)
    assert not ce.action_needs_arg(actions.NEXT)
    assert not ce.action_needs_arg(None)


def test_build_simple_action_ignores_argument():
    assert ce.build_action_step(actions.WHITE, "x") == ("action", "white", None)
    assert ce.build_action_step(actions.BACK) == ("action", "back", None)


@pytest.mark.parametrize("text, number", [("5", 5), (" 12 ", 12), ("999", 999)])
def test_build_goto_step(text, number):
    assert ce.build_action_step(actions.GOTO, text) == ("action", "goto", number)


@pytest.mark.parametrize("text", ["", "five", "0", "-3", "1000", "2.5"])
def test_build_goto_step_rejects_bad_numbers(text):
    with pytest.raises(ValueError):
        ce.build_action_step(actions.GOTO, text)


def test_build_goto_title_step():
    step = ce.build_action_step(actions.GOTO_TITLE, "  Pricing ")
    assert step == ("action", "goto_title", "Pricing")
    with pytest.raises(ValueError):
        ce.build_action_step(actions.GOTO_TITLE, "   ")


def test_build_action_requires_known_action():
    with pytest.raises(ValueError):
        ce.build_action_step(None)
    with pytest.raises(ValueError):
        ce.build_action_step("explode")


# ---------------- keys and text ----------------

def test_build_key_step():
    assert ce.build_key_step("right") == ("press", "right")
    assert ce.build_key_step("Ctrl+S") == ("hotkey", ("ctrl", "s"))


def test_build_key_step_errors_have_messages():
    with pytest.raises(ValueError, match="Enter a key"):
        ce.build_key_step("  ")
    with pytest.raises(ValueError, match="Type text"):
        ce.build_key_step("type:hello")
    with pytest.raises(ValueError, match="Unknown key"):
        ce.build_key_step("ctrl+notakey")


def test_build_text_step_keeps_text_verbatim():
    assert ce.build_text_step(" Hello ") == ("type", " Hello ")
    with pytest.raises(ValueError):
        ce.build_text_step("   ")


# ---------------- step list editing ----------------

def test_move_step_up_down_and_clamped():
    steps = ["a", "b", "c"]
    assert ce.move_step(steps, 1, -1) == (["b", "a", "c"], 0)
    assert ce.move_step(steps, 1, 1) == (["a", "c", "b"], 2)
    assert ce.move_step(steps, 0, -1) == (["a", "b", "c"], 0)
    assert ce.move_step(steps, 2, 1) == (["a", "b", "c"], 2)
    assert ce.move_step(steps, 5, 1) == (["a", "b", "c"], 5)
    assert steps == ["a", "b", "c"]          # input untouched


def test_remove_step_selects_a_neighbour():
    assert ce.remove_step(["a", "b", "c"], 2) == (["a", "b"], 1)
    assert ce.remove_step(["a", "b", "c"], 0) == (["b", "c"], 0)
    assert ce.remove_step(["a"], 0) == ([], -1)
    assert ce.remove_step(["a"], 3) == (["a"], -1)


def test_freeze_step_turns_lists_into_tuples():
    assert ce.freeze_step(["hotkey", ["ctrl", "s"]]) == ("hotkey", ("ctrl", "s"))


def test_command_row_text():
    row = ce.command_row({
        "phrase": "save file", "name": "Save",
        "steps": [["hotkey", ["ctrl", "s"]], ["action", "next", None]],
    })
    assert row == '"save file"  (Save)  ->  Press Ctrl+S; Next slide'
    plain = ce.command_row({"phrase": "go", "name": "go",
                            "steps": [["press", "right"]]})
    assert plain == '"go"  ->  Press Right'


# ---------------- saving ----------------

SAVE = [("hotkey", ("ctrl", "s"))]


def test_save_new_command():
    entry = ce.save_command("Save File please", SAVE, "Save")
    assert entry["phrase"] == "save file"
    assert command_map.get("save file")["name"] == "Save"


def test_save_refuses_to_overwrite_another_command():
    ce.save_command("save file", SAVE)
    with pytest.raises(ValueError, match="already exists"):
        ce.save_command("save the file", [("press", "right")])
    assert command_map.get("save file")["steps"] == [["hotkey", ["ctrl", "s"]]]


def test_edit_keeps_phrase_and_updates_steps():
    ce.save_command("save file", SAVE)
    ce.save_command("save file", [("press", "f12")], original_phrase="save file")
    assert command_map.get("save file")["steps"] == [["press", "f12"]]
    assert len(command_map.all_commands()) == 1


def test_edit_with_new_phrase_renames():
    ce.save_command("save file", SAVE)
    ce.save_command("store file", SAVE, original_phrase="save file")
    assert [c["phrase"] for c in command_map.all_commands()] == ["store file"]


def test_edit_cannot_rename_onto_another_command():
    ce.save_command("save file", SAVE)
    ce.save_command("print file", [("hotkey", ("ctrl", "p"))])
    with pytest.raises(ValueError, match="already exists"):
        ce.save_command("print file", SAVE, original_phrase="save file")
    assert len(command_map.all_commands()) == 2


def test_save_validation_errors_come_from_command_map():
    with pytest.raises(ValueError, match="at least one step"):
        ce.save_command("save file", [])
    with pytest.raises(ValueError, match="empty"):
        ce.save_command("  ", SAVE)
    assert command_map.all_commands() == []


def test_failed_rename_keeps_the_original():
    ce.save_command("save file", SAVE)
    with pytest.raises(ValueError):
        ce.save_command("store file", [], original_phrase="save file")
    assert [c["phrase"] for c in command_map.all_commands()] == ["save file"]
