"""Design tokens shared by the window, the overlay toast and the tray icon.

Pure data and helpers: no tkinter import, so everything here is unit-tested
without a display. Colours follow the Windows 11 (Fluent) palette; the accent
matches the sprites of the sv-ttk theme (Accent.TButton, switches, ...), so
custom-drawn widgets and theme widgets use the same blue.

Usage::

    from ui import tokens
    c = tokens.palette("dark")          # dict, same keys for light and dark
    c["card"], c["text_secondary"], c["listening"]
    tokens.SPACE["m"]                    # 16 (effective pixels, scale by DPI)
    tokens.TYPE_RAMP["title"]            # ("display", 28, "semibold")
"""

# ------------------------------------------------------------
# Colours
# ------------------------------------------------------------

# Keys (identical for both palettes):
#   accent            the one accent colour (buttons, selection, links, focus)
#   accent_hover      accent a little lighter/darker for hover states
#   accent_text       accent usable as text on base/card (links)
#   on_accent         text/icons drawn on the accent colour
#   base              window background (sidebar and page background)
#   layer1            subtle layer on base (hovered nav item, list rows)
#   layer2            input fields, text areas, list boxes
#   card              card surface (on base)
#   card_hover        card surface while hovered
#   border            card and control borders
#   divider           thin separator lines
#   text_primary      body text
#   text_secondary    captions, descriptions
#   text_disabled     disabled text (decorative only, no contrast promise)
#   listening         status green (listening, success)
#   paused            status amber (paused, caution)
#   idle              status grey (no device, stopped)
#   error             status red (error, not ready)
#   nav_selected      background of the selected sidebar item
#   nav_hover         background of a hovered sidebar item
#   nav_indicator     the small pill left of the selected sidebar item
#   caution_bg/_fg    info bar (update available) background/text
#   badge_bg/_fg      unread badge pill
#   meter_trough      level bar trough
#   meter_zone        level bar "speech zone" band
#   toast_bg/_fg      overlay toast background/text
#   toast_border      overlay toast outline
PALETTES = {
    "light": {
        "accent": "#005FB8",
        "accent_hover": "#1A6EC0",
        "accent_text": "#005FB8",
        "on_accent": "#FFFFFF",
        "base": "#F3F3F3",
        "layer1": "#EAEAEA",
        "layer2": "#FFFFFF",
        "card": "#FBFBFB",
        "card_hover": "#F6F6F6",
        "border": "#E0E0E0",
        "divider": "#E5E5E5",
        "text_primary": "#1B1B1B",
        "text_secondary": "#5D5D5D",
        "text_disabled": "#A0A0A0",
        "listening": "#0F7B0F",
        "paused": "#9D5D00",
        "idle": "#767676",
        "error": "#C42B1C",
        "nav_selected": "#E6E6E6",
        "nav_hover": "#EBEBEB",
        "nav_indicator": "#005FB8",
        "caution_bg": "#FFF4CE",
        "caution_fg": "#1B1B1B",
        "badge_bg": "#C42B1C",
        "badge_fg": "#FFFFFF",
        "meter_trough": "#E0E0E0",
        "meter_zone": "#C7DDF2",
        "toast_bg": "#FBFBFB",
        "toast_fg": "#1B1B1B",
        "toast_border": "#D0D0D0",
    },
    "dark": {
        "accent": "#57C8FF",
        "accent_hover": "#4CB4E8",
        "accent_text": "#57C8FF",
        "on_accent": "#000000",
        "base": "#202020",
        "layer1": "#2D2D2D",
        "layer2": "#1C1C1C",
        "card": "#2B2B2B",
        "card_hover": "#323232",
        "border": "#3A3A3A",
        "divider": "#333333",
        "text_primary": "#FFFFFF",
        "text_secondary": "#C5C5C5",
        "text_disabled": "#7A7A7A",
        "listening": "#6CCB5F",
        "paused": "#FCB900",
        "idle": "#9E9E9E",
        "error": "#FF99A4",
        "nav_selected": "#2D2D2D",
        "nav_hover": "#292929",
        "nav_indicator": "#57C8FF",
        "caution_bg": "#433519",
        "caution_fg": "#FFFFFF",
        "badge_bg": "#FF99A4",
        "badge_fg": "#000000",
        "meter_trough": "#3A3A3A",
        "meter_zone": "#2B4660",
        "toast_bg": "#2C2C2C",
        "toast_fg": "#FFFFFF",
        "toast_border": "#454545",
    },
}

THEMES = ("light", "dark")


def palette(name):
    """Palette dict for "light" or "dark" (anything else: light).

    Returns a copy, so callers may not change the shared tokens by accident.
    """
    return dict(PALETTES.get(name, PALETTES["light"]))


# Status dot of the tray icon: drawn on the taskbar, independent of the
# app theme, so it uses one vivid set (same values the app always used).
STATUS_SOLID = {
    "listening": "#2FB344",
    "paused": "#F0A020",
    "idle": "#9A9A9A",
    "error": "#E03B3B",
}

# App states (ui.app.App.state) -> palette key of their colour.
STATE_COLOR_KEYS = {
    "listening": "listening",
    "paused": "paused",
    "starting": "idle",
    "no_device": "idle",
    "not_ready": "error",
    "stopped": "idle",
    "model_missing": "paused",
}


def state_color(state, name="light"):
    """Theme colour of an App state (unknown states are grey)."""
    return PALETTES.get(name, PALETTES["light"])[
        STATE_COLOR_KEYS.get(state, "idle")
    ]


# ------------------------------------------------------------
# Spacing, radii
# ------------------------------------------------------------

# 8-pt grid in effective pixels (multiply by the DPI scale, see ui.theme.px).
SPACE = {"xxs": 4, "xs": 8, "s": 12, "m": 16, "l": 24, "xl": 32}
SPACING = (4, 8, 12, 16, 24, 32)

RADIUS = {"control": 4, "card": 8, "overlay": 8, "pill": 999}

SIDEBAR_WIDTH = 220
CONTENT_MAX_WIDTH = 880

# ------------------------------------------------------------
# Typography
# ------------------------------------------------------------

# role -> (face, size in effective pixels, weight). Face "text" is optimised
# for small sizes, "display" for large ones (Segoe UI Variable optical sizes).
TYPE_RAMP = {
    "caption": ("text", 12, "normal"),
    "body": ("text", 14, "normal"),
    "body_strong": ("text", 14, "semibold"),
    "body_large": ("text", 18, "normal"),
    "subtitle": ("display", 20, "semibold"),
    "title": ("display", 28, "semibold"),
    "display": ("display", 40, "semibold"),
}

# Candidate families, best first: (family, weight to request). Windows
# truncates family names to 31 characters, see _match_family().
_FACES = {
    ("text", "normal"): (
        ("Segoe UI Variable Text", "normal"),
        ("Segoe UI", "normal"),
    ),
    ("text", "semibold"): (
        ("Segoe UI Variable Text Semibold", "normal"),
        ("Segoe UI Semibold", "normal"),
        ("Segoe UI", "bold"),
    ),
    ("display", "normal"): (
        ("Segoe UI Variable Display", "normal"),
        ("Segoe UI", "normal"),
    ),
    ("display", "semibold"): (
        ("Segoe UI Variable Display Semibold", "normal"),
        ("Segoe UI Semibold", "normal"),
        ("Segoe UI", "bold"),
    ),
}

FALLBACK_FAMILY = "Segoe UI"
WINDOWS_FAMILY_LIMIT = 31


def _match_family(candidate, families):
    """The installed family name for CANDIDATE, or None.

    GDI reports names longer than 31 characters truncated
    ("Segoe UI Variable Display Semib"), so a truncated match counts.
    """
    if candidate in families:
        return candidate
    short = candidate[:WINDOWS_FAMILY_LIMIT]
    if len(candidate) > WINDOWS_FAMILY_LIMIT and short in families:
        return short
    return None


def font_spec(role, families, scale=1.0):
    """Tk font tuple (family, -pixels, weight) for a TYPE_RAMP role.

    FAMILIES: installed families (tkinter.font.families()); SCALE: DPI
    factor (1.0 at 96 DPI). A negative size means pixels in Tk.
    """
    face, size, weight = TYPE_RAMP.get(role, TYPE_RAMP["body"])
    families = set(families or ())
    pixels = -max(1, int(round(size * scale)))
    for candidate, tk_weight in _FACES[(face, weight)]:
        found = _match_family(candidate, families)
        if found:
            return (found, pixels, tk_weight)
    return (FALLBACK_FAMILY, pixels, "bold" if weight == "semibold" else "normal")


# ------------------------------------------------------------
# Contrast (WCAG 2.x), used by the tests and handy for new colours
# ------------------------------------------------------------

def _channel(value):
    value /= 255.0
    return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4


def relative_luminance(color):
    color = color.lstrip("#")
    r, g, b = (int(color[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast_ratio(first, second):
    a, b = relative_luminance(first), relative_luminance(second)
    lighter, darker = max(a, b), min(a, b)
    return (lighter + 0.05) / (darker + 0.05)


def mix(first, second, amount):
    """Blend two #rrggbb colours (amount 0 = first, 1 = second)."""
    amount = max(0.0, min(1.0, float(amount)))
    a, b = first.lstrip("#"), second.lstrip("#")
    out = []
    for i in (0, 2, 4):
        x, y = int(a[i:i + 2], 16), int(b[i:i + 2], 16)
        out.append(int(round(x + (y - x) * amount)))
    return "#{:02X}{:02X}{:02X}".format(*out)
