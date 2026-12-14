"""Command toast: a small Windows 11 style card flashed after a voice command.

The engine only executes commands while a PowerPoint window is in the
foreground, so this window must never be activated or take clicks: it is
created with WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT |
WS_EX_LAYERED, is topmost and borderless, and is only ever shown with
SWP_NOACTIVATE.

Look: a rounded card (DWM rounded corners on Windows 11, a colour-keyed
rounded canvas on older Windows) with a Fluent icon on the left, the
command name and an optional second line ("Slide 4 of 12"). It fades in
while sliding a few pixels away from the screen edge, holds, then fades
out. A new toast while one is visible swaps the text and restarts the
hold without flicker.

The pure helpers (icon_for_command, toast_detail, toast_origin,
slide_offset, toast_frame, restart_elapsed) need no display and are unit
tested. FlashOverlay must only be touched on the Tk thread.
"""
import time
import tkinter as tk
from tkinter import font as tkfont

from ui import icons, tokens

# ------------------------------------------------------------
# Win32 constants
# ------------------------------------------------------------

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000

NO_FOCUS_STYLES = (
    WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT | WS_EX_LAYERED
)

HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040

MONITOR_DEFAULTTOPRIMARY = 1
SPI_GETWORKAREA = 0x0030

DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2
DWMWA_BORDER_COLOR = 34

# ------------------------------------------------------------
# Look and timing (sizes in effective pixels, times in ms)
# ------------------------------------------------------------

POSITIONS = ("top-right", "top-left", "top-center", "bottom-right",
             "bottom-left", "bottom-center")
DEFAULT_POSITION = "top-right"

MARGIN = 24                 # distance from the work-area edges
SLIDE_DISTANCE = 12         # slide-in travel
PAD_X = 16
PAD_Y = 12
ICON_SIZE = 24
ICON_GAP = 12
LINE_GAP = 2
MIN_WIDTH = 180
MAX_WIDTH = 460

FRAME_MS = 16               # ~60 fps
FADE_IN_MS = 150
HOLD_MS = 1200
FADE_OUT_MS = 200
TOTAL_MS = FADE_IN_MS + HOLD_MS + FADE_OUT_MS
MAX_ALPHA = 0.97

TITLE_ROLE = "subtitle"
DETAIL_ROLE = "body"

# Colour used as the transparent key on Windows 10 (never drawn otherwise).
COLOR_KEY = "#FF00FE"

# ------------------------------------------------------------
# Pure helpers
# ------------------------------------------------------------

# (keywords, icon) checked in order against the lower-cased command name.
_ICON_RULES = (
    (("previous", "go back", "back"), "previous"),
    (("next",), "next"),
    (("start", "resume", "play"), "play"),
    (("end", "stop"), "stop"),
    (("pause",), "pause"),
    (("black", "white", "screen"), "window"),
    (("first", "last", "beginning", "slide", "go to"), "slide"),
    (("note",), "notes"),
    (("mute",), "mute"),
)


def icon_for_command(name, error=False):
    """Icon name (ui.icons) for a command name; "error" for a failure."""
    if error:
        return "error"
    text = " ".join(str(name or "").lower().split())
    for keywords, icon in _ICON_RULES:
        if any(word in text for word in keywords):
            return icon
    return "check"


def normalize_position(position):
    """POSITION if it is one of POSITIONS, else DEFAULT_POSITION."""
    return position if position in POSITIONS else DEFAULT_POSITION


def toast_detail(state):
    """Second toast line for a slideshow state, e.g. "Slide 4 of 12"."""
    try:
        import gui_logic

        state = gui_logic.normalize_slide_state(state)
    except Exception:
        state = None
    if state is None or not 1 <= state["slide"] <= state["total"]:
        return ""
    return f"Slide {state['slide']} of {state['total']}"


def toast_origin(position, work_area, size, margin=MARGIN):
    """Top-left (x, y) of a toast of SIZE (w, h) at POSITION inside
    WORK_AREA (left, top, right, bottom), MARGIN pixels from the edges.

    The toast is kept inside the work area when it is larger than the
    space left by the margins.
    """
    position = normalize_position(position)
    left, top, right, bottom = work_area
    width, height = size
    vertical, horizontal = position.split("-")

    if horizontal == "left":
        x = left + margin
    elif horizontal == "right":
        x = right - margin - width
    else:
        x = left + (right - left - width) // 2
    y = top + margin if vertical == "top" else bottom - margin - height

    x = max(left, min(x, right - width))
    y = max(top, min(y, bottom - height))
    return int(x), int(y)


def slide_offset(position, distance=SLIDE_DISTANCE):
    """(dx, dy) where the slide-in starts, relative to the final origin.

    Toasts at the top come down from the top edge, toasts at the bottom
    rise from the bottom edge.
    """
    vertical = normalize_position(position).split("-")[0]
    return (0, -distance) if vertical == "top" else (0, distance)


def ease_out(t):
    """Cubic ease-out on 0..1."""
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def ease_in(t):
    """Quadratic ease-in on 0..1."""
    t = max(0.0, min(1.0, t))
    return t * t


def toast_frame(elapsed_ms, slide=True, max_alpha=MAX_ALPHA):
    """(alpha, travel) ELAPSED_MS after the toast appeared.

    travel is the fraction (1..0) of the slide-in distance still to go;
    alpha is 0.0 once the toast is over (see toast_done).
    """
    if elapsed_ms < 0:
        elapsed_ms = 0
    if elapsed_ms < FADE_IN_MS:
        progress = ease_out(elapsed_ms / FADE_IN_MS)
        return max_alpha * progress, (1.0 - progress) if slide else 0.0
    if elapsed_ms < FADE_IN_MS + HOLD_MS:
        return max_alpha, 0.0
    if elapsed_ms >= TOTAL_MS:
        return 0.0, 0.0
    out = (elapsed_ms - FADE_IN_MS - HOLD_MS) / FADE_OUT_MS
    return max_alpha * (1.0 - ease_in(out)), 0.0


def toast_done(elapsed_ms):
    return elapsed_ms >= TOTAL_MS


def restart_elapsed(elapsed_ms):
    """Elapsed time to continue from when a new toast replaces a visible one.

    Fading in: keep going. Holding: restart the hold. Fading out: jump to
    the fade-in point with the same opacity, so it brightens again without
    a jump.
    """
    if elapsed_ms < FADE_IN_MS:
        return max(0.0, elapsed_ms)
    if elapsed_ms < FADE_IN_MS + HOLD_MS:
        return float(FADE_IN_MS)
    level = toast_frame(elapsed_ms, slide=False, max_alpha=1.0)[0]
    # invert ease_out: t = 1 - (1 - level) ** (1/3)
    t = 1.0 - (1.0 - max(0.0, min(1.0, level))) ** (1.0 / 3.0)
    return FADE_IN_MS * t


def frame_count(duration_ms, frame_ms=FRAME_MS):
    """Number of animation steps for DURATION_MS at FRAME_MS per step."""
    return max(1, -(-int(duration_ms) // int(frame_ms)))


def no_focus_ex_style(current):
    """Extended window style with the no-focus, click-through flags added."""
    return current | NO_FOCUS_STYLES


# ------------------------------------------------------------
# Win32 helpers (best effort; harmless no-ops off Windows)
# ------------------------------------------------------------

_win = {}


def _user32():
    """A private user32 handle with pointer-sized argtypes (64-bit safe)."""
    if "user32" not in _win:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        user32.GetForegroundWindow.argtypes = []
        user32.GetParent.restype = ctypes.c_void_p
        user32.GetParent.argtypes = [ctypes.c_void_p]
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.SetWindowLongW.restype = ctypes.c_long
        user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                          ctypes.c_long]
        user32.SetWindowPos.restype = wintypes.BOOL
        user32.SetWindowPos.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        user32.MonitorFromWindow.restype = ctypes.c_void_p
        user32.MonitorFromWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        user32.GetMonitorInfoW.restype = wintypes.BOOL
        user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        user32.SystemParametersInfoW.restype = wintypes.BOOL
        user32.SystemParametersInfoW.argtypes = [
            ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
        _win["user32"] = user32
    return _win["user32"]


def foreground_window():
    """HWND of the foreground window (0 if unknown)."""
    try:
        return _user32().GetForegroundWindow() or 0
    except Exception:
        return 0


def ex_style(hwnd):
    try:
        return _user32().GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF
    except Exception:
        return 0


def apply_no_focus_styles(hwnd):
    """Add the no-focus styles to a window (best effort, Windows only)."""
    if not hwnd:
        return False
    try:
        user32 = _user32()
        current = user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF
        wanted = no_focus_ex_style(current)
        if wanted == current:
            return True
        signed = wanted - (1 << 32) if wanted >= 1 << 31 else wanted
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, signed)
        user32.SetWindowPos(
            hwnd, None, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        return True
    except Exception:
        return False


def place_no_activate(hwnd, x, y, width, height):
    """Move, size, raise topmost and show HWND without activating it."""
    if not hwnd:
        return False
    try:
        import ctypes

        _user32().SetWindowPos(
            hwnd, ctypes.c_void_p(HWND_TOPMOST), int(x), int(y),
            int(width), int(height), SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
        return True
    except Exception:
        return False


def show_topmost_no_activate(hwnd):
    try:
        import ctypes

        _user32().SetWindowPos(
            hwnd, ctypes.c_void_p(HWND_TOPMOST), 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
    except Exception:
        pass


def work_area_for(hwnd=None):
    """(left, top, right, bottom) work area (screen minus taskbar) of the
    monitor showing HWND (default: the foreground window), falling back to
    the primary monitor. None when it cannot be read."""
    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD),
                        ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD)]

        user32 = _user32()
        if hwnd is None:
            hwnd = user32.GetForegroundWindow()
        if hwnd:
            monitor = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTOPRIMARY)
            if monitor:
                info = MONITORINFO()
                info.cbSize = ctypes.sizeof(MONITORINFO)
                if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                    r = info.rcWork
                    return (r.left, r.top, r.right, r.bottom)
        rect = wintypes.RECT()
        if user32.SystemParametersInfoW(SPI_GETWORKAREA, 0,
                                        ctypes.byref(rect), 0):
            return (rect.left, rect.top, rect.right, rect.bottom)
    except Exception:
        pass
    return None


def _colorref(color):
    color = color.lstrip("#")
    r, g, b = (int(color[i:i + 2], 16) for i in (0, 2, 4))
    return r | (g << 8) | (b << 16)


def set_rounded_corners(hwnd, border=None):
    """Windows 11: DWM rounded corners (and border colour). True on success."""
    if not hwnd:
        return False
    try:
        import sys
        import ctypes

        if sys.getwindowsversion().build < 22000:
            return False
        dwm = ctypes.windll.dwmapi
        value = ctypes.c_int(DWMWCP_ROUND)
        result = dwm.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), DWMWA_WINDOW_CORNER_PREFERENCE,
            ctypes.byref(value), ctypes.sizeof(value))
        if result != 0:
            return False
        if border:
            ref = ctypes.c_uint(_colorref(border))
            dwm.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), DWMWA_BORDER_COLOR,
                ctypes.byref(ref), ctypes.sizeof(ref))
        return True
    except Exception:
        return False


# ------------------------------------------------------------
# The toast window
# ------------------------------------------------------------

class FlashOverlay:
    """Rounded, topmost, click-through toast. Tk thread only."""

    def __init__(self, root, colors, position=DEFAULT_POSITION):
        self.root = root
        self.position = normalize_position(position)
        self._after_id = None
        self._started = 0.0
        self._slide = True
        self._visible = False
        self._origin = (0, 0)
        self._size = (1, 1)
        self._hwnd = 0
        self._dwm_round = False
        self._colors = {}
        self._content = ("", "", "check")

        top = tk.Toplevel(root)
        top.withdraw()
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.attributes("-alpha", 0.0)       # makes the window layered
        self.top = top

        self.canvas = tk.Canvas(top, highlightthickness=0, borderwidth=0)
        self.canvas.pack(fill="both", expand=True)

        self._title_font = tkfont.Font(root, font=self._font(TITLE_ROLE))
        self._detail_font = tkfont.Font(root, font=self._font(DETAIL_ROLE))
        self._icon_font = icons.icon_font(root, ICON_SIZE)

        top.update_idletasks()
        self._hwnd = self._real_hwnd()
        apply_no_focus_styles(self._hwnd)
        self._dwm_round = set_rounded_corners(self._hwnd)
        if not self._dwm_round:
            try:
                top.attributes("-transparentcolor", COLOR_KEY)
            except tk.TclError:
                pass
        self.set_colors(colors)

    # ---------------- setup ----------------

    def _real_hwnd(self):
        try:
            wid = self.top.winfo_id()
            return _user32().GetParent(wid) or wid
        except Exception:
            return 0

    def _font(self, role):
        try:
            from ui import theme as ui_theme

            return ui_theme.font_tuple(role, self.root)
        except Exception:
            return tokens.font_spec(role, ())

    def _px(self, value):
        try:
            from ui import theme as ui_theme

            return ui_theme.px(self.root, value)
        except Exception:
            return int(value)

    @property
    def hwnd(self):
        return self._hwnd

    @property
    def visible(self):
        return self._visible

    def set_colors(self, colors):
        """COLORS: a token palette (ui.tokens.palette()); the old flat dict
        with overlay_bg/overlay_fg keys is accepted too."""
        background = colors.get("toast_bg") or colors["overlay_bg"]
        foreground = colors.get("toast_fg") or colors["overlay_fg"]
        border = colors.get("toast_border") or tokens.mix(
            background, foreground, 0.2)
        self._colors = {
            "bg": background,
            "fg": foreground,
            "border": border,
            "detail": tokens.mix(foreground, background, 0.3),
            "icon": colors.get("accent_text") or foreground,
            "error": colors.get("error") or foreground,
        }
        if self._dwm_round:
            set_rounded_corners(self._hwnd, border)
        self.top.config(background=background)
        self._redraw()

    def set_position(self, position):
        self.position = normalize_position(position)

    # ---------------- drawing ----------------

    def _measure(self, title, detail):
        text_width = self._title_font.measure(title)
        if detail:
            text_width = max(text_width, self._detail_font.measure(detail))
        width = (self._px(PAD_X) * 2 + self._px(ICON_SIZE)
                 + self._px(ICON_GAP) + text_width + self._px(4))
        width = max(self._px(MIN_WIDTH), min(width, self._px(MAX_WIDTH)))
        text_height = self._title_font.metrics("linespace")
        if detail:
            text_height += (self._px(LINE_GAP)
                            + self._detail_font.metrics("linespace"))
        height = max(text_height, self._px(ICON_SIZE)) + self._px(PAD_Y) * 2
        return int(width), int(height)

    def _redraw(self):
        title, detail, icon = self._content
        c = self.canvas
        colors = self._colors
        if not colors:
            return
        c.delete("all")
        width, height = self._size
        c.config(width=width, height=height)

        if self._dwm_round:
            c.config(background=colors["bg"])
        else:
            c.config(background=COLOR_KEY)
            _rounded_rect(c, 0, 0, width - 1, height - 1,
                          self._px(tokens.RADIUS["overlay"]),
                          fill=colors["bg"], outline=colors["border"])

        pad_x = self._px(PAD_X)
        icon_size = self._px(ICON_SIZE)
        mid = height / 2
        icon_color = colors["error"] if icon == "error" else colors["icon"]
        if self._icon_font is not None and icons.glyph(icon):
            c.create_text(pad_x + icon_size / 2, mid, text=icons.glyph(icon),
                          font=self._icon_font, fill=icon_color,
                          anchor="center")
        else:
            c.create_text(pad_x + icon_size / 2, mid,
                          text=icons.fallback(icon)[:2],
                          font=self._detail_font, fill=icon_color,
                          anchor="center")

        text_x = pad_x + icon_size + self._px(ICON_GAP)
        max_text = width - text_x - pad_x
        if detail:
            title_h = self._title_font.metrics("linespace")
            detail_h = self._detail_font.metrics("linespace")
            block = title_h + self._px(LINE_GAP) + detail_h
            y = (height - block) / 2
            c.create_text(text_x, y, text=title, font=self._title_font,
                          fill=colors["fg"], anchor="nw", width=max_text)
            c.create_text(text_x, y + title_h + self._px(LINE_GAP),
                          text=detail, font=self._detail_font,
                          fill=colors["detail"], anchor="nw", width=max_text)
        else:
            c.create_text(text_x, mid, text=title, font=self._title_font,
                          fill=colors["fg"], anchor="w", width=max_text)

    # ---------------- showing ----------------

    def show(self, text, detail="", icon=None, position=None, error=False,
             work_area=None):
        """Show (or replace) the toast.

        TEXT: the command name; DETAIL: optional second line; ICON: an
        ui.icons name (default: icon_for_command(TEXT, ERROR)); POSITION:
        one of POSITIONS (default: the last one used); WORK_AREA: override
        the monitor work area (left, top, right, bottom), mainly for tests.
        """
        if position is not None:
            self.set_position(position)
        title = str(text or "").strip()
        detail = str(detail or "").strip()
        icon = icon or icon_for_command(title, error)
        self._content = (title, detail, icon)

        size = self._measure(title, detail)
        area = work_area or work_area_for() or (
            0, 0, self.top.winfo_screenwidth(),
            self.top.winfo_screenheight())
        self._origin = toast_origin(self.position, area, size,
                                    self._px(MARGIN))
        resized = size != self._size
        self._size = size
        self._redraw()

        now = time.monotonic()
        if self._visible:
            elapsed = (now - self._started) * 1000.0
            self._started = now - restart_elapsed(elapsed) / 1000.0
            if resized or not self._slide:
                self._slide = False
        else:
            self._started = now
            self._slide = True
            self.top.attributes("-alpha", 0.0)
            self._move(*self._frame_origin(1.0))
            self.top.deiconify()
            apply_no_focus_styles(self._hwnd)
            self._visible = True

        self._step()

    def show_command(self, name, state=None, position=None, error=False):
        """Toast for command NAME with the slide position from STATE (a
        powerpoint.state() dict or None) as the second line."""
        self.show(name, toast_detail(state), position=position, error=error)

    def _frame_origin(self, travel):
        dx, dy = slide_offset(self.position, self._px(SLIDE_DISTANCE))
        x, y = self._origin
        return int(round(x + dx * travel)), int(round(y + dy * travel))

    def _move(self, x, y):
        width, height = self._size
        if not place_no_activate(self._hwnd, x, y, width, height):
            self.top.geometry(f"{width}x{height}+{x}+{y}")

    def _step(self):
        if self._after_id is not None:
            try:
                self.root.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

        elapsed = (time.monotonic() - self._started) * 1000.0
        if toast_done(elapsed):
            self.hide()
            return
        alpha, travel = toast_frame(elapsed, self._slide)
        try:
            self.top.attributes("-alpha", alpha)
            self._move(*self._frame_origin(travel))
        except tk.TclError:
            return
        self._after_id = self.root.after(FRAME_MS, self._step)

    def hide(self):
        if self._after_id is not None:
            try:
                self.root.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        self._visible = False
        try:
            self.top.attributes("-alpha", 0.0)
            self.top.withdraw()
        except tk.TclError:
            pass

    def destroy(self):
        try:
            self.hide()
            self.top.destroy()
        except Exception:
            pass


def _rounded_rect(canvas, x1, y1, x2, y2, radius, **options):
    """Rounded rectangle on a Tk canvas (smoothed polygon)."""
    r = max(0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
    points = (
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    )
    return canvas.create_polygon(points, smooth=True, **options)
