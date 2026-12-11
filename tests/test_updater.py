import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import updater  # noqa: E402


@pytest.mark.parametrize(
    "text, expected",
    [
        ("v1.2.3", (1, 2, 3)),
        ("1.2.3", (1, 2, 3)),
        ("0.0.0-dev", (0, 0, 0)),
        ("1.2", None),
        ("abc", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_version(text, expected):
    assert updater.parse_version(text) == expected


def test_is_newer():
    assert updater.is_newer("v1.2.4", "1.2.3")
    assert updater.is_newer("2.0.0", "1.9.9")
    assert updater.is_newer("1.10.0", "1.9.0")
    assert not updater.is_newer("1.2.3", "1.2.3")
    assert not updater.is_newer("1.0.0", "1.2.3")
    assert not updater.is_newer("garbage", "1.2.3")


def test_dev_version_never_outdated():
    assert not updater.is_newer("v9.9.9", "0.0.0-dev")


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def fake_urlopen(payload, captured=None):
    def _open(request, timeout=None):
        if captured is not None:
            captured["request"] = request
            captured["timeout"] = timeout
        if isinstance(payload, Exception):
            raise payload
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        return FakeResponse(body)

    return _open


RELEASE = {
    "tag_name": "v1.3.0",
    "html_url": "https://github.com/x/y/releases/tag/v1.3.0",
    "body": "- notes",
    "assets": [
        {"name": "checksums.txt", "browser_download_url": "https://x/c.txt"},
        {"name": "App.exe", "browser_download_url": "https://x/App.exe"},
    ],
}


def test_check_latest_newer(monkeypatch):
    captured = {}
    monkeypatch.setattr(updater.urllib.request, "urlopen", fake_urlopen(RELEASE, captured))
    info = updater.check_latest("1.2.0", timeout=3.0)
    assert info == updater.UpdateInfo("1.3.0", RELEASE["html_url"], "https://x/App.exe", "- notes")
    req = captured["request"]
    assert req.full_url == (
        "https://api.github.com/repos/mamhadu/powerpoint-voice-controller/releases/latest"
    )
    assert req.get_header("User-agent") == "PowerPointVoiceController-update-check"
    assert captured["timeout"] == 3.0


def test_check_latest_no_exe(monkeypatch):
    rel = dict(RELEASE, assets=[])
    monkeypatch.setattr(updater.urllib.request, "urlopen", fake_urlopen(rel))
    assert updater.check_latest("1.0.0").exe_url == ""


def test_check_latest_not_newer(monkeypatch):
    monkeypatch.setattr(updater.urllib.request, "urlopen", fake_urlopen(RELEASE))
    assert updater.check_latest("1.3.0") is None
    assert updater.check_latest("2.0.0") is None


def test_check_latest_dev_skips_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network used")

    monkeypatch.setattr(updater.urllib.request, "urlopen", boom)
    assert updater.check_latest("0.0.0-dev") is None


@pytest.mark.parametrize(
    "payload", [OSError("offline"), b"not json", b"[]", {"message": "rate limited"}]
)
def test_check_latest_errors(monkeypatch, payload):
    monkeypatch.setattr(updater.urllib.request, "urlopen", fake_urlopen(payload))
    assert updater.check_latest("1.0.0") is None
