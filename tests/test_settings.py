import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import settings  # noqa: E402


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("PPVC_DATA_DIR", str(tmp_path))
    return tmp_path


def test_defaults_when_missing():
    s = settings.load()
    assert s == settings.Settings()
    assert s.auto_start and s.minimize_to_tray and s.theme == "system"
    assert not s.start_minimized


def test_roundtrip(data_dir):
    s = settings.Settings(last_device_name="Mic é", theme="dark", auto_start=False)
    assert settings.save(s) is True
    assert settings.load() == s
    assert (data_dir / "settings.json").exists()
    assert not list(data_dir.glob("*.tmp"))


def test_corrupt_file(data_dir):
    (data_dir / "settings.json").write_text("{not json", encoding="utf-8")
    assert settings.load() == settings.Settings()


def test_non_dict_json(data_dir):
    (data_dir / "settings.json").write_text("[1, 2]", encoding="utf-8")
    assert settings.load() == settings.Settings()


def test_unknown_and_wrong_types(data_dir):
    (data_dir / "settings.json").write_text(
        json.dumps(
            {
                "bogus": 1,
                "auto_start": "yes",
                "theme": "purple",
                "last_device_name": 5,
                "sound_enabled": False,
                "start_minimized": True,
            }
        ),
        encoding="utf-8",
    )
    s = settings.load()
    assert s.auto_start is True
    assert s.theme == "system"
    assert s.last_device_name == ""
    assert s.sound_enabled is False
    assert s.start_minimized is True
    assert not hasattr(s, "bogus")
