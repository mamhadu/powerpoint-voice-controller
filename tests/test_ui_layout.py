import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from ui import home_logic  # noqa: E402
from ui import layout  # noqa: E402


class FakeLabel:
    def __init__(self):
        self.calls = []
        self.alive = True

    def configure(self, **options):
        if not self.alive:
            raise RuntimeError("destroyed")
        self.calls.append(options["wraplength"])

    def winfo_exists(self):
        return self.alive


def test_home_logic_reexports_the_shared_helper():
    assert home_logic.next_wraplength is layout.next_wraplength


def test_wrap_group_applies_reserve_minimum_and_hysteresis():
    group = layout.WrapGroup(width=500, slack=32, minimum=120)
    label = FakeLabel()
    group.add(label, reserved=100)
    assert label.calls == [400]
    group.update(490)          # narrower: at once
    group.update(500)          # 10 px wider: inside the slack, unchanged
    assert label.calls == [400, 390]
    group.update(600)          # much wider: grows
    assert label.calls == [400, 390, 500]
    group.update(50)           # never below the minimum
    assert label.calls[-1] == 120


def test_wrap_group_scales_with_px_and_forgets_destroyed_labels():
    group = layout.WrapGroup(px=lambda v: v * 2, width=0, minimum=100)
    keep, gone = FakeLabel(), FakeLabel()
    group.add(keep, reserved=10)
    group.add(gone)
    assert keep.calls == [] and gone.calls == []    # no width yet
    gone.alive = False
    group.update(1000)
    assert keep.calls == [980]
    assert len(group._labels) == 1
