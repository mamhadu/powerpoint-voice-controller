"""Fluent icons from the Windows system icon font.

Windows 11 ships "Segoe Fluent Icons", Windows 10 "Segoe MDL2 Assets"; both
use the same code points for the glyphs below and are part of Windows, so
nothing is bundled. When neither font is installed (or Tk cannot see it)
every icon falls back to a short text label.

Usage::

    from ui import icons
    icons.glyph("mic")                       # "\\ue720"
    icons.icon_font(root, 16)                # ("Segoe Fluent Icons", -16) or None
    icons.make_label(parent, "mic", size=20, style="Card.TLabel")
    icons.text_for(root, "mic")              # glyph, or "Mic" without the font
"""
import app_log

log = app_log.get(__name__)

ICON_FONTS = ("Segoe Fluent Icons", "Segoe MDL2 Assets")

# name -> (code point, text fallback)
ICONS = {
    # navigation
    "home": ("\uE80F", "Home"),
    "commands": ("\uE8FD", "Commands"),
    "activity": ("\uE9D9", "Activity"),
    "settings": ("\uE713", "Settings"),
    "menu": ("\uE700", "Menu"),
    "back": ("\uE72B", "<"),
    "forward": ("\uE72A", ">"),
    "chevron_right": ("\uE76C", ">"),
    "chevron_left": ("\uE76B", "<"),
    "chevron_down": ("\uE70D", "v"),
    "chevron_up": ("\uE70E", "^"),
    "more": ("\uE712", "..."),
    # audio and devices
    "mic": ("\uE720", "Mic"),
    "mic_off": ("\uEC54", "Mic off"),
    "bluetooth": ("\uE702", "BT"),
    "headset": ("\uE95B", "Headset"),
    "volume": ("\uE767", "Sound"),
    "mute": ("\uE74F", "Mute"),
    "refresh": ("\uE72C", "Refresh"),
    # transport
    "play": ("\uE768", "Start"),
    "pause": ("\uE769", "Pause"),
    "stop": ("\uE71A", "Stop"),
    "next": ("\uE893", "Next"),
    "previous": ("\uE892", "Prev"),
    "slide": ("\uE786", "Slide"),
    "notes": ("\uE70B", "Notes"),
    # status
    "check": ("\uE73E", "OK"),
    "completed": ("\uE930", "OK"),
    "warning": ("\uE7BA", "!"),
    "error": ("\uE783", "X"),
    "info": ("\uE946", "i"),
    "help": ("\uE897", "?"),
    "status_circle": ("\uEA3B", "o"),
    # actions
    "search": ("\uE721", "Search"),
    "add": ("\uE710", "+"),
    "edit": ("\uE70F", "Edit"),
    "delete": ("\uE74D", "Delete"),
    "cancel": ("\uE711", "X"),
    "map": ("\uE71B", "Map"),
    "download": ("\uE896", "Download"),
    "upload": ("\uE898", "Upload"),
    "save": ("\uE74E", "Save"),
    "open_folder": ("\uE838", "Open"),
    "copy": ("\uE8C8", "Copy"),
    "clear": ("\uE894", "Clear"),
    "filter": ("\uE71C", "Filter"),
    "update": ("\uE895", "Update"),
    "keyboard": ("\uE765", "Keys"),
    "text": ("\uE8D2", "Text"),
    "document": ("\uE8A5", "Log"),
    "speech": ("\uE8BD", "Say"),
    "language": ("\uE774", "Language"),   # Segoe "Globe"
    "power": ("\uE7E8", "Power"),
    "theme": ("\uE790", "Theme"),
    "notification": ("\uEA8F", "Notify"),
    "window": ("\uE737", "Window"),
    "shield": ("\uEA18", "Safe"),
    "lightning": ("\uE945", "Fast"),
    "profile": ("\uE77B", "Profile"),
}


def names():
    return sorted(ICONS)


def glyph(name):
    """Code point of an icon ("" for an unknown name)."""
    return ICONS.get(name, ("", ""))[0]


def fallback(name):
    """Plain-text label used when no icon font is installed."""
    return ICONS.get(name, ("", name.replace("_", " ").title()))[1]


def pick_font(families):
    """First installed icon font among ICON_FONTS, or None (pure helper)."""
    families = set(families or ())
    for family in ICON_FONTS:
        if family in families:
            return family
    return None


# ------------------------------------------------------------
# Tk helpers (tkinter imported lazily: the mapping stays display-free)
# ------------------------------------------------------------

_cached_family = {}


def icon_family(widget):
    """Installed icon font family for this Tk interpreter (cached), or None."""
    key = str(widget.tk) if widget is not None else None
    if key not in _cached_family:
        try:
            from tkinter import font as tkfont

            _cached_family[key] = pick_font(tkfont.families(widget))
        except Exception:
            log.debug("icon_family failed", exc_info=True)
            _cached_family[key] = None
    return _cached_family[key]


def available(widget):
    return icon_family(widget) is not None


def icon_font(widget, size=16):
    """Font tuple for icon glyphs of SIZE effective pixels, or None."""
    family = icon_family(widget)
    if family is None:
        return None
    try:
        from ui import theme

        size = theme.px(widget, size)
    except Exception:
        log.debug("icon_font failed", exc_info=True)
        pass
    return (family, -abs(int(size)))


def text_for(widget, name):
    """Glyph when the icon font exists, else the text fallback."""
    return glyph(name) if available(widget) and glyph(name) else fallback(name)


# Font files of ICON_FONTS (in %WINDIR%\Fonts), used to render images.
ICON_FONT_FILES = ("SegoeIcons.ttf", "segmdl2.ttf")

_image_cache = {}


def icon_font_file():
    """Path of the icon font file, or None."""
    import os

    windir = os.environ.get("WINDIR", r"C:\Windows")
    for name in ICON_FONT_FILES:
        path = os.path.join(windir, "Fonts", name)
        if os.path.exists(path):
            return path
    return None


def render(name, size, color):
    """PIL RGBA image (SIZE x SIZE device pixels) of icon NAME, or None."""
    path = icon_font_file()
    if path is None or not glyph(name):
        return None
    try:
        from PIL import Image, ImageDraw, ImageFont

        font = ImageFont.truetype(path, size)
        image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.text((size / 2, size / 2), glyph(name), font=font, fill=color,
                  anchor="mm")
        return image
    except Exception:
        log.debug("render failed", exc_info=True)
        return None


def image(widget, name, size=16, color="#000000"):
    """Tk PhotoImage of icon NAME in COLOR (cached), or None.

    Use it where a glyph label cannot go, e.g. ttk.Button(image=...,
    compound="left") so a button shows an icon next to its text. Keep a
    reference to the returned image (the cache does, too).
    """
    try:
        from ui import theme

        pixels = theme.px(widget, size)
    except Exception:
        log.debug("image failed", exc_info=True)
        pixels = size
    key = (str(widget.tk) if widget is not None else None, name, pixels,
           color)
    if key in _image_cache:
        return _image_cache[key]
    picture = render(name, pixels, color)
    if picture is None:
        _image_cache[key] = None
        return None
    try:
        from PIL import ImageTk

        photo = ImageTk.PhotoImage(picture, master=widget)
    except Exception:
        log.debug("image failed", exc_info=True)
        photo = None
    _image_cache[key] = photo
    return photo


def make_label(parent, name, size=16, style=None, **options):
    """ttk.Label showing icon NAME (text fallback without the icon font).

    Extra OPTIONS go to ttk.Label (e.g. foreground=..., padding=...).
    """
    from tkinter import ttk

    font = icon_font(parent, size)
    if style is not None:
        options["style"] = style
    if font is not None and glyph(name):
        return ttk.Label(parent, text=glyph(name), font=font, **options)
    return ttk.Label(parent, text=fallback(name), **options)
