"""Sun Valley (sv-ttk) theme, Mica and the app's ttk styles.

Call order (done by ui.app / ui.shell, pages never need to):

    ui.theme.init_dpi_awareness()        # before tk.Tk()
    root = tk.Tk()
    ui.theme.apply(root, "dark")         # again on every theme switch

Pages use the style names below (constants or the literal strings), the
named fonts from font(role), px() for DPI-scaled pixel sizes and palette()
for colours of custom-drawn (Canvas) widgets.

Style catalogue (each label/button style also exists with a "Card." prefix
for widgets placed on a Card, e.g. "Card.Caption.TLabel", "Card.TButton",
"Card.Switch.TCheckbutton"):

  Frames   TFrame (base), Sidebar.TFrame, Content.TFrame, CardBody.TFrame,
           InfoBar.TFrame, Nav.TFrame, NavHover.TFrame, NavSelected.TFrame
  Labels   TLabel, Secondary.TLabel (alias Muted.TLabel), Caption.TLabel,
           BodyStrong.TLabel, BodyLarge.TLabel, Subtitle.TLabel,
           Title.TLabel, Display.TLabel, Accent.TLabel, Success.TLabel
           (alias Ok.TLabel), Warning.TLabel, Error.TLabel, InfoBar.TLabel,
           Nav.TLabel, NavHover.TLabel, NavSelected.TLabel, Icon.TLabel
  Buttons  TButton, Accent.TButton (sv-ttk), Big.Accent.TButton,
           Big.TButton, Toolbutton (flat, sv-ttk), Icon.Toolbutton
  Toggles  Switch.TCheckbutton (sv-ttk), TCheckbutton, TRadiobutton
"""
import sys
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

import app_log
import theme as win_theme
from ui import tokens

log = app_log.get(__name__)

CARD_WIDGET_STYLES = (
    "TButton", "Accent.TButton", "Big.Accent.TButton", "Big.TButton",
    "Toolbutton", "Icon.Toolbutton", "Switch.TCheckbutton", "TCheckbutton",
    "TRadiobutton", "TCombobox", "TEntry", "TSpinbox", "Horizontal.TScale",
    "TProgressbar", "Horizontal.TProgressbar", "TSeparator",
)

# sv-ttk named fonts -> our type ramp role
_SV_FONTS = {
    "SunValleyCaptionFont": "caption",
    "SunValleyBodyFont": "body",
    "SunValleyBodyStrongFont": "body_strong",
    "SunValleyBodyLargeFont": "body_large",
    "SunValleySubtitleFont": "subtitle",
    "SunValleyTitleFont": "title",
    "SunValleyTitleLargeFont": "display",
}

_state = {
    "name": "light",
    "palette": tokens.palette("light"),
    "scale": None,
    "fonts": {},
    "sv_loaded": False,
}


# ------------------------------------------------------------
# DPI
# ------------------------------------------------------------

def init_dpi_awareness():
    """Make the process DPI aware (crisp text). Call before tk.Tk()."""
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # system aware
        except Exception:
            log.debug("init_dpi_awareness failed", exc_info=True)
            ctypes.windll.user32.SetProcessDPIAware()
        return True
    except Exception:
        log.debug("init_dpi_awareness failed", exc_info=True)
        return False


def scale(widget=None):
    """DPI factor of the display (1.0 at 96 DPI, 1.5 at 144 DPI)."""
    if _state["scale"] is None and widget is not None:
        try:
            _state["scale"] = max(1.0, widget.winfo_fpixels("1i") / 96.0)
        except tk.TclError:
            return 1.0
    return _state["scale"] or 1.0


def px(widget, value):
    """Effective pixels (tokens.SPACE, sizes) to device pixels."""
    return round(value * scale(widget))


# ------------------------------------------------------------
# Fonts
# ------------------------------------------------------------

def font(role):
    """Name of the named font for a TYPE_RAMP role ("title", "caption"...).

    Usable as font=... on any Tk/ttk widget or Canvas text item. Before
    apply() it returns a plain tuple.
    """
    name = _state["fonts"].get(role)
    if name:
        return name
    return tokens.font_spec(role, ())


def font_tuple(role, widget=None):
    """(family, -pixels, weight) for ROLE, e.g. for PIL or overlays."""
    families = tkfont.families(widget) if widget is not None else ()
    return tokens.font_spec(role, families, scale(widget))


def _create_fonts(root):
    families = tkfont.families(root)
    factor = scale(root)
    for role in tokens.TYPE_RAMP:
        family, size, weight = tokens.font_spec(role, families, factor)
        name = f"PPVC{role.title().replace('_', '')}Font"
        try:
            tkfont.nametofont(name, root).configure(
                family=family, size=size, weight=weight)
        except tk.TclError:
            # Keep the Font object: tkinter deletes the named font when the
            # object that created it is garbage collected.
            _state.setdefault("font_objects", []).append(tkfont.Font(
                root, name=name, family=family, size=size, weight=weight))
        _state["fonts"][role] = name

    # Make sv-ttk's own fonts follow the type ramp (and the DPI scale: the
    # theme defines them in unscaled pixels).
    for sv_name, role in _SV_FONTS.items():
        family, size, weight = tokens.font_spec(role, families, factor)
        try:
            tkfont.nametofont(sv_name, root).configure(
                family=family, size=size, weight=weight)
        except tk.TclError:
            pass
    for default in ("TkDefaultFont", "TkTextFont", "TkMenuFont",
                    "TkHeadingFont"):
        family, size, weight = tokens.font_spec("body", families, factor)
        try:
            tkfont.nametofont(default, root).configure(
                family=family, size=size)
        except tk.TclError:
            pass


# ------------------------------------------------------------
# Theme
# ------------------------------------------------------------

def current():
    """"light" or "dark" (the theme last applied)."""
    return _state["name"]


def palette():
    """Token palette of the current theme (a copy)."""
    return dict(_state["palette"])


def _load_sv_ttk(root):
    """Load sv-ttk once and take over its colour hook. Returns success."""
    if _state["sv_loaded"]:
        return True
    try:
        import sv_ttk

        sv_ttk._load_theme(ttk.Style(root))
    except Exception as exc:
        log.warning("_load_sv_ttk failed", exc_info=True)
        print(f"[WARNING] Sun Valley theme unavailable ({exc}); "
              "using the built-in ttk theme.")
        return False
    # sv-ttk recolours "." and calls tk_setPalette on <<ThemeChanged>>. The
    # palette call writes -background/-foreground into every ttk.Label (and
    # the option database), which would defeat the Card./Caption. styles.
    # apply() configures the same things from the tokens instead.
    root.tk.eval("proc configure_colors {} {}")
    _state["sv_loaded"] = True
    return True


def _set_sv_colors(root, name, c):
    ns = "sv_dark" if name == "dark" else "sv_light"
    for key, value in (("-bg", c["base"]), ("-fg", c["text_primary"]),
                       ("-disfg", c["text_disabled"])):
        try:
            root.tk.call("set", f"ttk::theme::{ns}::colors({key})", value)
        except tk.TclError:
            pass


def apply(root, name):
    """Apply the "light" or "dark" theme to ROOT and all ttk styles.

    Safe to call repeatedly (live switching). Returns the token palette.
    """
    name = "dark" if name == "dark" else "light"
    c = tokens.palette(name)
    _state["name"], _state["palette"] = name, c
    scale(root)

    style = ttk.Style(root)
    if _load_sv_ttk(root):
        _set_sv_colors(root, name, c)
        try:
            style.theme_use(f"sun-valley-{name}")
        except tk.TclError:
            style.theme_use("clam")
    else:
        style.theme_use("clam")

    _create_fonts(root)
    _configure_styles(style, c)
    _configure_option_db(root, c)

    try:
        root.configure(background=c["base"])
    except tk.TclError:
        pass
    _restyle_existing(root)
    apply_window_effects(root, name == "dark")
    return c


def _restyle_existing(widget):
    """Recolour the drop-down lists of existing comboboxes (new ones use the
    option database)."""
    for child in widget.winfo_children():
        if isinstance(child, ttk.Combobox):
            restyle_combobox_popdown(child)
        _restyle_existing(child)


def restyle_combobox_popdown(combobox):
    """Recolour the already-created drop-down list of a ttk Combobox."""
    c = palette()
    try:
        popdown = str(combobox.tk.call("ttk::combobox::PopdownWindow",
                                       str(combobox)))
        combobox.tk.call(
            f"{popdown}.f.l", "configure",
            "-background", c["layer2"], "-foreground", c["text_primary"],
            "-selectbackground", c["accent"],
            "-selectforeground", c["on_accent"],
        )
    except tk.TclError:
        log.debug("Combobox list not restyled", exc_info=True)


def _configure_styles(style, c):
    f = _state["fonts"]
    base, card = c["base"], c["card"]

    style.configure(
        ".", background=base, foreground=c["text_primary"],
        troughcolor=base, focuscolor=c["accent"],
        selectbackground=c["accent"], selectforeground=c["on_accent"],
        insertwidth=1, insertcolor=c["text_primary"],
        fieldbackground=c["layer2"], font=f.get("body"),
        borderwidth=0, relief="flat",
    )
    style.map(".", foreground=[("disabled", c["text_disabled"])])

    for name in ("TFrame", "Sidebar.TFrame", "Content.TFrame", "Nav.TFrame"):
        style.configure(name, background=base)
    style.configure("CardBody.TFrame", background=card)
    style.configure("InfoBar.TFrame", background=c["caution_bg"])
    style.configure("NavHover.TFrame", background=c["nav_hover"])
    style.configure("NavSelected.TFrame", background=c["nav_selected"])

    labels = {
        "TLabel": dict(foreground=c["text_primary"], font=f.get("body")),
        "Secondary.TLabel": dict(foreground=c["text_secondary"]),
        "Muted.TLabel": dict(foreground=c["text_secondary"]),
        "Caption.TLabel": dict(foreground=c["text_secondary"],
                               font=f.get("caption")),
        "BodyStrong.TLabel": dict(font=f.get("body_strong")),
        "BodyLarge.TLabel": dict(font=f.get("body_large")),
        "Subtitle.TLabel": dict(font=f.get("subtitle")),
        "Title.TLabel": dict(font=f.get("title")),
        "Display.TLabel": dict(font=f.get("display")),
        "Accent.TLabel": dict(foreground=c["accent_text"]),
        "Success.TLabel": dict(foreground=c["listening"]),
        "Ok.TLabel": dict(foreground=c["listening"]),
        "Warning.TLabel": dict(foreground=c["paused"]),
        "Error.TLabel": dict(foreground=c["error"]),
        "Icon.TLabel": dict(foreground=c["text_primary"]),
    }
    for name, options in labels.items():
        style.configure(name, background=base, **options)
        style.configure(f"Card.{name}", background=card)
    style.configure("InfoBar.TLabel", background=c["caution_bg"],
                    foreground=c["caution_fg"])
    style.configure("Nav.TLabel", background=base,
                    foreground=c["text_primary"])
    style.configure("NavHover.TLabel", background=c["nav_hover"],
                    foreground=c["text_primary"])
    style.configure("NavSelected.TLabel", background=c["nav_selected"],
                    foreground=c["text_primary"])

    style.configure("Big.Accent.TButton", font=f.get("body_strong"),
                    padding=(24, 10, 24, 11))
    style.configure("Big.TButton", font=f.get("body_strong"),
                    padding=(24, 10, 24, 11))
    style.configure("Icon.Toolbutton", padding=(6, 4))
    for name in CARD_WIDGET_STYLES:
        style.configure(f"Card.{name}", background=card)
    style.configure("InfoBar.TButton", background=c["caution_bg"])

    # Treeview rows follow the type ramp and the DPI scale.
    try:
        row = tkfont.Font(font=f.get("body")).metrics("linespace")
        style.configure("Treeview", rowheight=int(row * 1.8))
    except Exception:
        log.debug("_configure_styles failed", exc_info=True)
        pass


def _configure_option_db(root, c):
    """Colours for classic Tk widgets created from now on."""
    prio = "widgetDefault"
    entries = {
        "*Toplevel.background": c["base"],
        "*Frame.background": c["base"],
        "*Label.background": c["base"],
        "*Label.foreground": c["text_primary"],
        "*Canvas.background": c["base"],
        "*Canvas.highlightThickness": 0,
        "*Text.background": c["layer2"],
        "*Text.foreground": c["text_primary"],
        "*Text.insertBackground": c["text_primary"],
        "*Text.selectBackground": c["accent"],
        "*Text.selectForeground": c["on_accent"],
        "*Text.highlightBackground": c["border"],
        "*Text.highlightColor": c["accent"],
        "*Listbox.background": c["layer2"],
        "*Listbox.foreground": c["text_primary"],
        "*Listbox.selectBackground": c["accent"],
        "*Listbox.selectForeground": c["on_accent"],
        "*Listbox.highlightBackground": c["border"],
        "*Listbox.highlightColor": c["accent"],
        "*TCombobox*Listbox.background": c["layer2"],
        "*TCombobox*Listbox.foreground": c["text_primary"],
        "*TCombobox*Listbox.selectBackground": c["accent"],
        "*TCombobox*Listbox.selectForeground": c["on_accent"],
        "*Menu.background": c["layer2"],
        "*Menu.foreground": c["text_primary"],
        "*Menu.activeBackground": c["accent"],
        "*Menu.activeForeground": c["on_accent"],
    }
    for key, value in entries.items():
        root.option_add(key, value, prio)


def style_classic(widget, role="field"):
    """Recolour an existing classic Tk widget (Text, Listbox, Canvas, Frame).

    ROLE: "field" (layer2, inputs and logs), "base" or "card" background.
    Call it again from on_theme_changed().
    """
    c = _state["palette"]
    bg = {"field": c["layer2"], "base": c["base"], "card": c["card"]}.get(
        role, c["layer2"])
    options = {
        "background": bg, "foreground": c["text_primary"],
        "insertbackground": c["text_primary"],
        "selectbackground": c["accent"], "selectforeground": c["on_accent"],
        "highlightbackground": c["border"], "highlightcolor": c["accent"],
    }
    for key, value in options.items():
        try:
            widget.configure(**{key: value})
        except tk.TclError:
            pass
    if isinstance(widget, ttk.Combobox):
        restyle_combobox_popdown(widget)


# ------------------------------------------------------------
# Window effects (dark title bar, Mica)
# ------------------------------------------------------------

def windows_build():
    try:
        return sys.getwindowsversion().build
    except Exception:
        log.debug("windows_build failed", exc_info=True)
        return 0


def mica_supported():
    return windows_build() >= 22000


def apply_window_effects(window, dark):
    """Dark/light title bar and Mica backdrop (Windows 11), best effort.

    Tk paints the whole client area itself, so Mica shows in the title bar
    and window frame; the content uses the token "base" colour, which
    matches the Mica tint. Returns True when Mica was applied.
    """
    try:
        window.update_idletasks()
    except tk.TclError:
        return False
    hwnd = win_theme.toplevel_hwnd(window)
    if not hwnd:
        return False
    win_theme.set_dark_title_bar(hwnd, dark)
    if not mica_supported():
        return False
    try:
        import ctypes

        import pywinstyles

        pywinstyles.apply_style(hwnd, "mica")
        # Windows 11 22H2+: DWMWA_SYSTEMBACKDROP_TYPE (38) = DWMSBT_MAINWINDOW.
        value = ctypes.c_int(2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 38, ctypes.byref(value),
            ctypes.sizeof(value))
        win_theme.set_dark_title_bar(hwnd, dark)
        return True
    except Exception:
        log.debug("apply_window_effects failed", exc_info=True)
        return False
