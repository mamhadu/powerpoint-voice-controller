"""Windows 11 style user interface (sv-ttk) of PowerPoint Voice Controller.

Layout of the package (see docs/UI_ARCHITECTURE.md for the full contract):

- tokens.py      design tokens (colours, spacing, radii, type ramp); pure
- icons.py       Segoe Fluent Icons / MDL2 glyph names with a text fallback
- events.py      tiny event bus used by the App controller; pure
- theme.py       sv-ttk + Mica + ttk style names built on the tokens
- components.py  reusable widgets (Card, ToggleRow, StatusRing, ...)
- shell.py       main window: sidebar navigation + one page at a time
- app.py         non-visual application controller (engine, tray, ...)
- pages/         one module per page (home, commands, activity, ...)
"""
