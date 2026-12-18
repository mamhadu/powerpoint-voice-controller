"""Activity page: one row per utterance, newest first.

Merges the old "Live capture" and "Unrecognised" tabs. Each row shows the
time, what was heard, a result chip (matched command, "Not understood",
"No action", pending), a lightning mark for early (partial) results and
the routes the command took. A "Not understood" row has a "Map to..."
button that turns the heard phrase into an alias. A filter (All / Not
understood / Commands) and a search box narrow the feed; the raw engine
log is available in a collapsible panel.

Performance: Tk on Windows gives every widget a native window, and moving
a few hundred of them (inserting a row at the top) takes seconds. The feed
is therefore drawn on one Canvas (text, chips, buttons are canvas items):
a new row is drawn at the top and the others are moved with one
canvas.move per row; an updated row is redrawn in place. At most
activity_logic.PAGE_SIZE matches are drawn ("Show more" adds a page).
Pure logic lives in ui.activity_logic.
"""
import tkinter as tk
from tkinter import filedialog, ttk
from tkinter import font as tkfont

import app_log
from ui import activity_logic as logic
from ui import components as ui
from ui import icons, layout, theme, tokens
from ui.services import activity as activity_service

log = app_log.get(__name__)

SEARCH_DELAY_MS = 180
STATUS_CLEAR_MS = 8000
LOG_MAX_LINES = activity_service.LOG_MAX_LINES


def _font_obj(role):
    spec = theme.font(role)
    try:
        return tkfont.nametofont(spec)
    except (tk.TclError, TypeError):
        return tkfont.Font(font=spec)


def _chip_colors(kind, c):
    """(text colour, fill) of a result chip on a card."""
    color = {
        logic.CHIP_MATCHED: c["listening"],
        logic.CHIP_UNRECOGNISED: c["error"],
    }.get(kind, c["text_secondary"])
    return color, tokens.mix(color, c["card"], 0.86)


# ------------------------------------------------------------
# Feed (one Canvas)
# ------------------------------------------------------------

class Feed(ttk.Frame, ui.Themed):
    """Card-styled list of activity rows drawn on a single Canvas.

    API used by the page:
      rebuild(records, more_text)   draw RECORDS (newest first) from scratch
      prepend(records)              draw RECORDS above the first row
      remove(ids)                   remove rows (the oldest, off the cap)
      update_row(record)            redraw one row in place
      redraw_all()                  aliases / errors / theme changed
      set_more(text)                "Show more" link under the card
      ids()                         rendered record ids, newest first
    """

    MARGIN = 24        # page padding left/right
    PAD = 16           # card padding
    ROW_PAD = 10       # vertical padding inside a row

    def __init__(self, parent, page, on_map, on_more):
        super().__init__(parent, style="Content.TFrame")
        self.page = page
        self.on_map = on_map
        self.on_more = on_more
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0,
                                background=ui.surface_color("base"))
        self.scrollbar = ttk.Scrollbar(self, orient="vertical",
                                       command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self._on_scroll)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        self.records = {}       # id -> record
        self.order = []         # ids, newest first
        self.heights = {}       # id -> row height
        self.more_text = ""
        self.width = 0
        self._hover = None
        self._fonts()
        # Redraw at the new width once the window stops being resized.
        self._resize = layout.Settler(self.canvas, self._set_width)
        self.canvas.bind("<Configure>", self._on_configure)
        self.canvas.bind_all("<MouseWheel>", self._on_wheel, add="+")
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Leave>", lambda _e: self._set_hover(None))
        self.canvas.bind("<Button-1>", self._on_click)
        self._register_theme()

    # ---- geometry helpers ----

    def px(self, value):
        return theme.px(self, value)

    def _fonts(self):
        self.f_body = theme.font("body")
        self.f_caption = theme.font("caption")
        self.m_body = _font_obj("body")
        self.m_caption = _font_obj("caption")
        self.icon_small = icons.icon_font(self, 12)
        self.icon_button = icons.icon_font(self, 14)
        self.stamp_w = self.m_caption.measure("00:00:00")
        self.m_icon = (tkfont.Font(font=self.icon_button)
                       if self.icon_button else None)

    def _card_x(self):
        left = self.px(self.MARGIN)
        right = max(left + self.px(200), self.width - self.px(self.MARGIN))
        return left, right

    def _top(self):
        return self.px(6)

    def _on_scroll(self, first, last):
        # Floating scrollbar: the canvas width never depends on it.
        ui.set_overlay_scrollbar(self.scrollbar, first, last)

    def _pointer_inside(self):
        x, y = self.winfo_pointerxy()
        widget = self.winfo_containing(x, y)
        return widget is self.canvas

    def _on_wheel(self, event):
        # bind_all: Tk sends the wheel to the focus widget, not the one
        # under the pointer.
        try:
            if self._pointer_inside() and self.scrollbar.winfo_ismapped():
                self.canvas.yview_scroll(int(-event.delta / 120) * 3,
                                         "units")
        except (tk.TclError, KeyError):
            pass

    def _on_configure(self, event):
        self._resize.push(event.width)

    def _set_width(self, width):
        if abs(width - self.width) >= 2:
            self.width = width
            self.redraw_all()

    def scroll_to_top(self):
        self.canvas.yview_moveto(0)

    def ids(self):
        return list(self.order)

    # ---- drawing ----

    def _draw_row(self, record, y):
        """Draw RECORD with its top at Y; return the row height."""
        cv, c, px = self.canvas, theme.palette(), self.px
        tag = f"r{record.id}"
        tags = ("row", tag)
        left, right = self._card_x()
        x0 = left + px(self.PAD)
        x_end = right - px(self.PAD)
        top = y + px(self.ROW_PAD)

        # chip (right)
        chip_text, kind = logic.chip(record)
        fg, fill = _chip_colors(kind, c)
        chip_h = px(22)
        chip_w = self.m_caption.measure(chip_text) + px(20)
        cx1 = x_end - chip_w
        ui.rounded_rect(cv, cx1, top, x_end, top + chip_h, chip_h / 2,
                        fill=fill, outline="", tags=tags)
        cv.create_text((cx1 + x_end) / 2, top + chip_h / 2, text=chip_text,
                       fill=fg, font=self.f_caption, tags=tags)
        text_right = cx1 - px(12)
        if logic.is_early(record):
            bolt = icons.text_for(cv, "lightning")
            cv.create_text(cx1 - px(6), top + chip_h / 2, anchor="e",
                           text=bolt, fill=c["accent_text"],
                           font=self.icon_small or self.f_caption,
                           tags=(*tags, "tip:early"))
            text_right -= px(18)

        # time stamp (left)
        cv.create_text(x0, top + px(3), anchor="nw", text=record.stamp,
                       fill=c["text_secondary"], font=self.f_caption,
                       tags=tags)

        # heard text, captions, map button (middle column)
        x1 = x0 + self.stamp_w + px(16)
        wrap = max(px(120), text_right - x1)
        heard = logic.heard_text(record)
        item = cv.create_text(
            x1, top, anchor="nw", width=wrap,
            text=heard or "(nothing heard)",
            fill=c["text_primary"] if heard else c["text_secondary"],
            font=self.f_body if heard else self.f_caption, tags=tags)
        bottom = max(cv.bbox(item)[3], top + chip_h)

        mapped = logic.mapped_target(record, self.page.aliases)
        error = self.page.errors.get(record.id)
        lines = []
        routes = logic.routes_caption(record)
        if routes:
            lines.append((routes, c["text_secondary"]))
        if mapped:
            lines.append((f"✓ Mapped to “{mapped}”",
                          c["listening"]))
        elif error:
            lines.append((error, c["error"]))
        note = logic.note_text(record)
        if note:
            lines.append((note, c["text_secondary"]))
        text_bottom = cv.bbox(item)[3]
        for text, color in lines:
            item = cv.create_text(x1, text_bottom + px(2), anchor="nw",
                                  width=wrap, text=text, fill=color,
                                  font=self.f_caption, tags=tags)
            text_bottom = cv.bbox(item)[3]
        bottom = max(bottom, text_bottom)

        if logic.can_map(record) and not mapped:
            bottom = self._draw_map_button(record, x1, bottom + px(8),
                                           tags)
        return bottom + px(self.ROW_PAD) - y

    def _draw_map_button(self, record, x, y, tags):
        cv, c, px = self.canvas, theme.palette(), self.px
        btag = f"map{record.id}"
        btags = (*tags, "map", btag)
        label = "Map to…"
        glyph = icons.text_for(cv, "map") if self.icon_button else ""
        gap = px(8) if glyph else 0
        glyph_w = self.m_icon.measure(glyph) if glyph else 0
        width = px(12) + glyph_w + gap + self.m_body.measure(label) + px(12)
        height = px(30)
        hovered = self._hover == record.id
        ui.rounded_rect(cv, x, y, x + width, y + height,
                        px(tokens.RADIUS["control"]),
                        fill=c["card_hover"] if hovered else c["layer2"],
                        outline=c["border"], width=1,
                        tags=(*btags, "mapbg"))
        tx = x + px(12)
        if glyph:
            cv.create_text(tx, y + height / 2, anchor="w", text=glyph,
                           fill=c["text_primary"], font=self.icon_button,
                           tags=btags)
            tx += glyph_w + gap
        cv.create_text(tx, y + height / 2, anchor="w", text=label,
                       fill=c["text_primary"], font=self.f_body, tags=btags)
        return y + height

    def _draw_separator(self, y, record_id):
        left, right = self._card_x()
        self.canvas.create_line(
            left + self.px(self.PAD), y, right - self.px(self.PAD), y,
            fill=theme.palette()["divider"],
            tags=("row", f"r{record_id}", "sep"))

    def _row_y(self, index):
        y = self._top() + self.px(self.PAD) - self.px(self.ROW_PAD)
        for record_id in self.order[:index]:
            y += self.heights[record_id]
        return y

    def _paint(self, index):
        """Draw row INDEX at its position (items must not exist)."""
        record_id = self.order[index]
        y = self._row_y(index)
        self.heights[record_id] = self._draw_row(self.records[record_id], y)
        if index > 0:
            self._draw_separator(y, record_id)

    def _shift(self, start, delta):
        """Move rows START.. down by DELTA pixels."""
        if delta:
            for record_id in self.order[start:]:
                self.canvas.move(f"r{record_id}", 0, delta)

    def _finish(self):
        """Card background, "Show more" link and the scroll region."""
        cv, c, px = self.canvas, theme.palette(), self.px
        cv.delete("bg")
        cv.delete("more")
        left, right = self._card_x()
        top = self._top()
        bottom = self._row_y(len(self.order)) + px(self.PAD) \
            - px(self.ROW_PAD)
        if self.order:
            ui.rounded_rect(cv, left, top, right, bottom,
                            px(tokens.RADIUS["card"]), fill=c["card"],
                            outline=c["border"], width=1, tags=("bg",))
            cv.tag_lower("bg")
        end = bottom + px(24)
        if self.more_text:
            cv.create_text((left + right) / 2, bottom + px(18),
                           anchor="n", text=self.more_text,
                           fill=c["accent_text"], font=self.f_body,
                           tags=("more",))
            end = cv.bbox("more")[3] + px(24)
        cv.configure(scrollregion=(0, 0, max(1, self.width), end))

    def rebuild(self, records, more_text=""):
        self.canvas.delete("all")
        self.records = {r.id: r for r in records}
        self.order = [r.id for r in records]
        self.heights = {}
        self.more_text = more_text
        for index in range(len(self.order)):
            self._paint(index)
        self._finish()

    def redraw_all(self):
        records = [self.records[i] for i in self.order]
        view = self.canvas.yview()[0]
        self.rebuild(records, self.more_text)
        self.canvas.yview_moveto(view)

    def prepend(self, records):
        """Draw RECORDS (newest first) above the current rows."""
        if not records:
            return
        old_first = self.order[0] if self.order else None
        new_ids = [r.id for r in records]
        for r in records:
            self.records[r.id] = r
        self.order = new_ids + self.order
        # Draw the new rows at the top, then push the old ones down.
        total = 0
        for index in range(len(new_ids)):
            self._paint(index)
            total += self.heights[new_ids[index]]
        self._shift(len(new_ids), total)
        if old_first is not None:
            self._draw_separator(self._row_y(len(new_ids)), old_first)
        self._finish()

    def remove(self, ids):
        ids = [i for i in ids if i in self.records]
        if not ids:
            return
        for record_id in ids:
            index = self.order.index(record_id)
            height = self.heights.pop(record_id)
            self.canvas.delete(f"r{record_id}")
            del self.order[index]
            del self.records[record_id]
            self._shift(index, -height)
            if index == 0 and self.order:
                self.canvas.delete(f"r{self.order[0]}&&sep")
        self._finish()

    def update_row(self, record):
        if record.id not in self.records:
            return
        index = self.order.index(record.id)
        self.records[record.id] = record
        old = self.heights[record.id]
        self.canvas.delete(f"r{record.id}")
        self._paint(index)
        self._shift(index + 1, self.heights[record.id] - old)
        self._finish()

    def set_more(self, text):
        if text != self.more_text:
            self.more_text = text
            self._finish()

    # ---- interaction ----

    def _hit(self, event):
        x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        for item in reversed(self.canvas.find_overlapping(x, y, x, y)):
            for tag in self.canvas.gettags(item):
                if tag.startswith("map") and tag[3:].isdigit():
                    return "map", int(tag[3:])
                if tag == "more":
                    return "more", None
        return None, None

    def _on_motion(self, event):
        kind, record_id = self._hit(event)
        self.canvas.configure(cursor="hand2" if kind else "")
        self._set_hover(record_id if kind == "map" else None)

    def _set_hover(self, record_id):
        if record_id == self._hover:
            return
        c = theme.palette()
        for rid, fill in ((self._hover, c["layer2"]),
                          (record_id, c["card_hover"])):
            if rid is not None:
                self.canvas.itemconfigure(f"map{rid}&&mapbg", fill=fill)
        self._hover = record_id

    def _on_click(self, event):
        kind, record_id = self._hit(event)
        if kind == "more":
            self.on_more()
        elif kind == "map":
            x1, y1, x2, y2 = self.canvas.bbox(f"map{record_id}")
            ox = self.canvas.winfo_rootx() - int(self.canvas.canvasx(0))
            oy = self.canvas.winfo_rooty() - int(self.canvas.canvasy(0))
            self.on_map(self.records[record_id],
                        (ox + x1, oy + y1, ox + x2, oy + y2))

    def on_theme_changed(self):
        self.canvas.configure(background=ui.surface_color("base"))
        self._fonts()
        self.redraw_all()


# ------------------------------------------------------------
# "Map to..." popover
# ------------------------------------------------------------

class MapPopover(tk.Toplevel):
    """Small searchable list of command phrases below a screen rectangle."""

    def __init__(self, page, rect, heard, choices, on_pick):
        super().__init__(page)
        self.page = page
        self.choices = list(choices)
        self.on_pick = on_pick
        self.shown = []
        c = theme.palette()
        px = page.px
        self.withdraw()
        self.overrideredirect(True)
        self.configure(background=c["border"])
        try:
            self.attributes("-topmost", True)
        except tk.TclError:
            pass

        frame = ttk.Frame(self, style="CardBody.TFrame", padding=px(12))
        frame.pack(fill="both", expand=True, padx=1, pady=1)
        ttk.Label(frame, text=f"Map “{heard}” to",
                  style="Card.BodyStrong.TLabel",
                  wraplength=px(280)).pack(anchor="w")
        ttk.Label(frame, text="The command it should trigger from now on.",
                  style="Card.Caption.TLabel").pack(anchor="w",
                                                    pady=(0, px(8)))
        self.query = tk.StringVar()
        self.entry = None
        if len(self.choices) > logic.CHOICE_SEARCH_MIN:
            self.entry = ttk.Entry(frame, textvariable=self.query,
                                   style="Card.TEntry")
            self.entry.pack(fill="x", pady=(0, px(8)))
            self.query.trace_add("write", lambda *_a: self._fill())
            self.entry.bind("<Down>", self._focus_list)
            self.entry.bind("<Return>", self._pick_first)
        listframe = ttk.Frame(frame, style="CardBody.TFrame")
        listframe.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(
            listframe, height=min(9, max(3, len(self.choices))),
            activestyle="none", borderwidth=0, highlightthickness=1,
            exportselection=False, font=theme.font("body"), width=30)
        theme.style_classic(self.listbox, "field")
        scroll = ttk.Scrollbar(listframe, command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        if len(self.choices) > 9:
            scroll.pack(side="right", fill="y", padx=(px(4), 0))
        self.empty = ttk.Label(frame, text="No matching command.",
                               style="Card.Caption.TLabel")
        self.listbox.bind("<ButtonRelease-1>", self._pick_click)
        self.listbox.bind("<Return>", self._pick_selected)
        for widget in (self, self.listbox) + ((self.entry,) if self.entry
                                              else ()):
            widget.bind("<Escape>", lambda _e: self.close())
        self.bind("<FocusOut>", self._maybe_close, add="+")
        self._fill()
        self._place(rect)
        self.deiconify()
        self.lift()
        (self.entry or self.listbox).focus_force()

    def _place(self, rect):
        x1, y1, _x2, y2 = rect
        self.update_idletasks()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        gap = self.page.px(4)
        x, y = x1, y2 + gap
        x = max(0, min(x, self.winfo_screenwidth() - width - 8))
        if y + height > self.winfo_screenheight() - 48:
            y = max(0, y1 - height - gap)
        self.geometry(f"+{int(x)}+{int(y)}")

    def _fill(self):
        self.shown = logic.filter_choices(self.choices, self.query.get())
        self.listbox.delete(0, "end")
        for choice in self.shown:
            self.listbox.insert("end", f" {choice}")
        if self.shown:
            self.listbox.selection_set(0)
            self.empty.pack_forget()
        else:
            self.empty.pack(anchor="w", pady=(self.page.px(6), 0))

    def _focus_list(self, _event=None):
        self.listbox.focus_set()
        return "break"

    def _pick_first(self, _event=None):
        if self.shown:
            self._pick(self.shown[0])

    def _pick_click(self, event):
        index = self.listbox.nearest(event.y)
        if 0 <= index < len(self.shown):
            self._pick(self.shown[index])

    def _pick_selected(self, _event=None):
        selection = self.listbox.curselection()
        if selection:
            self._pick(self.shown[selection[0]])

    def _pick(self, choice):
        callback = self.on_pick
        self.close()
        callback(choice)

    def _maybe_close(self, _event=None):
        def check():
            try:
                focus = self.focus_get()
            except (tk.TclError, KeyError):
                focus = None
            if focus is None or not str(focus).startswith(str(self)):
                self.close()
        try:
            self.after(150, check)
        except tk.TclError:
            pass

    def close(self):
        if self.page.popover is self:
            self.page.popover = None
        try:
            self.destroy()
        except tk.TclError:
            pass


# ------------------------------------------------------------
# Filter selector (Windows 11 SelectorBar look)
# ------------------------------------------------------------

class SelectorBar(ttk.Frame, ui.Themed):
    """Flat text segments with an accent pill under the selected one."""

    def __init__(self, parent, items, variable, command):
        super().__init__(parent, style="Content.TFrame")
        self.variable = variable
        self.command = command
        self.buttons, self.marks = {}, {}
        for key, label in items:
            cell = ttk.Frame(self, style="Content.TFrame")
            cell.pack(side="left", padx=(0, theme.px(self, 4)))
            button = ttk.Button(cell, text=label, style="Toolbutton",
                                command=lambda k=key: self._select(k))
            button.pack()
            mark = tk.Frame(cell, height=theme.px(self, 3), borderwidth=0)
            mark.pack(fill="x", padx=theme.px(self, 14))
            self.buttons[key], self.marks[key] = button, mark
        self._register_theme()
        self.on_theme_changed()
        variable.trace_add("write", lambda *_a: self.on_theme_changed())

    def _select(self, key):
        if self.variable.get() != key:
            self.variable.set(key)
            self.command()

    def on_theme_changed(self):
        c = theme.palette()
        for key, mark in self.marks.items():
            selected = key == self.variable.get()
            mark.configure(background=c["accent"] if selected else c["base"])


# ------------------------------------------------------------
# Page
# ------------------------------------------------------------

class ActivityPage(ui.Page):
    title = "Activity"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        px = self.px
        self.filter = tk.StringVar(value=logic.FILTER_ALL)
        self.search = tk.StringVar()
        self.limit = logic.PAGE_SIZE
        self.errors = {}          # record id -> failed "Map to" message
        self.aliases = self._read_aliases()
        self.popover = None
        self._search_after = None
        self._status_after = None
        self._log_dirty = True
        self._log_open = False
        self._log_follow = True   # keep the newest log line in view
        self._empty_shown = None
        self._clear_enabled = None

        # ---- header: title + toolbar ----
        head = ttk.Frame(self, style="Content.TFrame")
        head.pack(fill="x", padx=px(24), pady=(px(24), px(12)))
        ttk.Label(head, text="Activity", style="Title.TLabel").pack(
            side="left")
        self.clear_button = ui.IconButton(head, "clear", text="Clear",
                                          command=self._clear)
        self.clear_button.pack(side="right")
        self.log_button = ui.IconButton(head, "document", text="Raw log",
                                        command=self.toggle_log)
        self.log_button.pack(side="right", padx=(0, px(8)))

        # ---- filter bar: segments + search ----
        bar = ttk.Frame(self, style="Content.TFrame")
        bar.pack(fill="x", padx=px(24), pady=(0, px(8)))
        self.segments = SelectorBar(bar, logic.FILTERS, self.filter,
                                    self._filter_changed)
        self.segments.pack(side="left")
        search = ttk.Frame(bar, style="Content.TFrame")
        search.pack(side="right", fill="x", expand=True, padx=(px(16), 0))
        self.search_entry = ttk.Entry(search, textvariable=self.search,
                                      width=22)
        self.search_entry.pack(side="right", fill="x", expand=True)
        icons.make_label(search, "search", size=14,
                         style="Secondary.TLabel").pack(
            side="right", padx=(0, px(8)))
        self.search.trace_add("write", self._search_changed)
        self.search_entry.bind("<Escape>", lambda _e: self.search.set(""))

        # ---- status line (result of "Map to...", log save) ----
        self.status = ttk.Label(self, style="Caption.TLabel")

        # ---- raw log panel (packed at the bottom when open) ----
        self.log_panel = self._build_log_panel()

        # ---- feed / empty states ----
        self.area = ttk.Frame(self, style="Content.TFrame")
        self.area.pack(fill="both", expand=True)
        self.feed = Feed(self.area, self, self.open_map, self._show_more)
        self.empty = ui.EmptyState(
            self.area, "speech", "No activity yet",
            "Say a command and it shows up here.")
        self.no_match = ui.EmptyState(
            self.area, "search", "Nothing matches",
            "Try another filter or search term.")

        self.subscribe("activity", self._on_record)
        self.subscribe("activity_cleared", lambda _p: self._rebuild())
        self.subscribe("aliases", self._on_aliases)
        self.subscribe("log", self._on_log)
        self.subscribe("log_cleared", lambda _p: self._clear_log_view())
        self._rebuild()

    # ========================================================
    # Feed
    # ========================================================

    def _read_aliases(self):
        try:
            return self.app.commands.aliases()
        except Exception as exc:
            log.warning("ActivityPage._read_aliases failed", exc_info=True)
            print(f"[WARNING] Could not read the aliases: {exc}")
            return {}

    def _visible(self):
        return logic.visible_records(self.app.activity.records, self.filter.get(),
                                     self.search.get(), self.limit)

    def _rebuild(self):
        """Draw the visible records from scratch (filter/search change)."""
        shown, total = self._visible()
        self.feed.rebuild(shown, logic.show_more_text(len(shown), total))
        self._after_change()

    def _after_change(self):
        """Empty states and the Clear button."""
        records = self.app.activity.records
        if self.feed.order:
            which = self.feed
        elif records:
            which = self.no_match
        else:
            which = self.empty
        if which is not self._empty_shown:
            for widget in (self.feed, self.empty, self.no_match):
                widget.pack_forget()
            if which is self.feed:
                which.pack(fill="both", expand=True)
            else:
                which.pack(fill="x", padx=self.px(24))
            self._empty_shown = which
        # (Segment labels stay fixed: relabelling a ttk button costs a
        # full relayout of the page, hundreds of ms on every utterance.)
        enabled = bool(records)
        if enabled != self._clear_enabled:
            self._clear_enabled = enabled
            self.clear_button.state(["!disabled"] if enabled
                                    else ["disabled"])

    def _on_record(self, record):
        shown, total = self._visible()
        action, added, gone = logic.plan_update(
            self.feed.ids(), [r.id for r in shown])
        if action == "rebuild":
            self.feed.rebuild(shown, logic.show_more_text(len(shown), total))
        else:
            self.feed.update_row(record)
            if action == "prepend":
                self.feed.remove(gone)
                self.feed.prepend(shown[:len(added)])
            self.feed.set_more(logic.show_more_text(len(shown), total))
        self._after_change()

    def _on_aliases(self, _payload=None):
        self.aliases = self._read_aliases()
        self.feed.redraw_all()

    def _filter_changed(self):
        self.limit = logic.PAGE_SIZE
        self._rebuild()
        self.feed.scroll_to_top()

    def _search_changed(self, *_args):
        if self._search_after is not None:
            self.after_cancel(self._search_after)
        self._search_after = self.after(SEARCH_DELAY_MS, self._run_search)

    def _run_search(self):
        self._search_after = None
        self._filter_changed()

    def _show_more(self):
        self.limit += logic.PAGE_SIZE
        view = self.feed.canvas.yview()[0]
        self._rebuild()
        self.feed.canvas.yview_moveto(view)

    def _clear(self):
        self.errors.clear()
        self.app.activity.clear()

    # ========================================================
    # Map to...
    # ========================================================

    def open_map(self, record, rect):
        if self.popover is not None:
            self.popover.close()
        try:
            choices = list(self.app.commands.choices())
        except Exception as exc:
            log.debug("ActivityPage.open_map failed", exc_info=True)
            self._set_status(f"Could not list the commands: {exc}", ok=False)
            return
        heard = record.heard
        self.popover = MapPopover(
            self, rect, heard, choices,
            lambda target: self._map(record.id, heard, target))

    def _map(self, record_id, heard, target):
        ok, message = self.app.commands.add_alias(heard, target)
        if ok:
            self.errors.pop(record_id, None)
        else:
            self.errors[record_id] = message
            record = self.app.activity.feed.get(record_id)
            if record is not None:
                self.feed.update_row(record)
        # On success add_alias emitted "aliases": the row now shows
        # "Mapped to ...".
        self._set_status(message, ok)

    def _set_status(self, text, ok=True):
        self.status.configure(
            text=("✓ " if ok else "") + text,
            style="Success.TLabel" if ok else "Error.TLabel")
        if not self.status.winfo_ismapped():
            self.status.pack(fill="x", padx=self.px(24),
                             pady=(0, self.px(8)), before=self.area)
        if self._status_after is not None:
            self.after_cancel(self._status_after)
        self._status_after = self.after(STATUS_CLEAR_MS, self._hide_status)

    def _hide_status(self):
        self._status_after = None
        self.status.pack_forget()

    # ========================================================
    # Raw log
    # ========================================================

    def _build_log_panel(self):
        px = self.px
        panel = ttk.Frame(self, style="Content.TFrame")
        head = ttk.Frame(panel, style="Content.TFrame")
        head.pack(fill="x", pady=(0, px(8)))
        ttk.Label(head, text="Raw log", style="BodyStrong.TLabel").pack(
            side="left")
        ui.IconButton(head, "delete", text="Clear log",
                      command=self.app.activity.clear_log).pack(side="right")
        ui.IconButton(head, "save", text="Save log",
                      command=self._save_log).pack(side="right",
                                                   padx=(0, px(8)))
        frame = ttk.Frame(panel, style="Content.TFrame")
        frame.pack(fill="both", expand=True)
        self.log = tk.Text(frame, height=10, wrap="word", state="disabled",
                           borderwidth=0, highlightthickness=1,
                           padx=px(8), pady=px(6), font=self._mono())
        scroll = ttk.Scrollbar(frame, command=self._log_scrolled)
        self.log.configure(yscrollcommand=scroll.set)
        # Follow the end unless the user scrolled up (decided from user
        # actions only: inserts move the view, too).
        for sequence in ("<MouseWheel>", "<KeyRelease>",
                         "<ButtonRelease-1>"):
            self.log.bind(sequence, self._log_user_moved, add="+")
        scroll.pack(side="right", fill="y", padx=(px(4), 0))
        self.log.pack(side="left", fill="both", expand=True)
        self._style_log()
        return panel

    @staticmethod
    def _mono(*extra):
        return ("Consolas", 10, *extra)

    def toggle_log(self):
        self._log_open = not self._log_open
        if self._log_open:
            self.log_panel.pack(side="bottom", fill="x", padx=self.px(24),
                                pady=(self.px(12), self.px(24)),
                                before=self.area)
            self.log_button.set_text("Hide raw log")
            if self._log_dirty:
                self._reload_log()
        else:
            self.log_panel.pack_forget()
            self.log_button.set_text("Raw log")

    def _reload_log(self):
        self._log_dirty = False
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        for entry in list(self.app.activity.log_lines)[-LOG_MAX_LINES:]:
            self.log.insert("end", f"{entry.stamp}  {entry.text}\n",
                            entry.tag)
        self.log.configure(state="disabled")
        self.log.see("end")
        self._log_follow = True

    def _log_scrolled(self, *args):
        self.log.yview(*args)
        self._log_user_moved()

    def _log_user_moved(self, _event=None):
        def check():
            try:
                self._log_follow = logic.at_bottom(self.log.yview())
            except tk.TclError:
                pass
        self.after_idle(check)

    def _on_log(self, entry):
        if not self._log_open:
            self._log_dirty = True
            return
        self.log.configure(state="normal")
        self.log.insert("end", f"{entry.stamp}  {entry.text}\n", entry.tag)
        lines = int(self.log.index("end-1c").split(".")[0])
        if lines > LOG_MAX_LINES:
            self.log.delete("1.0", f"{lines - LOG_MAX_LINES}.0")
        self.log.configure(state="disabled")
        if self._log_follow:
            self.log.see("end")

    def _clear_log_view(self):
        self._log_dirty = False
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _save_log(self):
        path = filedialog.asksaveasfilename(
            parent=self.winfo_toplevel(), defaultextension=".txt",
            filetypes=[("Text files", "*.txt")],
            initialfile="voice_controller_log.txt",
        )
        if not path:
            return
        try:
            path = self.app.activity.save_log(path)
        except OSError as exc:
            self._set_status(f"Could not save the log: {exc}", ok=False)
            return
        if path:
            self._set_status(f"Log saved to {path}")

    def _style_log(self):
        theme.style_classic(self.log, "field")
        c = theme.palette()
        self.log.configure(highlightbackground=c["border"],
                           highlightcolor=c["border"])
        self.log.tag_configure("info", foreground=c["text_secondary"])
        self.log.tag_configure("recognized", foreground=c["accent_text"])
        self.log.tag_configure("recognized_early",
                               foreground=c["accent_text"],
                               font=self._mono("italic"))
        self.log.tag_configure("command", foreground=c["listening"],
                               font=self._mono("bold"))
        self.log.tag_configure("error", foreground=c["error"])

    # ========================================================
    # Page hooks
    # ========================================================

    def on_hide(self):
        if self.popover is not None:
            self.popover.close()

    def on_theme_changed(self):
        self._style_log()
        if self.popover is not None:
            self.popover.close()

    def destroy(self):
        if self.popover is not None:
            self.popover.close()
        super().destroy()
