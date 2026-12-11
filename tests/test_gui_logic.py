import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import gui_logic as g  # noqa: E402


# ---------------- meter ----------------

def test_level_to_db_clamps_and_scales():
    assert g.level_to_db(1.0) == 0.0
    assert g.level_to_db(0.1) == pytest.approx(-20.0)
    assert g.level_to_db(0.0) == g.METER_FLOOR_DB
    assert g.level_to_db(1e-9) == g.METER_FLOOR_DB
    assert g.level_to_db(5.0) == 0.0
    assert g.level_to_db(None) == g.METER_FLOOR_DB
    assert g.level_to_db("x") == g.METER_FLOOR_DB


def test_fraction_quiet_speech_is_visible():
    # 1 % of full scale (-40 dB) would be invisible on a linear bar.
    assert g.level_to_fraction(0.01) == pytest.approx(1 / 3)
    assert g.level_to_fraction(1.0) == 1.0
    assert g.level_to_fraction(0.0) == 0.0


def test_fraction_is_zero_when_not_ready():
    assert g.level_to_fraction(0.8, ready=False) == 0.0
    assert g.meter_zone(0.8, ready=False) == "off"


def test_meter_zone_colours():
    assert g.meter_zone(0.01) == "ok"
    assert g.meter_zone(0.3) == "warn"      # about -10 dB
    assert g.meter_zone(0.9) == "hot"       # about -0.9 dB


def test_speech_zone_inside_scale():
    low, high = (g.db_to_fraction(d) for d in g.SPEECH_ZONE_DB)
    assert 0.0 < low < high < 1.0


# ---------------- remembered device ----------------

def dev(name, api="MME", index=0):
    return {"name": name, "hostapi": api, "index": index}


def test_remembered_device():
    assert g.remembered_device("", "") is None
    assert g.remembered_device("  ", "MME") is None
    assert g.remembered_device(None, None) is None
    assert g.remembered_device("Mic", "WASAPI") == {
        "name": "Mic", "hostapi": "WASAPI", "index": None}


def test_default_selected_when_nothing_remembered():
    entries, idx = g.build_device_entries(
        [dev("Mic")], dev("Mic"), None, "Default")
    assert idx == 0
    assert entries[0].label == "Default" and entries[0].device is None
    assert entries[1].label.endswith("[default]")


def test_remembered_device_connected_matches_case_insensitive():
    devices = [dev("Mic A", "MME", 1), dev("Mic B", "WASAPI", 2)]
    sel = g.remembered_device("mic b", "wasapi")
    entries, idx = g.build_device_entries(devices, None, sel, "Default")
    assert idx == 2
    assert entries[idx].connected and entries[idx].device["index"] == 2


def test_host_api_must_match():
    devices = [dev("Mic", "MME", 1)]
    sel = g.remembered_device("Mic", "WASAPI")
    entries, idx = g.build_device_entries(devices, None, sel, "Default")
    assert not entries[idx].connected
    assert entries[idx].label == "Mic (not connected)"


def test_absent_device_gets_not_connected_entry_and_is_selected():
    entries, idx = g.build_device_entries(
        [dev("Other")], None, g.remembered_device("Headset", "MME"), "Default")
    assert len(entries) == 3
    assert idx == 2
    assert entries[idx].label == "Headset (not connected)"
    assert entries[idx].connected is False
    assert entries[idx].device["name"] == "Headset"
    # never silently selects the other device
    assert entries[idx].device is not entries[1].device


def test_bluetooth_marker():
    entries, _ = g.build_device_entries(
        [dev("BT Headset")], None, None, "Default",
        is_bluetooth=lambda n: "BT" in n)
    assert "(Bluetooth)" in entries[1].label


# ---------------- mis-hear log ----------------

def test_misheard_newest_first_and_dedupe():
    log = g.MisheardLog()
    for text in ("next flight", "last site", "Next  Flight"):
        assert log.add(text)
    assert log.items() == [("next flight", 2), ("last site", 1)]


def test_misheard_ignores_empty_and_long():
    log = g.MisheardLog()
    assert not log.add("")
    assert not log.add("   ")
    assert not log.add(None)
    assert not log.add("one two three four five six seven eight nine")
    assert log.add("one two three four five six seven eight")
    assert len(log) == 1


def test_misheard_cap_drops_oldest():
    log = g.MisheardLog(max_entries=50)
    for i in range(60):
        log.add(f"phrase {i}")
    items = log.items()
    assert len(items) == 50
    assert items[0][0] == "phrase 59"
    assert items[-1][0] == "phrase 10"


def test_misheard_remove_and_clear():
    log = g.MisheardLog()
    log.add("a b")
    assert log.remove("A  B") is True
    assert log.remove("a b") is False
    log.add("c")
    log.clear()
    assert log.items() == []


# ---------------- tray / status ----------------

@pytest.mark.parametrize("running,state,color", [
    (False, g.STATE_READY, g.COLOR_GREY),
    (True, g.STATE_NONE, g.COLOR_GREY),
    (True, g.STATE_NOT_READY, g.COLOR_RED),
    (True, g.STATE_READY, g.COLOR_GREEN),
])
def test_tray_status_color(running, state, color):
    assert g.tray_status_color(running, state) == color
    assert g.status_color(running, state) == color


def test_tray_tooltip_states():
    t = g.tray_tooltip("App", "1.0.0", True, True, g.STATE_READY)
    assert t == "App v1.0.0 - Listening"
    assert "Paused" in g.tray_tooltip("App", "1", True, False, g.STATE_READY)
    assert "Stopped" in g.tray_tooltip("App", "1", False, True, g.STATE_NONE)
    assert "Waiting" in g.tray_tooltip("App", "1", True, True, g.STATE_NONE)
    assert len(g.tray_tooltip("A" * 300, "1", True, True, g.STATE_READY)) <= 127


# ---------------- flash / misc ----------------

def test_flash_alpha_fades_out_in_about_a_second():
    assert g.flash_alpha(0) == pytest.approx(0.92)
    assert g.flash_alpha(0.5) == pytest.approx(0.92)
    assert 0 < g.flash_alpha(0.8) < 0.92
    assert g.flash_alpha(1.0) == 0.0
    assert g.flash_alpha(5) == 0.0


def test_base_dir_source_and_frozen(monkeypatch, tmp_path):
    assert (g.base_dir() / "assets" / "icon.png").exists()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert g.base_dir() == tmp_path
    assert g.asset_path("icon.ico") == tmp_path / "assets" / "icon.ico"


def test_update_messages():
    info = type("I", (), {"version": "1.2.3"})()
    assert g.update_banner_text(info) == "Version 1.2.3 is available"
    assert g.update_check_message(info, "1.0.0") == "Version 1.2.3 is available"
    assert "Development" in g.update_check_message(None, "0.0.0-dev")
    assert "up to date" in g.update_check_message(None, "1.0.0")
