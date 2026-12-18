"""Fast live resizing of the main window (Windows).

On Windows every Tk widget is a native child window. When the main window
is resized, each nested frame that changes size makes Windows repaint
everything below it again, so one step of dragging the window edge
repainted the ~150-450 widgets of a page about 4 times (500+ Expose events,
0.6-1.4 s per step).

While the window is being resized, LiveResize switches drawing of the
content area off (WM_SETREDRAW) and switches it back on, with one full
repaint, once the size has been still for layout.RESIZE_SETTLE_MS. Layout
still follows every step; only the painting is deferred. The sidebar stays
live. Moving the window does nothing.
"""

import sys

import app_log
from ui import layout

log = app_log.get(__name__)

THAW_LAG_MS = 80
WM_SETREDRAW = 0x000B
# RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN | RDW_UPDATENOW | RDW_FRAME
REDRAW_FLAGS = 0x0001 | 0x0004 | 0x0080 | 0x0100 | 0x0400


def size_changed(last, width, height):
    """True when (WIDTH, HEIGHT) differs from LAST, a (w, h) tuple or None.
    The first size seen (LAST None) is not a change: the window is only
    being shown."""
    return last is not None and (width, height) != tuple(last)


class _User32:
    """The few user32 calls needed, with 64-bit safe signatures."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.send = user32.SendMessageW
        self.send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                              wintypes.LPARAM]
        self.send.restype = ctypes.c_ssize_t
        self.redraw = user32.RedrawWindow
        self.redraw.argtypes = [wintypes.HWND, ctypes.c_void_p,
                                ctypes.c_void_p, wintypes.UINT]
        self.redraw.restype = wintypes.BOOL

    def set_redraw(self, hwnd, on):
        self.send(hwnd, WM_SETREDRAW, 1 if on else 0, 0)

    def repaint(self, hwnd):
        self.redraw(hwnd, None, None, REDRAW_FLAGS)


class LiveResize:
    """Defer painting of AREA (a Tk widget) while ROOT is being resized."""

    def __init__(self, root, area, settle_ms=None, user32=None):
        self.root = root
        self.area = area
        # Thaw a little after the pages re-flow their content
        # (layout.Settler), so that re-flow is not painted step by step.
        self.settle_ms = (layout.RESIZE_SETTLE_MS + THAW_LAG_MS
                          if settle_ms is None else settle_ms)
        self.frozen = False
        self._last = None
        self._job = None
        self._user32 = user32
        if self._user32 is None and sys.platform == "win32":
            try:
                self._user32 = _User32()
            except Exception:
                log.debug("LiveResize.__init__ failed", exc_info=True)
                self._user32 = None
        if self._user32 is not None:
            root.bind("<Configure>", self._on_configure, add="+")

    def _on_configure(self, event):
        if event.widget is not self.root:
            return
        if not size_changed(self._last, event.width, event.height):
            self._last = (event.width, event.height)
            return
        self._last = (event.width, event.height)
        self._freeze()
        if self._job is not None:
            try:
                self.root.after_cancel(self._job)
            except Exception:
                log.debug("LiveResize._on_configure failed", exc_info=True)
                pass
        try:
            self._job = self.root.after(self.settle_ms, self.thaw)
        except Exception:
            log.debug("LiveResize._on_configure failed", exc_info=True)
            self._job = None
            self.thaw()

    def _hwnd(self):
        try:
            return self.area.winfo_id()
        except Exception:
            log.debug("LiveResize._hwnd failed", exc_info=True)
            return None

    def _freeze(self):
        if self.frozen:
            return
        hwnd = self._hwnd()
        if not hwnd:
            return
        try:
            self._user32.set_redraw(hwnd, False)
            self.frozen = True
        except Exception:
            log.debug("LiveResize._freeze failed", exc_info=True)
            self.frozen = False

    def thaw(self):
        """Switch drawing back on and repaint the area (also safe when not
        frozen)."""
        self._job = None
        if not self.frozen:
            return
        self.frozen = False
        hwnd = self._hwnd()
        if not hwnd:
            return
        try:
            self._user32.set_redraw(hwnd, True)
            self._user32.repaint(hwnd)
        except Exception:
            log.debug("LiveResize.thaw failed", exc_info=True)
            pass
