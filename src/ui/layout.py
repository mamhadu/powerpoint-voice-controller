"""Layout helpers shared by the pages (pure part has no Tk dependency).

Labels that wrap to the width of their container must not set their
wraplength straight from a <Configure> event: inside a ScrollFrame the new
wrap changes the content height, which can change the width again, and Tk
re-lays out forever (root.update() never returns). next_wraplength() adds
hysteresis and WrapGroup applies it to a set of labels.
"""
import app_log

log = app_log.get(__name__)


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


# Live window resizing: on Windows every Tk widget is a native window and
# moving/resizing one costs ~1.5-2 ms, so re-flowing a page of 100-400
# widgets takes 0.3-1 s. Pages therefore keep their content width while the
# window is being dragged and re-flow once it has been still this long.
RESIZE_SETTLE_MS = 120


class Settler:
    """Run FUNC(value) once VALUE has stopped changing for SETTLE_MS.

        settle = Settler(widget, self._apply_width)
        canvas.bind("<Configure>", lambda e: settle.push(e.width))

    The first value is applied at once (no delay when a page first
    appears); later ones are coalesced: a burst of pushes (dragging the
    window edge) leads to one call with the last value. Pushing the value
    that was applied last cancels a pending call. Safe after the widget
    was destroyed.
    """

    def __init__(self, widget, func, settle_ms=None):
        self.widget = widget
        self.func = func
        self.settle_ms = RESIZE_SETTLE_MS if settle_ms is None else settle_ms
        self.applied = None
        self.pending = None
        self._job = None

    def push(self, value):
        if self.applied is None and self._job is None:
            self._apply(value)
            return
        self.pending = value
        self._cancel()
        if value == self.applied:
            return
        try:
            self._job = self.widget.after(self.settle_ms, self._fire)
        except Exception:          # tk.TclError: widget destroyed
            log.debug("Settler.push failed", exc_info=True)
            self._job = None

    def flush(self):
        """Apply a pending value now."""
        if self._job is not None:
            self._cancel()
            self._apply(self.pending)

    def _fire(self):
        self._job = None
        self._apply(self.pending)

    def _apply(self, value):
        self.applied = value
        try:
            self.func(value)
        except Exception:          # tk.TclError: widget destroyed
            log.debug("Settler._apply failed", exc_info=True)
            pass

    def _cancel(self):
        if self._job is not None:
            try:
                self.widget.after_cancel(self._job)
            except Exception:
                log.debug("Settler._cancel failed", exc_info=True)
                pass
            self._job = None


def _exists(widget):
    try:
        return bool(widget.winfo_exists())
    except Exception:
        log.debug("_exists failed", exc_info=True)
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
                log.debug("WrapGroup.update failed", exc_info=True)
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
