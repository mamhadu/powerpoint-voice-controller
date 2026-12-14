"""First-run onboarding (stub of the foundation; not shown yet).

The onboarding agent replaces this with: choose the microphone, say "next
slide", green check. The shell opens this page first when
should_show_first(app) returns True; it sets settings.onboarding_done when
finished and navigates to "home".
"""
from tkinter import ttk

from ui import components as ui


def should_show_first(app):
    """True to open onboarding instead of Home at startup (stub: never)."""
    return False


class OnboardingPage(ui.Page):
    title = "Welcome"

    def __init__(self, parent, app):
        super().__init__(parent, app)
        px = self.px
        ttk.Label(self, text="Welcome", style="Title.TLabel").pack(
            anchor="w", padx=px(24), pady=(px(24), px(8)))
        ttk.Label(self, style="Secondary.TLabel",
                  text="Choose your microphone on the Home page, press "
                       "Start and say \"next slide\".").pack(
            anchor="w", padx=px(24))
        ttk.Button(self, text="Get started", style="Accent.TButton",
                   command=self._done).pack(anchor="w", padx=px(24),
                                            pady=px(16))

    def _done(self):
        self.app.set_setting("onboarding_done", True)
        self.app.navigate("home")
