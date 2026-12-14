"""Page registry.

Each page lives in its own module of this package and is listed in PAGES.
The shell creates a page lazily the first time it is shown, by calling the
spec's factory: either a "module:ClassName" string (imported on demand) or
any callable(parent, app) -> Page.

A page module may also define ``should_show_first(app) -> bool``; the shell
asks the specs in order at startup and opens the first page that answers
True (used by onboarding), else "home".

Add or replace a page at runtime with register_page(...).
"""
import importlib
from dataclasses import dataclass


@dataclass
class PageSpec:
    key: str             # "home", used by app.navigate(key)
    title: str           # shown in the sidebar and as the page title
    icon: str            # ui.icons name
    factory: object      # "ui.pages.home:HomePage" or callable(parent, app)
    in_nav: bool = True  # listed in the sidebar
    position: str = "top"  # "top" or "bottom" group of the sidebar

    def create(self, parent, app):
        return resolve(self.factory)(parent, app)

    def module(self):
        if isinstance(self.factory, str):
            return importlib.import_module(self.factory.split(":")[0])
        return None


PAGES = [
    PageSpec("home", "Home", "home", "ui.pages.home:HomePage"),
    PageSpec("commands", "Commands", "commands",
             "ui.pages.commands:CommandsPage"),
    PageSpec("activity", "Activity", "activity",
             "ui.pages.activity:ActivityPage"),
    PageSpec("settings", "Settings", "settings",
             "ui.pages.settings:SettingsPage", position="bottom"),
    PageSpec("onboarding", "Welcome", "lightning",
             "ui.pages.onboarding:OnboardingPage", in_nav=False),
]


def resolve(factory):
    """The callable behind a factory ("module:Class" string or callable)."""
    if isinstance(factory, str):
        module_name, _, attr = factory.partition(":")
        return getattr(importlib.import_module(module_name), attr)
    return factory


def register_page(key, title, icon, factory, in_nav=True, position="top"):
    """Add a page, or replace the spec with the same key (keeps its order)."""
    spec = PageSpec(key, title, icon, factory, in_nav, position)
    for index, existing in enumerate(PAGES):
        if existing.key == key:
            PAGES[index] = spec
            return spec
    PAGES.append(spec)
    return spec


def get(key):
    for spec in PAGES:
        if spec.key == key:
            return spec
    return None


def nav_pages(position=None):
    return [spec for spec in PAGES if spec.in_nav
            and (position is None or spec.position == position)]
