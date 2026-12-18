"""Windows theme detection, title-bar helpers and the legacy colour dict.

The design tokens live in ui/tokens.py and the ttk styling in ui/theme.py;
this module keeps the display-free helpers shared by the dialogs.
"""
import app_log

log = app_log.get(__name__)

APPS_USE_LIGHT_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
APPS_USE_LIGHT_VALUE = "AppsUseLightTheme"

def _legacy_palette(name):
    """Flat colour dict (old key names) built from the design tokens.

    Still used by the Toplevel dialogs (model download, command editor,
    profile import) for their classic Tk widgets.
    """
    from ui import tokens

    t = tokens.PALETTES[name]
    return {
        "bg": t["base"], "fg": t["text_primary"],
        "muted": t["text_secondary"],
        "field_bg": t["layer2"], "field_fg": t["text_primary"],
        "button_bg": t["card"], "button_active": t["nav_hover"],
        "border": t["border"], "select_bg": t["accent"],
        "select_fg": t["on_accent"],
        "log_bg": t["layer2"], "log_fg": t["text_primary"],
        "log_recognized": t["accent_text"], "log_command": t["listening"],
        "log_error": t["error"],
        "trough": t["meter_trough"], "zone": t["meter_zone"],
        "indicator_outline": t["text_secondary"],
        "banner_bg": t["caution_bg"], "banner_fg": t["caution_fg"],
        "overlay_bg": t["toast_bg"], "overlay_fg": t["toast_fg"],
    }


PALETTES = {name: _legacy_palette(name) for name in ("light", "dark")}


def palette(name):
    """Palette for 'light' or 'dark' (anything else falls back to light)."""
    return PALETTES.get(name, PALETTES["light"])


def read_apps_use_light_theme():
    """Value of the AppsUseLightTheme registry entry (1 = light, 0 = dark)."""
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPS_USE_LIGHT_KEY) as key:
        value, _kind = winreg.QueryValueEx(key, APPS_USE_LIGHT_VALUE)
    return int(value)


def system_theme_is_dark(reader=read_apps_use_light_theme):
    """True when Windows apps use the dark theme; False on any error."""
    try:
        return reader() == 0
    except Exception:
        log.debug("system_theme_is_dark failed", exc_info=True)
        return False


def resolve_theme(setting, reader=read_apps_use_light_theme):
    """Map the 'system' / 'light' / 'dark' setting to 'light' or 'dark'."""
    if setting == "dark":
        return "dark"
    if setting == "light":
        return "light"
    return "dark" if system_theme_is_dark(reader) else "light"


def set_dark_title_bar(hwnd, dark):
    """Switch the Windows title bar to dark/light (best effort)."""
    try:
        import ctypes

        value = ctypes.c_int(1 if dark else 0)
        dwm = ctypes.windll.dwmapi
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, old)
            if dwm.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), attribute,
                ctypes.byref(value), ctypes.sizeof(value),
            ) == 0:
                return True
    except Exception:
        log.debug("set_dark_title_bar failed", exc_info=True)
        pass
    return False


def toplevel_hwnd(widget):
    """Real top-level window handle of a Tk widget (best effort, else 0)."""
    try:
        import ctypes

        wid = widget.winfo_id()
        return ctypes.windll.user32.GetParent(wid) or wid
    except Exception:
        log.debug("toplevel_hwnd failed", exc_info=True)
        return 0


def restyle_combobox_popdown(combobox, colors):
    """Recolour the already-created drop-down list of a ttk Combobox."""
    try:
        popdown = str(combobox.tk.call("ttk::combobox::PopdownWindow",
                                       str(combobox)))
        combobox.tk.call(
            f"{popdown}.f.l", "configure",
            "-background", colors["field_bg"],
            "-foreground", colors["field_fg"],
            "-selectbackground", colors["select_bg"],
            "-selectforeground", colors["select_fg"],
        )
    except Exception:
        log.debug("restyle_combobox_popdown failed", exc_info=True)
        pass
