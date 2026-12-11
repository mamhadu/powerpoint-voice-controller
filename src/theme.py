"""Colour palettes, Windows theme detection and title-bar helpers."""

APPS_USE_LIGHT_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
APPS_USE_LIGHT_VALUE = "AppsUseLightTheme"

PALETTES = {
    "light": {
        "bg": "#f0f0f0", "fg": "#1a1a1a", "muted": "#555555",
        "field_bg": "#ffffff", "field_fg": "#1a1a1a",
        "button_bg": "#e1e1e1", "button_active": "#d0d0d0",
        "border": "#b5b5b5", "select_bg": "#0078d4", "select_fg": "#ffffff",
        "log_bg": "#ffffff", "log_fg": "#1e1e1e",
        "log_recognized": "#0b5cad", "log_command": "#1a7f2e",
        "log_error": "#c0392b",
        "trough": "#d9d9d9", "zone": "#c3d9f0", "indicator_outline": "#555555",
        "banner_bg": "#fff4ce", "banner_fg": "#3b3000",
        "overlay_bg": "#202020", "overlay_fg": "#ffffff",
    },
    "dark": {
        "bg": "#202124", "fg": "#e8eaed", "muted": "#9aa0a6",
        "field_bg": "#2b2d31", "field_fg": "#e8eaed",
        "button_bg": "#3a3d42", "button_active": "#4a4e54",
        "border": "#555a60", "select_bg": "#3b78c4", "select_fg": "#ffffff",
        "log_bg": "#1e1e1e", "log_fg": "#d4d4d4",
        "log_recognized": "#9cdcfe", "log_command": "#6ad66a",
        "log_error": "#f48771",
        "trough": "#33363b", "zone": "#2f4a66", "indicator_outline": "#888888",
        "banner_bg": "#4a4020", "banner_fg": "#fbeebd",
        "overlay_bg": "#2b2d31", "overlay_fg": "#ffffff",
    },
}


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
        pass
    return False


def toplevel_hwnd(widget):
    """Real top-level window handle of a Tk widget (best effort, else 0)."""
    try:
        import ctypes

        wid = widget.winfo_id()
        return ctypes.windll.user32.GetParent(wid) or wid
    except Exception:
        return 0


def apply_ttk_theme(style, root, colors):
    """Configure ttk (clam) and classic Tk option defaults with `colors`."""
    style.theme_use("clam")
    c = colors

    style.configure(".", background=c["bg"], foreground=c["fg"],
                    fieldbackground=c["field_bg"], bordercolor=c["border"],
                    lightcolor=c["bg"], darkcolor=c["bg"],
                    troughcolor=c["trough"], focuscolor=c["bg"],
                    insertcolor=c["fg"], selectbackground=c["select_bg"],
                    selectforeground=c["select_fg"])
    style.configure("TFrame", background=c["bg"])
    style.configure("TLabel", background=c["bg"], foreground=c["fg"])
    style.configure("Muted.TLabel", background=c["bg"], foreground=c["muted"])
    style.configure("TLabelframe", background=c["bg"], bordercolor=c["border"])
    style.configure("TLabelframe.Label", background=c["bg"],
                    foreground=c["fg"])
    style.configure("TButton", background=c["button_bg"], foreground=c["fg"],
                    bordercolor=c["border"], padding=(10, 4))
    style.map("TButton",
              background=[("disabled", c["bg"]),
                          ("pressed", c["button_active"]),
                          ("active", c["button_active"])],
              foreground=[("disabled", c["muted"])])
    style.configure("TCheckbutton", background=c["bg"], foreground=c["fg"],
                    indicatorbackground=c["field_bg"],
                    indicatorforeground=c["fg"])
    style.map("TCheckbutton",
              background=[("active", c["bg"])],
              indicatorbackground=[("selected", c["field_bg"]),
                                   ("active", c["field_bg"])],
              foreground=[("disabled", c["muted"])])
    style.configure("TNotebook", background=c["bg"], bordercolor=c["border"])
    style.configure("TNotebook.Tab", background=c["button_bg"],
                    foreground=c["fg"], padding=(12, 4))
    style.map("TNotebook.Tab",
              background=[("selected", c["bg"]), ("active", c["button_active"])],
              foreground=[("selected", c["fg"])])
    style.configure("TCombobox", fieldbackground=c["field_bg"],
                    background=c["button_bg"], foreground=c["field_fg"],
                    arrowcolor=c["fg"], bordercolor=c["border"],
                    selectbackground=c["field_bg"],
                    selectforeground=c["field_fg"])
    style.map("TCombobox",
              fieldbackground=[("readonly", c["field_bg"])],
              foreground=[("readonly", c["field_fg"])],
              background=[("active", c["button_active"])])
    style.configure("TEntry", fieldbackground=c["field_bg"],
                    foreground=c["field_fg"])
    style.configure("TScrollbar", background=c["button_bg"],
                    troughcolor=c["trough"], bordercolor=c["border"],
                    arrowcolor=c["fg"])
    style.map("TScrollbar", background=[("active", c["button_active"])])
    style.configure("Error.TLabel", background=c["bg"],
                    foreground=c["log_error"])
    style.configure("Ok.TLabel", background=c["bg"],
                    foreground=c["log_command"])
    style.configure("Banner.TFrame", background=c["banner_bg"])
    style.configure("Banner.TLabel", background=c["banner_bg"],
                    foreground=c["banner_fg"])

    root.configure(background=c["bg"])
    # Drop-down list of comboboxes created from now on.
    root.option_add("*TCombobox*Listbox.background", c["field_bg"])
    root.option_add("*TCombobox*Listbox.foreground", c["field_fg"])
    root.option_add("*TCombobox*Listbox.selectBackground", c["select_bg"])
    root.option_add("*TCombobox*Listbox.selectForeground", c["select_fg"])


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
        pass
