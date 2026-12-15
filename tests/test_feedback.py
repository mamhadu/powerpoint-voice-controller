import io
import sys
import threading
import wave
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import feedback  # noqa: E402


class FakeWinsound:
    SND_MEMORY = 0x4
    SND_NODEFAULT = 0x2

    def __init__(self, play_fails=False, beep_fails=False):
        self.played = []
        self.beeps = []
        self.play_fails = play_fails
        self.beep_fails = beep_fails
        self.done = threading.Event()

    def PlaySound(self, data, flags):
        if self.play_fails:
            raise RuntimeError("no output device")
        self.played.append((data, flags))
        self.done.set()

    def Beep(self, freq, dur):
        self.beeps.append((freq, dur))
        self.done.set()
        if self.beep_fails:
            raise RuntimeError("no sound card")


@pytest.fixture(autouse=True)
def restore():
    yield
    feedback.enabled = True


def read_wav(data):
    with wave.open(io.BytesIO(data), "rb") as clip:
        return (clip.getnchannels(), clip.getsampwidth(),
                clip.getframerate(), clip.getnframes())


def test_success_plays_wav_from_memory(monkeypatch):
    fake = FakeWinsound()
    monkeypatch.setattr(feedback, "winsound", fake)
    feedback.play_success()
    assert fake.done.wait(2)
    data, flags = fake.played[0]
    assert flags & fake.SND_MEMORY and flags & fake.SND_NODEFAULT
    channels, width, rate, frames = read_wav(data)
    assert (channels, width, rate) == (1, 2, feedback.SAMPLE_RATE)
    duration_ms = frames * 1000 / rate
    assert 100 < duration_ms < 400
    assert fake.beeps == []


def test_success_and_ignored_are_distinct(monkeypatch):
    assert feedback.SUCCESS_NOTES != feedback.IGNORED_NOTES
    assert (max(f for f, _ in feedback.SUCCESS_NOTES)
            > max(f for f, _ in feedback.IGNORED_NOTES))
    fake = FakeWinsound()
    monkeypatch.setattr(feedback, "winsound", fake)
    feedback.play_ignored()
    assert fake.done.wait(2)
    assert fake.played


def test_wav_fades_in_and_out():
    data = feedback.make_wav(((1000, 50),))
    with wave.open(io.BytesIO(data), "rb") as clip:
        raw = clip.readframes(clip.getnframes())
    samples = [int.from_bytes(raw[i:i + 2], "little", signed=True)
               for i in range(0, len(raw), 2)]
    peak = max(abs(s) for s in samples)
    assert 0.3 * 32767 < peak <= 32767
    assert abs(samples[0]) < peak * 0.05
    assert abs(samples[-1]) < peak * 0.05


def test_falls_back_to_beep(monkeypatch):
    fake = FakeWinsound(play_fails=True)
    monkeypatch.setattr(feedback, "winsound", fake)
    feedback.play_success()
    assert fake.done.wait(2)
    assert fake.beeps


def test_disabled_is_silent(monkeypatch):
    fake = FakeWinsound()
    monkeypatch.setattr(feedback, "winsound", fake)
    feedback.set_enabled(False)
    feedback.play_success()
    feedback.play_ignored()
    assert not fake.done.wait(0.2)
    assert fake.played == [] and fake.beeps == []


def test_unavailable_winsound_is_noop(monkeypatch):
    monkeypatch.setattr(feedback, "winsound", None)
    feedback.play_success()
    feedback.play_ignored()


def test_errors_swallowed(monkeypatch):
    fake = FakeWinsound(play_fails=True, beep_fails=True)
    monkeypatch.setattr(feedback, "winsound", fake)
    feedback.play_success()
    assert fake.done.wait(2)


def test_does_not_block(monkeypatch):
    release = threading.Event()

    class Slow(FakeWinsound):
        def PlaySound(self, data, flags):
            release.wait(2)

    monkeypatch.setattr(feedback, "winsound", Slow())
    feedback.play_success()  # returns immediately even though playback blocks
    release.set()
