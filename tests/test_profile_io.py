import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import command_map  # noqa: E402
import profile_io  # noqa: E402
import settings  # noqa: E402
import user_aliases  # noqa: E402

KNOWN_TARGETS = {"next slide", "previous slide", "black screen", "resume"}


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("PPVC_DATA_DIR", str(home))
    monkeypatch.setattr(user_aliases, "_target_validator", lambda phrase: phrase in KNOWN_TARGETS)
    user_aliases._cache = None
    command_map._cache = None
    yield home
    user_aliases._cache = None
    command_map._cache = None


def use_data_dir(monkeypatch, path):
    monkeypatch.setenv("PPVC_DATA_DIR", str(path))
    user_aliases._cache = None
    command_map._cache = None


def populate():
    settings.save(settings.Settings(
        last_device_name="USB Mic", last_device_hostapi="WASAPI",
        theme="dark", sound_enabled=False,
    ))
    user_aliases.add_alias("next fright", "next slide")
    user_aliases.add_alias("blackout", "black screen")
    command_map.add_command("save file", [("hotkey", ("ctrl", "s"))], name="Save")
    command_map.add_command("agenda", [("action", "goto", 2)])


def write_profile(path, **overrides):
    profile = {
        "format": "ppvc-profile", "version": 1, "app_version": "x",
        "exported_at": "2026-01-01T00:00:00+00:00",
        "settings": {}, "aliases": {}, "commands": [],
    }
    profile.update(overrides)
    path.write_text(json.dumps(profile), encoding="utf-8")
    return path


def test_export_contents(tmp_path):
    populate()
    out = profile_io.export_profile(tmp_path / "mine.ppvc.json")
    assert out == tmp_path / "mine.ppvc.json"
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["format"] == "ppvc-profile"
    assert data["version"] == 1
    assert isinstance(data["app_version"], str)
    assert "T" in data["exported_at"]
    assert "last_device_name" not in data["settings"]
    assert "last_device_hostapi" not in data["settings"]
    assert data["settings"]["theme"] == "dark"
    assert data["aliases"] == {"next fright": "next slide", "blackout": "black screen"}
    assert {c["phrase"] for c in data["commands"]} == {"save file", "agenda"}
    assert not list(tmp_path.glob("*.tmp"))


def test_export_with_device(tmp_path):
    populate()
    data = json.loads(profile_io.export_profile(tmp_path / "p.ppvc.json", include_device=True).read_text("utf-8"))
    assert data["settings"]["last_device_name"] == "USB Mic"
    assert data["settings"]["last_device_hostapi"] == "WASAPI"


def test_round_trip_into_empty_data_dir(tmp_path, monkeypatch):
    populate()
    path = profile_io.export_profile(tmp_path / "p.ppvc.json")
    original_commands = command_map.all_commands()

    use_data_dir(monkeypatch, tmp_path / "other")
    summary = profile_io.import_profile(path)

    assert summary.aliases_added == 2
    assert summary.commands_added == 2
    assert summary.skipped == [] and summary.errors == []
    assert set(summary.settings_changed) == {"theme", "sound_enabled"}
    assert user_aliases.all_aliases() == {"next fright": "next slide", "blackout": "black screen"}
    assert command_map.all_commands() == original_commands
    assert command_map.match("save file") == ("Save", (("hotkey", ("ctrl", "s")),))
    s = settings.load()
    assert s.theme == "dark" and s.sound_enabled is False
    assert s.last_device_name == ""  # device not carried over
    assert "Aliases: 2 added" in summary.text()


def test_device_fields_only_imported_when_asked(tmp_path, monkeypatch):
    populate()
    path = profile_io.export_profile(tmp_path / "p.ppvc.json", include_device=True)
    use_data_dir(monkeypatch, tmp_path / "a")
    profile_io.import_profile(path)
    assert settings.load().last_device_name == ""
    use_data_dir(monkeypatch, tmp_path / "b")
    profile_io.import_profile(path, include_device=True)
    assert settings.load().last_device_name == "USB Mic"


def test_include_settings_false(tmp_path):
    path = write_profile(tmp_path / "p.ppvc.json", settings={"theme": "dark"})
    summary = profile_io.import_profile(path, include_settings=False)
    assert summary.settings_changed == []
    assert settings.load().theme == "system"


def test_merge_keeps_existing_and_replaces_same_phrase(tmp_path):
    populate()
    path = write_profile(
        tmp_path / "p.ppvc.json",
        aliases={"next fright": "previous slide", "blackout": "black screen", "carry on": "resume"},
        commands=[
            {"phrase": "save file", "name": "Save", "steps": [["hotkey", ["ctrl", "shift", "s"]]]},
            {"phrase": "notes", "steps": [["press", "f5"]]},
        ],
    )
    summary = profile_io.import_profile(path, mode="merge")
    assert (summary.aliases_added, summary.aliases_replaced, summary.aliases_unchanged) == (1, 1, 1)
    assert (summary.commands_added, summary.commands_replaced, summary.commands_removed) == (1, 1, 0)
    assert user_aliases.lookup("next fright") == "previous slide"
    assert set(command_map.phrases()) == {"save file", "agenda", "notes"}
    assert command_map.match("save file")[1] == (("hotkey", ("ctrl", "shift", "s")),)


def test_replace_removes_entries_not_in_profile(tmp_path):
    populate()
    path = write_profile(
        tmp_path / "p.ppvc.json",
        aliases={"carry on": "resume"},
        commands=[{"phrase": "notes", "steps": [["press", "f5"]]}],
    )
    summary = profile_io.import_profile(path, mode="replace")
    assert summary.aliases_removed == 2 and summary.commands_removed == 2
    assert user_aliases.all_aliases() == {"carry on": "resume"}
    assert command_map.phrases() == ["notes"]


def test_invalid_entries_skipped_and_reported(tmp_path):
    path = write_profile(
        tmp_path / "p.ppvc.json",
        settings={"theme": "purple", "auto_start": False, "bogus": 1},
        aliases={"foo": "launch missiles", "": "next slide", "nums": 5, "fine": "next slide"},
        commands=[
            {"phrase": "good", "steps": [["press", "right"]]},
            {"phrase": "bad", "steps": [["fly", "away"]]},
            {"phrase": "empty", "steps": []},
            {"phrase": "42", "steps": [["press", "right"]]},
            "junk",
        ],
    )
    summary = profile_io.import_profile(path)
    assert summary.aliases_added == 1
    assert summary.commands_added == 1
    assert summary.settings_changed == ["auto_start"]
    assert len(summary.skipped) == 3 + 4 + 2
    assert any("launch missiles" in message for message in summary.skipped)
    assert any("'bad'" in message for message in summary.skipped)
    assert user_aliases.all_aliases() == {"fine": "next slide"}
    assert command_map.phrases() == ["good"]
    assert settings.load().theme == "system"
    assert "Skipped 9 invalid entries" in summary.text()


def test_replace_keeps_existing_entry_when_profile_entry_invalid(tmp_path):
    populate()
    path = write_profile(
        tmp_path / "p.ppvc.json",
        aliases={"blackout": "launch missiles"},
        commands=[{"phrase": "agenda", "steps": [["fly"]]}],
    )
    profile_io.import_profile(path, mode="replace")
    assert user_aliases.all_aliases() == {"blackout": "black screen"}
    assert command_map.phrases() == ["agenda"]


def test_alias_targets_accepted_without_engine_validator(tmp_path, monkeypatch):
    monkeypatch.setattr(user_aliases, "_target_validator", None)
    path = write_profile(tmp_path / "p.ppvc.json", aliases={"foo": "launch missiles"})
    assert profile_io.import_profile(path).aliases_added == 1


def test_read_profile_strict_rejects_invalid_steps(tmp_path):
    path = write_profile(tmp_path / "p.ppvc.json", commands=[{"phrase": "bad", "steps": [["fly"]]}])
    with pytest.raises(profile_io.ProfileError, match="not valid"):
        profile_io.read_profile(path)
    assert profile_io.read_profile(path, strict=False)["commands"][0]["phrase"] == "bad"


def test_read_profile_fills_missing_sections(tmp_path):
    path = tmp_path / "p.ppvc.json"
    path.write_text(json.dumps({"format": "ppvc-profile", "version": 1}), encoding="utf-8")
    data = profile_io.read_profile(path)
    assert data["settings"] == {} and data["aliases"] == {} and data["commands"] == []


@pytest.mark.parametrize(
    "content, message",
    [
        ("{not json", "invalid JSON"),
        ("[1, 2]", "not a PowerPoint Voice Controller profile"),
        (json.dumps({"format": "other", "version": 1}), "not a PowerPoint Voice Controller profile"),
        (json.dumps({"format": "ppvc-profile", "version": 2}), "newer version"),
        (json.dumps({"format": "ppvc-profile", "version": "1"}), "invalid profile version"),
        (json.dumps({"format": "ppvc-profile", "version": 1, "commands": {}}), "commands section"),
        (json.dumps({"format": "ppvc-profile", "version": 1, "aliases": []}), "aliases section"),
        (json.dumps({"format": "ppvc-profile", "version": 1, "settings": 3}), "settings section"),
    ],
)
def test_bad_profiles(tmp_path, content, message):
    path = tmp_path / "p.ppvc.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(profile_io.ProfileError, match=message):
        profile_io.read_profile(path)
    with pytest.raises(profile_io.ProfileError):
        profile_io.import_profile(path)


def test_missing_file(tmp_path):
    with pytest.raises(profile_io.ProfileError, match="does not exist"):
        profile_io.read_profile(tmp_path / "nope.ppvc.json")


def test_bad_import_does_not_change_data(tmp_path):
    populate()
    path = tmp_path / "p.ppvc.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(profile_io.ProfileError):
        profile_io.import_profile(path, mode="replace")
    assert len(user_aliases.all_aliases()) == 2
    assert len(command_map.all_commands()) == 2


def test_unknown_mode(tmp_path):
    path = write_profile(tmp_path / "p.ppvc.json")
    with pytest.raises(ValueError):
        profile_io.import_profile(path, mode="overwrite")
