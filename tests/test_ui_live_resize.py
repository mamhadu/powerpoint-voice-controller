"""Live resizing: deferred re-flow (layout.Settler) and deferred painting
(live_resize.LiveResize), tested with fake Tk objects."""

import types

from ui import layout, live_resize


class FakeTk:
    """Enough of a Tk widget for after()/after_cancel()/bind()."""

    def __init__(self):
        self.jobs = {}
        self.next_id = 0
        self.bindings = {}

    def after(self, ms, func):
        self.next_id += 1
        job = f"after#{self.next_id}"
        self.jobs[job] = (ms, func)
        return job

    def after_cancel(self, job):
        self.jobs.pop(job, None)

    def bind(self, sequence, func, add=None):
        self.bindings[sequence] = func

    def run_timers(self):
        while self.jobs:
            job = next(iter(self.jobs))
            _ms, func = self.jobs.pop(job)
            func()

    def winfo_id(self):
        return 4242


class FakeUser32:
    def __init__(self):
        self.calls = []

    def set_redraw(self, hwnd, on):
        self.calls.append(("redraw", hwnd, on))

    def repaint(self, hwnd):
        self.calls.append(("repaint", hwnd))


# ---- Settler ----------------------------------------------------------

def test_settler_applies_first_value_at_once():
    tk, seen = FakeTk(), []
    settle = layout.Settler(tk, seen.append)
    settle.push(700)
    assert seen == [700]
    assert not tk.jobs


def test_settler_coalesces_a_burst_into_the_last_value():
    tk, seen = FakeTk(), []
    settle = layout.Settler(tk, seen.append)
    settle.push(700)
    for width in (710, 720, 730):
        settle.push(width)
    assert seen == [700]
    assert len(tk.jobs) == 1
    assert next(iter(tk.jobs.values()))[0] == layout.RESIZE_SETTLE_MS
    tk.run_timers()
    assert seen == [700, 730]


def test_settler_back_to_the_applied_value_cancels():
    tk, seen = FakeTk(), []
    settle = layout.Settler(tk, seen.append)
    settle.push(700)
    settle.push(720)
    settle.push(700)
    assert not tk.jobs
    assert seen == [700]


def test_settler_flush_and_destroyed_widget():
    tk, seen = FakeTk(), []
    settle = layout.Settler(tk, seen.append)
    settle.push(700)
    settle.push(750)
    settle.flush()
    assert seen == [700, 750] and not tk.jobs

    def boom(_value):
        raise RuntimeError("widget destroyed")
    dead = layout.Settler(FakeTk(), boom)
    dead.push(1)          # must not raise


# ---- LiveResize -------------------------------------------------------

def test_size_changed():
    assert not live_resize.size_changed(None, 900, 760)
    assert not live_resize.size_changed((900, 760), 900, 760)
    assert live_resize.size_changed((900, 760), 910, 760)
    assert live_resize.size_changed((900, 760), 900, 700)


def _live():
    root, area, user32 = FakeTk(), FakeTk(), FakeUser32()
    live = live_resize.LiveResize(root, area, user32=user32)
    configure = root.bindings["<Configure>"]

    def event(width, height, widget=root):
        configure(types.SimpleNamespace(widget=widget, width=width,
                                        height=height))
    return root, user32, live, event


def test_first_size_and_moves_do_not_freeze():
    root, user32, live, event = _live()
    event(900, 760)            # window shown
    event(900, 760)            # moved
    assert not live.frozen and not user32.calls and not root.jobs


def test_resize_freezes_until_still_then_repaints_once():
    root, user32, live, event = _live()
    event(900, 760)
    for width in (910, 920, 930, 940):
        event(width, 760)
    assert live.frozen
    assert user32.calls == [("redraw", 4242, False)]
    assert len(root.jobs) == 1
    ms = next(iter(root.jobs.values()))[0]
    assert ms > layout.RESIZE_SETTLE_MS     # thaw after the pages re-flow
    root.run_timers()
    assert not live.frozen
    assert user32.calls == [("redraw", 4242, False), ("redraw", 4242, True),
                            ("repaint", 4242)]


def test_events_of_child_widgets_are_ignored():
    _root, user32, live, event = _live()
    event(900, 760)
    event(500, 300, widget=object())
    assert not live.frozen and not user32.calls


def test_thaw_when_not_frozen_does_nothing():
    _root, user32, live, _event = _live()
    live.thaw()
    assert not user32.calls
