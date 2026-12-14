"""Layout helpers shared by the pages (pure part has no Tk dependency).

Labels that wrap to the width of their container must not set their
wraplength straight from a <Configure> event: inside a ScrollFrame the new
wrap changes the content height, which can change the width again, and Tk
re-lays out forever (root.update() never returns). next_wraplength() adds
hysteresis and WrapGroup applies it to a set of labels.
"""


def next_wraplength(current, available, slack=32, minimum=120):
    """Wrap length for a label given the AVAILABLE width (pixels).

    Shrinks at once (no clipping) but only grows when the space grew by
    more than SLACK. The hysteresis breaks the feedback loop of a
    ScrollFrame whose scrollbar appears when the wrapped text gets taller
    (narrower) and disappears when it gets shorter (wider), which would
    otherwise re-layout forever at some window widths.
    """
    available = max(int(minimum), int(available))
    if not current or available < current or available > current + slack:
        return available
    return current


def _exists(widget):
    try:
        return bool(widget.winfo_exists())
    except Exception:
        return False


class WrapGroup:
    """Labels re-wrapped to a reference width minus a per-label reserve.

        wraps = WrapGroup(page.px)          # px: effective -> device pixels
        wraps.add(label, reserved=48)       # wrap at width - 48 px
        frame.bind("<Configure>", lambda e: wraps.update(e.width), add="+")

    Uses next_wraplength() (hysteresis), forgets destroyed labels and only
    calls configure() when a wrap length really changes.
    """

    def __init__(self, px=None, width=0, slack=32, minimum=120):
        self._px = px or (lambda value: int(value))
        self.width = int(width)
        self.slack = slack
        self.minimum = minimum
        self._labels = []          # [label, reserved device px, current]

    def add(self, label, reserved=0):
        if len(self._labels) > 256:      # lists rebuilt on every search
            self._labels = [e for e in self._labels if _exists(e[0])]
        entry = [label, self._px(reserved), None]
        self._labels.append(entry)
        if self.width:
            self._apply(entry)
        return label

    def update(self, width):
        self.width = int(width)
        alive = []
        for entry in self._labels:
            try:
                self._apply(entry)
                alive.append(entry)
            except Exception:      # tk.TclError: destroyed by a rebuild
                pass
        self._labels = alive

    def _apply(self, entry):
        label, reserved, current = entry
        width = next_wraplength(current, self.width - reserved,
                                slack=self._px(self.slack),
                                minimum=self._px(self.minimum))
        if width != current:
            label.configure(wraplength=width)
            entry[2] = width
