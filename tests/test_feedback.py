import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import feedback  # noqa: E402


class FakeWinsound:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail
        self.done = threading.Event()

    def Beep(self, freq, dur):
        self.calls.append((freq, dur))
        self.done.set()
        if self.fail:
            raise RuntimeError("no sound card")


@pytest.fixture(autouse=True)
def restore():
    yield
    feedback.enabled = True


def test_success_and_ignored_are_distinct(monkeypatch):
    fake = FakeWinsound()
    monkeypatch.setattr(feedback, "winsound", fake)
    feedback.play_success()
    assert fake.done.wait(2)
    fake.done.clear()
    feedback.play_ignored()
    assert fake.done.wait(2)
    (f1, d1), (f2, d2) = sorted(fake.calls, key=lambda c: -c[0])
    assert f1 > f2 and d1 < 500 and d2 < 500


def test_disabled_is_silent(monkeypatch):
    fake = FakeWinsound()
    monkeypatch.setattr(feedback, "winsound", fake)
    feedback.set_enabled(False)
    feedback.play_success()
    feedback.play_ignored()
    assert not fake.done.wait(0.2)
    assert fake.calls == []


def test_unavailable_winsound_is_noop(monkeypatch):
    monkeypatch.setattr(feedback, "winsound", None)
    feedback.play_success()
    feedback.play_ignored()


def test_beep_error_swallowed(monkeypatch):
    fake = FakeWinsound(fail=True)
    monkeypatch.setattr(feedback, "winsound", fake)
    feedback.play_success()
    assert fake.done.wait(2)


def test_does_not_block(monkeypatch):
    release = threading.Event()

    class Slow:
        def Beep(self, f, d):
            release.wait(2)

    monkeypatch.setattr(feedback, "winsound", Slow())
    feedback.play_success()  # returns immediately even though Beep blocks
    release.set()
