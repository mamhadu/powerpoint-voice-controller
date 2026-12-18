"""Reusable widgets for the pages (themable, dependency-light).

Every widget here re-reads the design tokens when the theme changes: the
shell calls refresh_theme() after ui.theme.apply(), which calls
on_theme_changed() on each live component (and page).

Surfaces: a widget placed directly on a page sits on the "base" colour; a
widget inside Card.body sits on the "card" colour. Components that draw on
a Canvas take ``surface="base" | "card"`` so their background matches; ttk
widgets inside a card use the "Card." styles (see ui/theme.py).

Catalogue (details in docs/UI_ARCHITECTURE.md):

    Page(parent, app)                    base class of every page
    ScrollFrame(parent)                  .body scrolls vertically
    Card(parent, padding=16)             .body is the content frame
    SectionHeader(parent, text, ...)     heading above a group of cards
    ToggleRow(parent, settings, attr, title, description, on_change)
    IconButton(parent, icon, command, text=None, surface="base")
    PrimaryButton(parent, text, command, icon=None, hint=None)
    Badge(parent, count=0, surface="base")
    StatusDot(parent, size=10, surface="base")
    StatusRing(parent, size=168, surface="card")
    LevelBar(parent, height=10, surface="card")
    EmptyState(parent, icon, title, text="", surface="base")
    InfoBar(parent, text, actions=(), on_close=None)
"""
import math
import time
import tkinter as tk
import weakref
from tkinter import ttk
from typing import ClassVar

import app_log
import gui_logic
from ui import icons, layout, tokens
from ui import theme as ui_theme

log = app_log.get(__name__)

_themed = weakref.WeakSet()


def refresh_theme():
    """Call on_theme_changed() on every live component (after theme.apply)."""
    for widget in list(_themed):
        try:
            if widget.winfo_exists():
                widget.on_theme_changed()
        except Exception as exc:
            log.warning("refresh_theme failed", exc_info=True)
            print(f"[ERROR] Theme refresh of {widget!r} failed: {exc}")


class Themed:
    """Mixin: registers the widget for refresh_theme()."""

    def _register_theme(self):
        _themed.add(self)

    def on_theme_changed(self):
        pass


def surface_color(surface):
    """Background colour of a surface name ("base", "card", "layer2")."""
    c = ui_theme.palette()
    return c.get(surface, c["base"])


def card_style(style, surface):
    """"Card."-prefixed ttk style when SURFACE is "card"."""
    return f"Card.{style}" if surface == "card" else style


def rounded_rect(canvas, x1, y1, x2, y2, radius, **options):
    """Smooth polygon approximating a rounded rectangle on a Canvas."""
    r = max(0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
    points = (
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    )
    return canvas.create_polygon(points, smooth=True, **options)


# ------------------------------------------------------------
# Page base class
# ------------------------------------------------------------

class Page(ttk.Frame, Themed):
    """Base class of a page. Subclasses build their widgets in __init__.

    Interface used by the shell:
      __init__(parent, app)   build widgets; may subscribe to app events
      on_show()               page became visible (start timers/animations)
      on_hide()               page was hidden (stop them)
      on_theme_changed()      theme switched (recolour Canvas/classic widgets)
      destroy()               unsubscribes everything subscribed via
                              self.subscribe() and stops self.every() timers

    Helpers: self.subscribe(event, callback), self.every(ms, callback)
    (only runs while the page is visible), self.px(n), self.palette().
    """

    title = ""

    def __init__(self, parent, app, **options):
        options.setdefault("style", "Content.TFrame")
        super().__init__(parent, **options)
        self.app = app
        self.visible = False
        self._subscriptions = []
        self._timers = []          # [ms, callback, after_id]
        self._register_theme()

    def subscribe(self, event, callback):
        sub = self.app.subscribe(event, callback)
        self._subscriptions.append(sub)
        return sub

    def every(self, ms, callback):
        """Call CALLBACK every MS milliseconds while the page is visible."""
        timer = [ms, callback, None]
        self._timers.append(timer)
        if self.visible:
            self._schedule(timer)
        return timer

    def _schedule(self, timer):
        def tick():
            timer[2] = None
            if not self.visible:
                return
            try:
                timer[1]()
            except Exception as exc:
                log.warning("Page._schedule.tick failed", exc_info=True)
                print(f"[ERROR] {type(self).__name__} timer: {exc}")
            if self.visible:
                self._schedule(timer)
        timer[2] = self.after(timer[0], tick)

    def _cancel_timers(self):
        for timer in self._timers:
            if timer[2] is not None:
                try:
                    self.after_cancel(timer[2])
                except tk.TclError:
                    pass
                timer[2] = None

    def show(self):
        self.visible = True
        for timer in self._timers:
            if timer[2] is None:
                self._schedule(timer)
        self.on_show()

    def hide(self):
        self.visible = False
        self._cancel_timers()
        self.on_hide()

    def on_show(self):
        pass

    def on_hide(self):
        pass

    def px(self, value):
        return ui_theme.px(self, value)

    @staticmethod
    def palette():
        return ui_theme.palette()

    def destroy(self):
        self.visible = False
        self._cancel_timers()
        for sub in self._subscriptions:
            sub.cancel()
        self._subscriptions = []
        super().destroy()


# ------------------------------------------------------------
# Layout helpers
# ------------------------------------------------------------

def set_overlay_scrollbar(scrollbar, first, last):
    """yscrollcommand helper: show SCROLLBAR (placed over the right edge of
    its parent) only when the view does not cover everything."""
    if float(first) <= 0.0 and float(last) >= 1.0:
        if scrollbar.winfo_manager():
            scrollbar.place_forget()
    elif not scrollbar.winfo_manager():
        scrollbar.place(relx=1.0, rely=0.0, relheight=1.0, anchor="ne")
        scrollbar.lift()
    scrollbar.set(first, last)


class ScrollFrame(ttk.Frame, Themed):
    """Vertically scrolling container; put children into .body.

    The scrollbar only appears when the content is taller than the view.
    It floats over the right edge (inside the page padding) instead of
    taking a grid column, so showing or hiding it never changes the width
    of .body: otherwise text wrapped to that width could make the scrollbar
    toggle forever. The mouse wheel scrolls while the pointer is over the
    frame.
    """

    def __init__(self, parent, surface="base", **options):
        options.setdefault("style", "Content.TFrame")
        super().__init__(parent, **options)
        self.surface = surface
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0,
                                background=surface_color(surface))
        self.scrollbar = ttk.Scrollbar(self, orient="vertical",
                                       command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self._on_scroll)
        self.body = ttk.Frame(self.canvas, style="Content.TFrame")
        self._window = self.canvas.create_window(0, 0, window=self.body,
                                                 anchor="nw")
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.body.bind("<Configure>", self._on_body)
        # Re-flow the content once the window stops being resized (see
        # layout.RESIZE_SETTLE_MS): re-laying out every widget on every
        # step of a drag made resizing take ~1 s per step.
        self._width = layout.Settler(self, self._set_body_width)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.bind_all_wheel()
        self._register_theme()

    def _on_scroll(self, first, last):
        set_overlay_scrollbar(self.scrollbar, first, last)

    def _on_body(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event):
        self._width.push(event.width)

    def _set_body_width(self, width):
        self.canvas.itemconfigure(self._window, width=width)

    def bind_all_wheel(self):
        def wheel(event):
            if not self._pointer_inside():
                return
            if self.scrollbar.winfo_ismapped():
                self.canvas.yview_scroll(int(-event.delta / 120) * 3, "units")
        self._wheel_id = self.bind_all("<MouseWheel>", wheel, add="+")

    def _pointer_inside(self):
        try:
            x, y = self.winfo_pointerxy()
            widget = self.winfo_containing(x, y)
        except (tk.TclError, KeyError):
            return False
        while widget is not None:
            if widget is self:
                return True
            widget = widget.master
        return False

    def scroll_to_top(self):
        self.canvas.yview_moveto(0)

    def on_theme_changed(self):
        self.canvas.configure(background=surface_color(self.surface))


class Card(ttk.Frame, Themed):
    """Rounded card: a Canvas-drawn rounded rectangle behind a .body frame.

    Put the content into card.body (style "CardBody.TFrame") and use the
    "Card." ttk styles for widgets inside it. The card's size follows its
    content like any frame (the background Canvas is placed, not packed);
    its width follows the geometry manager (pack fill="x" etc.).
    hover=True highlights the card under the pointer.
    """

    def __init__(self, parent, padding=16, radius=None, surface="base",
                 hover=False, **options):
        options.setdefault("style", "CardBody.TFrame" if surface == "card"
                           else "TFrame")
        super().__init__(parent, **options)
        self.surface = surface
        self.radius = tokens.RADIUS["card"] if radius is None else radius
        self.pad = ui_theme.px(self, padding)
        self.hovered = False
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0,
                                background=surface_color(surface))
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = ttk.Frame(self, style="CardBody.TFrame")
        self.body.pack(fill="both", expand=True, padx=self.pad,
                       pady=self.pad)
        self.body.lift()
        self._rect = None
        self.canvas.bind("<Configure>", self._draw)
        if hover:
            for widget in (self, self.canvas):
                widget.bind("<Enter>", lambda _e: self._set_hover(True),
                            add="+")
                widget.bind("<Leave>", self._maybe_leave, add="+")
        self._register_theme()

    def _draw(self, _event=None):
        width, height = self.winfo_width(), self.winfo_height()
        c = ui_theme.palette()
        self.canvas.delete("all")
        self._rect = rounded_rect(
            self.canvas, 0, 0, width - 1, height - 1,
            ui_theme.px(self, self.radius),
            fill=c["card_hover"] if self.hovered else c["card"],
            outline=c["border"], width=1,
        )

    def _maybe_leave(self, _event=None):
        x, y = self.winfo_pointerxy()
        inside = (self.winfo_rootx() <= x < self.winfo_rootx()
                  + self.winfo_width() and self.winfo_rooty() <= y
                  < self.winfo_rooty() + self.winfo_height())
        if not inside:
            self._set_hover(False)

    def _set_hover(self, value):
        if value == self.hovered:
            return
        self.hovered = value
        if self._rect is not None:
            c = ui_theme.palette()
            self.canvas.itemconfigure(
                self._rect, fill=c["card_hover"] if value else c["card"])

    def on_theme_changed(self):
        self.canvas.configure(background=surface_color(self.surface))
        self._draw()


class SectionHeader(ttk.Frame, Themed):
    """Group heading (body-strong text) with an optional action on the right."""

    def __init__(self, parent, text, action_text=None, command=None,
                 surface="base", **options):
        options.setdefault("style", card_style("TFrame", surface)
                           if surface != "card" else "CardBody.TFrame")
        super().__init__(parent, **options)
        self.label = ttk.Label(self, text=text,
                               style=card_style("BodyStrong.TLabel", surface))
        self.label.pack(side="left", anchor="w")
        self.action = None
        if action_text:
            self.action = ttk.Button(self, text=action_text, command=command,
                                     style=card_style("Toolbutton", surface))
            self.action.pack(side="right")

    def set_text(self, text):
        self.label.configure(text=text)


class ToggleRow(ttk.Frame, Themed):
    """Label + description + sv-ttk switch bound to a settings attribute.

    on_change(attribute, value) runs after the attribute was set; pass
    app.set_setting so the change is saved immediately (and side effects
    such as sound on/off apply). Call refresh() to re-read the value (the
    shell does this on the "settings" event for rows it knows about; pages
    should do it themselves).
    """

    def __init__(self, parent, settings, attribute, title, description="",
                 on_change=None, icon=None, surface="card", **options):
        options.setdefault("style", "CardBody.TFrame" if surface == "card"
                           else "TFrame")
        super().__init__(parent, **options)
        self.settings = settings
        self.attribute = attribute
        self.on_change = on_change
        self.var = tk.BooleanVar(value=bool(getattr(settings, attribute)))

        column = 0
        if icon:
            icons.make_label(self, icon, size=20,
                             style=card_style("Icon.TLabel", surface)).grid(
                row=0, column=0, rowspan=2, sticky="w",
                padx=(0, ui_theme.px(self, 16)))
            column = 1
        self.title = ttk.Label(self, text=title,
                               style=card_style("TLabel", surface))
        self.title.grid(row=0, column=column, sticky="w")
        self.description = None
        if description:
            self.description = ttk.Label(
                self, text=description, wraplength=ui_theme.px(self, 520),
                style=card_style("Caption.TLabel", surface), justify="left")
            self.description.grid(row=1, column=column, sticky="w")
        self.switch = ttk.Checkbutton(
            self, variable=self.var, command=self._toggled,
            style=card_style("Switch.TCheckbutton", surface))
        self.switch.grid(row=0, column=column + 1, rowspan=2, sticky="e",
                         padx=(ui_theme.px(self, 12), 0))
        self.columnconfigure(column, weight=1)

    def _toggled(self):
        value = bool(self.var.get())
        setattr(self.settings, self.attribute, value)
        if self.on_change is not None:
            self.on_change(self.attribute, value)

    def refresh(self):
        self.var.set(bool(getattr(self.settings, self.attribute)))


# ------------------------------------------------------------
# Buttons
# ------------------------------------------------------------

class IconButton(ttk.Button, Themed):
    """Flat button with a Fluent icon (and optional text next to it).

    Without the icon font the button shows the text (or the icon's text
    fallback). ``accent=True`` draws it as an accent button.
    """

    def __init__(self, parent, icon, command=None, text=None, surface="base",
                 accent=False, size=16, **options):
        self.icon_name = icon
        self.icon_size = size
        self.accent = accent
        base_style = "Accent.TButton" if accent else (
            "TButton" if text else "Icon.Toolbutton")
        options.setdefault("style", card_style(base_style, surface))
        super().__init__(parent, command=command, **options)
        self.text = text
        self._apply_icon()
        self._register_theme()

    def _apply_icon(self):
        c = ui_theme.palette()
        color = c["on_accent"] if self.accent else c["text_primary"]
        image = icons.image(self, self.icon_name, self.icon_size, color)
        if image is not None:
            self._image = image
            self.configure(image=image, text=self.text or "",
                           compound="left" if self.text else "image")
        else:
            self.configure(text=self.text or icons.fallback(self.icon_name))

    def set_icon(self, icon):
        self.icon_name = icon
        self._apply_icon()

    def set_text(self, text):
        self.text = text
        self._apply_icon()

    def on_theme_changed(self):
        self._apply_icon()


class PrimaryButton(ttk.Frame, Themed):
    """Big accent button with an icon and a hint (e.g. the F8 shortcut)."""

    def __init__(self, parent, text, command=None, icon=None, hint=None,
                 surface="card", **options):
        options.setdefault("style", "CardBody.TFrame" if surface == "card"
                           else "TFrame")
        super().__init__(parent, **options)
        self.icon_name = icon
        self.button = ttk.Button(
            self, text=text, command=command,
            style=card_style("Big.Accent.TButton", surface))
        self.button.pack(side="left")
        self.hint = ttk.Label(self, text=hint or "",
                              style=card_style("Caption.TLabel", surface))
        if hint:
            self.hint.pack(side="left", padx=(ui_theme.px(self, 12), 0))
        self._apply_icon()
        self._register_theme()

    def _apply_icon(self):
        if not self.icon_name:
            return
        image = icons.image(self, self.icon_name, 18,
                            ui_theme.palette()["on_accent"])
        if image is not None:
            self._image = image
            self.button.configure(image=image, compound="left")

    def configure_button(self, text=None, icon=None, hint=None, state=None):
        if text is not None:
            self.button.configure(text=text)
        if icon is not None:
            self.icon_name = icon
            self._apply_icon()
        if hint is not None:
            self.hint.configure(text=hint)
            if hint and not self.hint.winfo_ismapped():
                self.hint.pack(side="left", padx=(ui_theme.px(self, 12), 0))
        if state is not None:
            self.button.state(["disabled"] if state == "disabled"
                              else ["!disabled"])

    def on_theme_changed(self):
        self._apply_icon()


# ------------------------------------------------------------
# Small indicators
# ------------------------------------------------------------

class Badge(tk.Canvas, Themed):
    """Small pill with a count; invisible (zero width) when the count is 0."""

    def __init__(self, parent, count=0, surface="base", **options):
        self.surface = surface
        self._height = ui_theme.px(parent, 18)
        super().__init__(parent, highlightthickness=0, borderwidth=0,
                         height=self._height, width=0,
                         background=surface_color(surface), **options)
        self.count = 0
        self._background = None
        self._register_theme()
        self.set(count)

    def set_background(self, color):
        """Use COLOR instead of the surface colour (e.g. a hovered row)."""
        self._background = color
        self.on_theme_changed()

    def set(self, count):
        self.count = max(0, int(count or 0))
        self._draw()

    def _draw(self):
        self.delete("all")
        if self.count <= 0:
            self.configure(width=0)
            return
        c = ui_theme.palette()
        text = "99+" if self.count > 99 else str(self.count)
        h = self._height
        width = max(h, ui_theme.px(self, 8) + len(text) * ui_theme.px(self, 7))
        self.configure(width=width)
        rounded_rect(self, 0, 0, width, h, h / 2, fill=c["badge_bg"],
                     outline="")
        self.create_text(width / 2, h / 2, text=text, fill=c["badge_fg"],
                         font=ui_theme.font("caption"))

    def on_theme_changed(self):
        self.configure(background=self._background
                       or surface_color(self.surface))
        self._draw()


class StatusDot(tk.Canvas, Themed):
    """Filled circle in the colour of an App state."""

    def __init__(self, parent, size=10, state="stopped", surface="base",
                 **options):
        self.surface = surface
        self.size = ui_theme.px(parent, size)
        super().__init__(parent, width=self.size + 2, height=self.size + 2,
                         highlightthickness=0, borderwidth=0,
                         background=surface_color(surface), **options)
        self.state_name = state
        self._dot = self.create_oval(1, 1, self.size + 1, self.size + 1,
                                     outline="")
        self._register_theme()
        self.set_state(state)

    def set_state(self, state):
        self.state_name = state
        self.itemconfigure(self._dot, fill=tokens.state_color(
            state, ui_theme.current()))

    def on_theme_changed(self):
        self.configure(background=surface_color(self.surface))
        self.set_state(self.state_name)


class StatusRing(tk.Canvas, Themed):
    """Big status circle with a mic glyph and a pulsing ring.

    set_state(app_state) picks the colour (green listening, amber paused,
    grey no device/stopped, red not ready). The pulse only animates while
    the state is "listening" and start() was called; stop() it when the page
    is hidden. One Canvas item changes per frame (about 20 fps).
    """

    FRAME_MS = 50
    PERIOD = 1.6     # seconds per pulse

    ICONS: ClassVar[dict[str, str]] = {
        "listening": "mic", "paused": "pause", "no_device": "mic_off",
        "not_ready": "warning", "stopped": "mic", "starting": "mic",
        "model_missing": "download",
    }

    def __init__(self, parent, size=168, state="stopped", surface="card",
                 **options):
        self.surface = surface
        self.size = ui_theme.px(parent, size)
        super().__init__(parent, width=self.size, height=self.size,
                         highlightthickness=0, borderwidth=0,
                         background=surface_color(surface), **options)
        self.state_name = state
        self.running = False
        self._after = None
        self._started = time.monotonic()
        s = self.size
        self._halo = self.create_oval(0, 0, s, s, outline="", width=0)
        inner = s * 0.18
        self._disc = self.create_oval(inner, inner, s - inner, s - inner,
                                      outline="")
        self._icon = self.create_text(s / 2, s / 2, text="")
        self._register_theme()
        self.set_state(state)

    # colours
    def _colors(self):
        c = ui_theme.palette()
        color = tokens.state_color(self.state_name, ui_theme.current())
        return c, color

    def set_state(self, state):
        self.state_name = state
        _c, color = self._colors()
        bg = surface_color(self.surface)
        self.itemconfigure(self._disc, fill=color)
        name = self.ICONS.get(state, "mic")
        font = icons.icon_font(self, max(12, int(self.size / ui_theme.scale(
            self) * 0.26)))
        on_color = "#FFFFFF" if tokens.contrast_ratio(
            color, "#FFFFFF") >= tokens.contrast_ratio(color, "#000000") \
            else "#000000"
        self.itemconfigure(self._icon, text=icons.text_for(self, name),
                           fill=on_color,
                           font=font or ui_theme.font("body_strong"))
        self._draw_halo(0.0 if state != "listening" else self._phase())
        if state == "paused":
            # Subtle static halo: "on hold", not "off".
            margin = self.size * 0.18 * 0.45
            self.coords(self._halo, margin, margin, self.size - margin,
                        self.size - margin)
            self.itemconfigure(self._halo, fill=tokens.mix(color, bg, 0.84))
        elif state != "listening":
            self.itemconfigure(self._halo, fill=tokens.mix(color, bg, 0.82))

    def _phase(self):
        return ((time.monotonic() - self._started) / self.PERIOD) % 1.0

    def _draw_halo(self, phase):
        s = self.size
        inner = s * 0.18
        _c, color = self._colors()
        bg = surface_color(self.surface)
        # Ring grows from the disc to the edge and fades out.
        grow = 0.5 - 0.5 * math.cos(phase * 2 * math.pi)
        margin = inner * (1.0 - grow)
        self.coords(self._halo, margin, margin, s - margin, s - margin)
        self.itemconfigure(self._halo, fill=tokens.mix(
            color, bg, 0.55 + 0.4 * grow))

    def start(self):
        if self.running:
            return
        self.running = True
        self._tick()

    def stop(self):
        self.running = False
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None

    def _tick(self):
        self._after = None
        if not self.running:
            return
        if self.state_name == "listening":
            self._draw_halo(self._phase())
            self._after = self.after(self.FRAME_MS, self._tick)
        else:
            # Idle states are static: check again rarely.
            self._after = self.after(500, self._tick)

    def on_theme_changed(self):
        self.configure(background=surface_color(self.surface))
        self.set_state(self.state_name)

    def destroy(self):
        self.stop()
        super().destroy()


class LevelBar(tk.Canvas, Themed):
    """Horizontal microphone level bar on a dB scale (gui_logic mapping).

    set_level(level, ready): LEVEL is the engine's linear peak (0..1). The
    band marks the normal speech zone; the bar turns amber above
    gui_logic.WARN_DB and red near clipping. Redraws only on change.
    """

    def __init__(self, parent, height=10, surface="card", show_zone=True,
                 **options):
        self.surface = surface
        self.bar_height = ui_theme.px(parent, height)
        super().__init__(parent, height=self.bar_height, highlightthickness=0,
                         borderwidth=0, background=surface_color(surface),
                         **options)
        self.show_zone = show_zone
        self.level, self.ready = 0.0, False
        self._last = None
        self.bind("<Configure>", lambda _e: self._draw(force=True))
        self._register_theme()

    def set_level(self, level, ready=True):
        self.level, self.ready = level, ready
        self._draw()

    def _draw(self, force=False):
        width = max(self.winfo_width(), 40)
        fraction = gui_logic.level_to_fraction(self.level, self.ready)
        zone = gui_logic.meter_zone(self.level, self.ready)
        key = (width, round(fraction * width), zone)
        if key == self._last and not force:
            return
        self._last = key
        c = ui_theme.palette()
        h = self.bar_height
        self.delete("all")
        rounded_rect(self, 0, 0, width, h, h / 2, fill=c["meter_trough"],
                     outline="")
        if self.show_zone:
            low = gui_logic.db_to_fraction(gui_logic.SPEECH_ZONE_DB[0]) * width
            high = gui_logic.db_to_fraction(gui_logic.SPEECH_ZONE_DB[1]) * width
            self.create_rectangle(low, 0, high, h, fill=c["meter_zone"],
                                  outline="")
        if fraction > 0:
            color = {"ok": c["listening"], "warn": c["paused"],
                     "hot": c["error"]}.get(zone, c["idle"])
            rounded_rect(self, 0, 0, max(h, fraction * width), h, h / 2,
                         fill=color, outline="")

    def on_theme_changed(self):
        self.configure(background=surface_color(self.surface))
        self._draw(force=True)


class EmptyState(ttk.Frame, Themed):
    """Centered big icon + title + explanation, for empty lists."""

    def __init__(self, parent, icon, title, text="", surface="base",
                 **options):
        options.setdefault("style", "CardBody.TFrame" if surface == "card"
                           else "TFrame")
        super().__init__(parent, **options)
        icons.make_label(self, icon, size=40,
                         style=card_style("Secondary.TLabel", surface)).pack(
            pady=(ui_theme.px(self, 24), ui_theme.px(self, 8)))
        ttk.Label(self, text=title,
                  style=card_style("BodyStrong.TLabel", surface)).pack()
        if text:
            ttk.Label(self, text=text, justify="center",
                      wraplength=ui_theme.px(self, 420),
                      style=card_style("Caption.TLabel", surface)).pack(
                pady=(ui_theme.px(self, 4), ui_theme.px(self, 24)))


class InfoBar(ttk.Frame, Themed):
    """Caution-coloured bar with text, action buttons and a close button."""

    def __init__(self, parent, text="", actions=(), on_close=None,
                 icon="info", **options):
        options.setdefault("style", "InfoBar.TFrame")
        options.setdefault("padding", ui_theme.px(parent, 12))
        super().__init__(parent, **options)
        icons.make_label(self, icon, size=16, style="InfoBar.TLabel").pack(
            side="left", padx=(0, ui_theme.px(self, 12)))
        self.label = ttk.Label(self, text=text, style="InfoBar.TLabel")
        self.label.pack(side="left")
        if on_close is not None:
            ttk.Button(self, text="Dismiss", command=on_close,
                       style="InfoBar.TButton").pack(side="right")
        for label, command in reversed(list(actions)):
            ttk.Button(self, text=label, command=command,
                       style="InfoBar.TButton").pack(
                side="right", padx=(ui_theme.px(self, 8), 0))
        self._register_theme()

    def set_text(self, text):
        self.label.configure(text=text)
