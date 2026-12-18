"""System tray icon (pystray). Callbacks run on the tray thread.

The controller never touches Tk: every menu action is handed to the
callables given by the GUI, which marshal them onto the Tk thread.
"""
import threading

import app_log
import gui_logic
from ui import tokens

log = app_log.get(__name__)


def make_tray_image(base, color, size=64):
    """Copy of the app icon (PIL image) with a status dot in the corner."""
    from PIL import Image, ImageDraw

    image = base.convert("RGBA").resize((size, size), Image.LANCZOS)
    draw = ImageDraw.Draw(image)
    dot = int(size * 0.44)
    pad = 1
    box = (size - dot - pad, size - dot - pad, size - pad - 1, size - pad - 1)
    draw.ellipse(box, fill=color, outline="#ffffff", width=max(2, size // 24))
    return image


def load_base_icon():
    from PIL import Image

    return Image.open(gui_logic.asset_path("icon.png")).convert("RGBA")


class TrayController:
    def __init__(self, title, callbacks, state_getters):
        """callbacks: toggle_window, toggle_voice, toggle_listening, quit
        (called on the tray thread). state_getters: window_visible,
        voice_enabled, listening, can_pause (called on the tray thread)."""
        import pystray

        self._base = load_base_icon()
        self._color = tokens.STATUS_SOLID["idle"]
        self._thread = None
        cb, st = callbacks, state_getters

        menu = pystray.Menu(
            pystray.MenuItem(
                lambda _i: "Hide window" if st["window_visible"]()
                else "Show window",
                lambda _i, _x=None: cb["toggle_window"](),
                default=True,
            ),
            pystray.MenuItem(
                lambda _i: "Resume voice (F8)" if not st["voice_enabled"]()
                else "Pause voice (F8)",
                lambda _i, _x=None: cb["toggle_voice"](),
                enabled=lambda _i: st["can_pause"](),
            ),
            pystray.MenuItem(
                lambda _i: "Stop listening" if st["listening"]()
                else "Start listening",
                lambda _i, _x=None: cb["toggle_listening"](),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda _i, _x=None: cb["quit"]()),
        )
        self.icon = pystray.Icon(
            "PowerPointVoiceController",
            make_tray_image(self._base, self._color),
            title,
            menu,
        )

    def start(self):
        self._thread = threading.Thread(
            target=self.icon.run, name="tray", daemon=True
        )
        self._thread.start()

    def update(self, color, title):
        """Refresh the dot colour and tooltip (cheap no-op when unchanged).

        COLOR: a tokens.STATUS_SOLID value (gui_logic.app_state_tray_color).
        """
        try:
            if color != self._color:
                self._color = color
                self.icon.icon = make_tray_image(self._base, color)
            if title != self.icon.title:
                self.icon.title = title
        except Exception:
            log.debug("TrayController.update failed", exc_info=True)
            pass

    def refresh_menu(self):
        try:
            self.icon.update_menu()
        except Exception:
            log.debug("TrayController.refresh_menu failed", exc_info=True)
            pass

    def stop(self):
        try:
            self.icon.stop()
        except Exception:
            log.debug("TrayController.stop failed", exc_info=True)
            pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)
