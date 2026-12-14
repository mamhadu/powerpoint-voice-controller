import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from slide_monitor import SlideMonitor  # noqa: E402

STATE = {"slide": 3, "total": 10, "title": "Intro", "next_title": "Plan",
         "notes": "", "black": False, "white": False}


class Recorder:
    def __init__(self):
        self.calls = []
        self.event = threading.Event()

    def __call__(self, state, forced):
        self.calls.append((state, forced))
        self.event.set()

    def wait_for(self, count, timeout=3.0):
        deadline = time.monotonic() + timeout
        while len(self.calls) < count and time.monotonic() < deadline:
            time.sleep(0.01)
        return len(self.calls) >= count


def test_reports_first_reading_and_only_changes():
    readings = iter([None, None, dict(STATE), dict(STATE)] + [dict(STATE)] * 1000)
    rec = Recorder()
    monitor = SlideMonitor(lambda: next(readings), rec, interval=0.01)
    monitor.start()
    try:
        assert rec.wait_for(2)
        time.sleep(0.1)
    finally:
        monitor.stop()
    states = [state for state, _forced in rec.calls]
    assert states[0] is None
    assert states[1]["slide"] == 3
    assert len(states) == 2                  # unchanged readings not repeated
    assert not monitor.is_alive()


def test_poke_reports_even_when_unchanged():
    rec = Recorder()
    monitor = SlideMonitor(lambda: dict(STATE), rec, interval=10.0)
    monitor.start()
    try:
        assert rec.wait_for(1)
        monitor.poke()
        assert rec.wait_for(2)
    finally:
        monitor.stop()
    assert rec.calls[0][1] is False
    assert rec.calls[1] == (rec.calls[0][0], True)


def test_errors_in_read_state_mean_no_slideshow():
    def boom():
        raise RuntimeError("COM failed")

    rec = Recorder()
    monitor = SlideMonitor(boom, rec, interval=0.01)
    monitor.start()
    try:
        assert rec.wait_for(1)
    finally:
        monitor.stop()
    assert rec.calls[0] == (None, False)


def test_malformed_state_is_normalised_to_none():
    rec = Recorder()
    monitor = SlideMonitor(lambda: {"slide": "x"}, rec, interval=0.01)
    monitor.start()
    try:
        assert rec.wait_for(1)
    finally:
        monitor.stop()
    assert rec.calls[0][0] is None


def test_listener_errors_do_not_stop_the_monitor():
    calls = []

    def listener(state, forced):
        calls.append(forced)
        raise ValueError("listener bug")

    monitor = SlideMonitor(lambda: None, listener, interval=0.01)
    monitor.start()
    try:
        deadline = time.monotonic() + 3
        while not calls and time.monotonic() < deadline:
            time.sleep(0.01)
        monitor.poke()
        while len(calls) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert monitor.is_alive()
    finally:
        monitor.stop()
    assert calls[:2] == [False, True]


def test_stop_is_quick_with_a_long_interval():
    monitor = SlideMonitor(lambda: None, lambda s, f: None, interval=60.0)
    monitor.start()
    started = time.monotonic()
    monitor.stop(timeout=2.0)
    assert time.monotonic() - started < 1.5
    assert not monitor.is_alive()
