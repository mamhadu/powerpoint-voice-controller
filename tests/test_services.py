"""App services: devices, activity, commands (aliases), profiles."""
import json

import engine_events as ev
import gui_logic as g
import power_point_voice_controller as engine
import user_aliases
from ui.services import profiles as profiles_module

MIC = {"index": 3, "name": "USB Mic", "hostapi": "Windows WASAPI",
       "default_samplerate": 48000}


def fake_devices(monkeypatch, devices, default=None):
    monkeypatch.setattr(engine, "rescan_devices", lambda force=False: True)
    monkeypatch.setattr(engine, "get_all_input_devices", lambda: list(devices))
    monkeypatch.setattr(engine, "get_default_input_device", lambda: default)


def test_devices_refresh_lists_default_first(app, monkeypatch):
    fake_devices(monkeypatch, [MIC])
    seen = []
    app.subscribe("devices", seen.append)
    app.devices.refresh()
    labels = [entry.label for entry in app.devices.entries]
    assert labels[0].startswith("Windows default") and "USB Mic" in labels[1]
    assert app.devices.index == 0 and app.devices.selected_device is None
    assert seen == [app.devices.entries]


def test_devices_select_saves_the_choice(app, monkeypatch):
    fake_devices(monkeypatch, [MIC])
    app.devices.refresh()
    app.devices.select(1)
    assert app.devices.selected_device["name"] == "USB Mic"
    assert app.settings.last_device_name == "USB Mic"
    assert app.devices.selected_entry.connected


def test_unplugged_remembered_mic_is_absent(app, monkeypatch):
    fake_devices(monkeypatch, [MIC])
    app.devices.refresh()
    app.devices.select(1)
    fake_devices(monkeypatch, [])
    app.devices.refresh()
    assert app.devices.selected_is_absent()
    assert "not connected" in app.devices.selected_entry.label


def test_follow_settings_after_a_profile_import(app, monkeypatch):
    fake_devices(monkeypatch, [MIC])
    app.devices.refresh()
    app.settings.last_device_name = "USB Mic"
    app.settings.last_device_hostapi = "Windows WASAPI"
    assert app.devices.follow_settings()
    assert app.devices.selected_device["name"] == "USB Mic"
    assert not app.devices.follow_settings()          # unchanged now


def test_choose_for_engine_returns_the_chosen_device(app, monkeypatch):
    fake_devices(monkeypatch, [MIC])
    app.devices.refresh()
    monkeypatch.setattr(engine, "get_default_input_device", lambda: MIC)
    engine.stop_event.clear()
    assert app.devices.choose_for_engine() == MIC


def test_activity_clear_and_badge(app):
    seen = []
    app.subscribe("unrecognised", seen.append)
    app.activity.on_engine_event(ev.Heard("banana phone"), True)
    app.activity.on_engine_event(ev.Unmatched("banana phone"), True)
    assert app.activity.unrecognised_count == 1
    app.activity.mark_seen()
    assert app.activity.unrecognised_count == 0
    app.activity.clear()
    assert app.activity.records == [] and seen == [1, 0, 0]


def test_activity_log_lines_and_save(app, tmp_path):
    app.activity.add_log_line("[COMMAND] Next slide")
    app.activity.add_log_line("[ERROR] boom")
    assert [e.tag for e in app.activity.log_lines] == ["command", "error"]
    path = app.activity.save_log(tmp_path / "log.txt")
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0].endswith("  [COMMAND] Next slide") and len(lines) == 2
    app.activity.clear_log()
    assert not app.activity.log_lines


def test_alias_from_a_misheard_phrase(app):
    app.activity.misheard.add("banana phone")
    ok, message = app.commands.add_alias("banana phone", "next slide")
    assert ok and "next slide" in message
    assert user_aliases.lookup("banana phone") == "next slide"
    assert ("banana phone", 1) not in app.activity.misheard.items()
    assert app.commands.remove_alias("banana phone")[0]
    assert app.commands.add_alias("", "next slide") == (
        False, "Select a heard phrase first.")


def test_custom_command_remove_needs_confirmation(app):
    import command_map
    command_map.add_command("say hello", [("press", "h")], name="Hello")
    assert any(c["phrase"] == "say hello" for c in app.commands.custom())
    app.answers["yes"] = False
    assert app.commands.remove_command("say hello") == (False, "")
    app.answers["yes"] = True
    assert app.commands.remove_command("say hello")[0]
    assert app.commands.custom() == []


def test_profile_export(app, monkeypatch, tmp_path):
    target = tmp_path / "mine"
    monkeypatch.setattr(profiles_module.filedialog, "asksaveasfilename",
                        lambda **k: str(target))
    results = []
    app.subscribe("profile", results.append)
    ok, _message = app.profiles.export()
    assert ok and results[0]["ok"]
    saved = next(tmp_path.glob("mine*"))
    assert "aliases" in json.loads(saved.read_text(encoding="utf-8"))


def test_engine_events_reach_the_feed_through_the_app(app):
    app.on_engine_event(ev.Heard("next slide"))
    app.on_engine_event(ev.CommandRan("Next slide"))
    app._drain_ui_queue()
    assert [r.status for r in app.activity.records] == [g.ACTIVITY_MATCHED]
