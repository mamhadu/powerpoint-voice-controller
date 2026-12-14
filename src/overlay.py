"""Small on-screen flash that never takes keyboard focus.

The engine only executes commands while a PowerPoint window is in the
foreground, so this window must not be activated: it is created with
WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT (click-through)
and is shown without activation.
"""
import time
import tkinter as tk

import gui_logic
from ui import tokens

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

FADE_STEP_MS = 40


def no_focus_ex_style(current):
    """Extended window style with the no-focus, click-through flags added."""
    return current | NO_FOCUS_STYLES


def apply_no_focus_styles(hwnd):
    """Add the no-focus styles to a window (best effort, Windows only)."""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        current = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, no_focus_ex_style(current))
        user32.SetWindowPos(
            hwnd, 0, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        return True
    except Exception:
        return False


def show_topmost_no_activate(hwnd):
    try:
        import ctypes

        ctypes.windll.user32.SetWindowPos(
            hwnd, HWND_TOPMOST, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
    except Exception:
        pass


class FlashOverlay:
    """Borderless, always-on-top, click-through label near the top-right."""

    def __init__(self, root, colors):
        self.root = root
        self._after_id = None
        self._started = 0.0
        self._hwnd = 0

        top = tk.Toplevel(root)
        top.withdraw()
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.attributes("-alpha", 0.0)       # makes the window layered
        self.top = top

        self.label = tk.Label(
            top, text="", font=self._font(), padx=22, pady=10,
        )
        self.label.pack()
        self.set_colors(colors)

        top.update_idletasks()
        self._hwnd = self._real_hwnd()
        apply_no_focus_styles(self._hwnd)

    def _real_hwnd(self):
        try:
            import ctypes

            wid = self.top.winfo_id()
            return ctypes.windll.user32.GetParent(wid) or wid
        except Exception:
            return 0

    def _font(self):
        try:
            from ui import theme as ui_theme

            return ui_theme.font_tuple("subtitle", self.root)
        except Exception:
            return tokens.font_spec("subtitle", ())

    def set_colors(self, colors):
        """COLORS: a token palette (ui.tokens.palette()); the old flat dict
        with overlay_bg/overlay_fg keys is accepted too."""
        background = colors.get("toast_bg") or colors["overlay_bg"]
        foreground = colors.get("toast_fg") or colors["overlay_fg"]
        self.label.config(background=background, foreground=foreground)
        self.top.config(background=background)

    def show(self, text):
        """Flash `text`; it fades out after about a second."""
        self.label.config(text=text)
        self.top.update_idletasks()

        width = self.top.winfo_reqwidth()
        x = max(0, self.top.winfo_screenwidth() - width - 24)
        self.top.geometry(f"+{x}+48")

        self.top.attributes("-alpha", gui_logic.flash_alpha(0))
        self.top.deiconify()
        apply_no_focus_styles(self._hwnd)
        show_topmost_no_activate(self._hwnd)

        self._started = time.monotonic()
        if self._after_id is not None:
            self.root.after_cancel(self._after_id)
        self._after_id = self.root.after(FADE_STEP_MS, self._tick)

    def _tick(self):
        self._after_id = None
        alpha = gui_logic.flash_alpha(time.monotonic() - self._started)

        if alpha <= 0.0:
            self.top.withdraw()
            return

        self.top.attributes("-alpha", alpha)
        self._after_id = self.root.after(FADE_STEP_MS, self._tick)

    def destroy(self):
        try:
            if self._after_id is not None:
                self.root.after_cancel(self._after_id)
            self.top.destroy()
        except Exception:
            pass
