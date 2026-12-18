"""Main window layout: left sidebar navigation + one page at a time.

    +-------------+--------------------------------------+
    | [icon] Name |  (update info bar, when available)   |
    |             |                                      |
    | > Home      |            current page              |
    |   Commands  |                                      |
    |   Activity 3|                                      |
    |             |                                      |
    |   Settings  |                                      |
    | * Listening |                                      |
    |   v1.2.3    |                                      |
    +-------------+--------------------------------------+

Pages come from ui.pages.PAGES (see ui/pages/__init__.py); the shell knows
nothing about their content. It marks the unread "not understood" count on
Activity and calls app.activity.mark_seen() while Activity is shown.
"""
import tkinter as tk
from tkinter import ttk

import app_log
import gui_logic
from ui import components, icons, live_resize, pages, tokens
from ui import theme as ui_theme

log = app_log.get(__name__)

WINDOW_SIZE = (1040, 720)
MIN_SIZE = (820, 560)


class NavItem(ttk.Frame):
    """Sidebar entry: selection pill, icon, title and an optional badge."""

    def __init__(self, parent, spec, on_click):
        super().__init__(parent, style="Nav.TFrame",
                         padding=(0, ui_theme.px(parent, 8),
                                  ui_theme.px(parent, 8),
                                  ui_theme.px(parent, 8)))
        self.spec = spec
        self.selected = False
        self.hovered = False
        px = ui_theme.px

        self.pill = tk.Canvas(self, width=px(self, 3), height=px(self, 16),
                              highlightthickness=0, borderwidth=0)
        self.pill.pack(side="left", padx=(px(self, 4), px(self, 10)))
        self.icon = icons.make_label(self, spec.icon, size=16,
                                     style="Nav.TLabel")
        self.icon.pack(side="left", padx=(0, px(self, 12)))
        self.label = ttk.Label(self, text=spec.title, style="Nav.TLabel")
        self.label.pack(side="left")
        self.badge = components.Badge(self, 0, surface="base")
        self.badge.pack(side="right")

        for widget in (self, self.pill, self.icon, self.label, self.badge):
            widget.bind("<Button-1>", lambda _e: on_click(spec.key))
            widget.bind("<Enter>", lambda _e: self._hover(True))
            widget.bind("<Leave>", lambda _e: self._hover(False))
        self.restyle()

    def _hover(self, value):
        self.hovered = value
        self.restyle()

    def set_selected(self, value):
        self.selected = value
        self.restyle()

    def restyle(self):
        prefix = ("NavSelected" if self.selected
                  else "NavHover" if self.hovered else "Nav")
        c = ui_theme.palette()
        bg = (c["nav_selected"] if self.selected
              else c["nav_hover"] if self.hovered else c["base"])
        self.configure(style=f"{prefix}.TFrame")
        self.icon.configure(style=f"{prefix}.TLabel")
        self.label.configure(style=f"{prefix}.TLabel")
        self.pill.configure(background=bg)
        self.pill.delete("all")
        if self.selected:
            w, h = int(self.pill.cget("width")), int(self.pill.cget("height"))
            components.rounded_rect(self.pill, 0, 0, w, h, w / 2,
                                    fill=c["nav_indicator"], outline="")
        self.badge.set_background(bg)


class Shell(ttk.Frame, components.Themed):
    def __init__(self, root, app):
        super().__init__(root, style="TFrame")
        self.root = root
        self.app = app
        self.pages = {}            # key -> Page instance
        self.nav_items = {}        # key -> NavItem
        self.current = None
        self.banner = None

        root.title(app.app_name)
        w, h = WINDOW_SIZE
        root.geometry(f"{ui_theme.px(root, w)}x{ui_theme.px(root, h)}")
        root.minsize(ui_theme.px(root, MIN_SIZE[0]),
                     ui_theme.px(root, MIN_SIZE[1]))
        self._set_window_icon()

        self.pack(fill="both", expand=True)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)
        self._build_sidebar()
        self._build_content()
        self._register_theme()

        app.subscribe("navigate", self.show_page)
        app.subscribe("state", self._on_state)
        app.subscribe("unrecognised", self._on_unrecognised)
        app.subscribe("update_available", self._on_update)
        for index, spec in enumerate(pages.nav_pages()[:9], start=1):
            root.bind(f"<Control-Key-{index}>",
                      lambda _e, key=spec.key: self.show_page(key))

        self._on_state(app.state)
        self.show_page(self._first_page())

    # ---------------- layout ----------------

    def _set_window_icon(self):
        try:
            self.root.iconbitmap(default=str(gui_logic.asset_path("icon.ico")))
            return
        except Exception:
            log.debug("Shell._set_window_icon failed", exc_info=True)
            pass
        try:
            self._icon_image = tk.PhotoImage(
                file=str(gui_logic.asset_path("icon.png")))
            self.root.iconphoto(True, self._icon_image)
        except Exception:
            log.debug("Shell._set_window_icon failed", exc_info=True)
            pass

    def _app_logo(self, size):
        try:
            from PIL import Image, ImageTk

            pixels = ui_theme.px(self, size)
            image = Image.open(gui_logic.asset_path("icon.png")).convert(
                "RGBA").resize((pixels, pixels), Image.LANCZOS)
            self._logo = ImageTk.PhotoImage(image, master=self)
            return self._logo
        except Exception:
            log.debug("Shell._app_logo failed", exc_info=True)
            return None

    def _build_sidebar(self):
        px = ui_theme.px
        side = ttk.Frame(self, style="Sidebar.TFrame",
                         width=px(self, tokens.SIDEBAR_WIDTH),
                         padding=(px(self, 8), px(self, 12), px(self, 8),
                                  px(self, 12)))
        side.grid(row=0, column=0, sticky="nsw")
        side.grid_propagate(False)
        side.pack_propagate(False)
        self.sidebar = side

        head = ttk.Frame(side, style="Sidebar.TFrame",
                         padding=(px(self, 8), 0, 0, px(self, 16)))
        head.pack(fill="x")
        logo = self._app_logo(20)
        if logo is not None:
            ttk.Label(head, image=logo, style="Nav.TLabel").pack(
                side="left", padx=(0, px(self, 10)))
        ttk.Label(head, text=self.app.app_name, style="Caption.TLabel").pack(
            side="left")

        for spec in pages.nav_pages("top"):
            self._add_nav(side, spec, side_="top")

        footer = ttk.Frame(side, style="Sidebar.TFrame",
                           padding=(px(self, 12), px(self, 12), 0, 0))
        footer.pack(side="bottom", fill="x")
        row = ttk.Frame(footer, style="Sidebar.TFrame")
        row.pack(fill="x")
        self.status_dot = components.StatusDot(row, 8, surface="base")
        self.status_dot.pack(side="left", padx=(0, px(self, 8)))
        self.status_text = ttk.Label(row, text="", style="Caption.TLabel")
        self.status_text.pack(side="left")
        ttk.Label(footer, text=f"Version {self.app.version}",
                  style="Caption.TLabel").pack(anchor="w",
                                               pady=(px(self, 4), 0))

        for spec in reversed(pages.nav_pages("bottom")):
            self._add_nav(side, spec, side_="bottom")

    def _add_nav(self, parent, spec, side_):
        item = NavItem(parent, spec, self.show_page)
        item.pack(side=side_, fill="x", pady=1)
        self.nav_items[spec.key] = item

    def _build_content(self):
        content = ttk.Frame(self, style="Content.TFrame")
        content.grid(row=0, column=1, sticky="nsew")
        content.columnconfigure(0, weight=1)
        content.rowconfigure(1, weight=1)
        self.content = content
        self.page_host = ttk.Frame(content, style="Content.TFrame")
        self.page_host.grid(row=1, column=0, sticky="nsew")
        # Paint the page once the window stops being resized instead of
        # on every step of the drag (see ui.live_resize).
        self.live_resize = live_resize.LiveResize(self.root, content)

    # ---------------- pages ----------------

    def _first_page(self):
        for spec in pages.PAGES:
            try:
                module = spec.module()
                check = getattr(module, "should_show_first", None)
                if check is not None and check(self.app):
                    return spec.key
            except Exception as exc:
                log.warning("Shell._first_page failed", exc_info=True)
                print(f"[ERROR] Page '{spec.key}' check failed: {exc}")
        return "home"

    def _create_page(self, spec):
        try:
            page = spec.create(self.page_host, self.app)
        except Exception as exc:
            log.warning("Shell._create_page failed", exc_info=True)
            print(f"[ERROR] Page '{spec.key}' could not be created: {exc}")
            page = components.Page(self.page_host, self.app)
            components.EmptyState(
                page, "error", f"The {spec.title} page could not be shown",
                str(exc)).pack(fill="both", expand=True)
        return page

    def show_page(self, key):
        spec = pages.get(key)
        if spec is None:
            print(f"[WARNING] Unknown page '{key}'.")
            return
        if self.current == key:
            return
        if self.current is not None:
            old = self.pages.get(self.current)
            if old is not None:
                old.pack_forget()
                old.hide()
        page = self.pages.get(key)
        if page is None:
            page = self._create_page(spec)
            self.pages[key] = page
        page.pack(fill="both", expand=True)
        self.current = key
        for item_key, item in self.nav_items.items():
            item.set_selected(item_key == key)
        page.show()
        if key == "activity":
            self.app.activity.mark_seen()

    # ---------------- app events ----------------

    def _on_state(self, state):
        self.status_dot.set_state(state)
        self.status_text.configure(text=gui_logic.app_state_text(state))

    def _on_unrecognised(self, count):
        if count and self.current == "activity":
            self.app.activity.mark_seen()
            return
        item = self.nav_items.get("activity")
        if item is not None:
            item.badge.set(count)

    def _on_update(self, info):
        if self.banner is not None:
            self.banner.destroy()
            self.banner = None
        if info is None:
            return
        self.banner = components.InfoBar(
            self.content, gui_logic.update_banner_text(info),
            actions=[("Download", self.app.open_update_download)],
            on_close=self.app.dismiss_update, icon="update",
        )
        self.banner.grid(row=0, column=0, sticky="ew",
                         padx=ui_theme.px(self, 24),
                         pady=(ui_theme.px(self, 16), 0))

    def on_theme_changed(self):
        for item in self.nav_items.values():
            item.restyle()
        self.status_dot.set_state(self.app.state)
