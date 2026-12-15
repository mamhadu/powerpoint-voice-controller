import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import powerpoint as pp  # noqa: E402


# ---------- fake PowerPoint COM object model ----------

class Collection:
    def __init__(self, items=()):
        self.items = list(items)

    @property
    def Count(self):
        return len(self.items)

    def __call__(self, index):
        return self.items[index - 1]


class TextRange:
    def __init__(self, text):
        self.Text = text


class TextFrame:
    def __init__(self, text):
        self.TextRange = TextRange(text)
        self.HasText = -1 if text else 0


class Shape:
    def __init__(self, text=None, placeholder_type=None):
        self.HasTextFrame = -1 if text is not None else 0
        self.TextFrame = TextFrame(text or "")
        self.PlaceholderFormat = type("PF", (), {"Type": placeholder_type})()


class Shapes(Collection):
    def __init__(self, title=None, others=()):
        super().__init__(others)
        self.HasTitle = -1 if title is not None else 0
        self.Title = Shape(title) if title is not None else None


class Slide:
    def __init__(self, index, title=None, others=(), notes=""):
        self.SlideIndex = index
        self.Shapes = Shapes(title, [Shape(t) for t in others])
        notes_shapes = Shapes()
        notes_shapes.Placeholders = Collection([
            Shape("slide image", 1),
            Shape(notes, pp.PP_PLACEHOLDER_BODY),
        ])
        self.NotesPage = type("NP", (), {"Shapes": notes_shapes})()


class Presentation:
    def __init__(self, titles, app):
        self.app = app
        self.Slides = Collection(
            Slide(i, t, notes=f"notes {i}") for i, t in enumerate(titles, 1)
        )
        settings = type("Settings", (), {})()
        settings.Run = self._run
        self.SlideShowSettings = settings

    def _run(self):
        return self.app.open_show(self)


class View:
    def __init__(self, presentation):
        self.presentation = presentation
        self.position = 1
        self.State = pp.PP_SLIDESHOW_RUNNING
        self.calls = []

    @property
    def total(self):
        return self.presentation.Slides.Count

    @property
    def Slide(self):
        return self.presentation.Slides(self.position)

    @property
    def CurrentShowPosition(self):
        return self.position

    def Next(self):
        self.calls.append("Next")
        self.position = min(self.position + 1, self.total)

    def Previous(self):
        self.calls.append("Previous")
        self.position = max(self.position - 1, 1)

    def First(self):
        self.calls.append("First")
        self.position = 1

    def Last(self):
        self.calls.append("Last")
        self.position = self.total

    def GotoSlide(self, n):
        self.calls.append(("GotoSlide", n))
        self.position = n

    def Exit(self):
        self.calls.append("Exit")
        self.State = pp.PP_SLIDESHOW_DONE


class Window:
    def __init__(self, presentation):
        self.Presentation = presentation
        self.View = View(presentation)


class App:
    def __init__(self, titles=("Intro", "Agenda", "Quarterly results",
                               "Roadmap", "Questions")):
        self.presentation = Presentation(titles, self)
        self.Presentations = Collection([self.presentation])
        self.SlideShowWindows = Collection()

    @property
    def ActivePresentation(self):
        if not self.Presentations.Count:
            raise RuntimeError("no active presentation")
        return self.presentation

    def open_show(self, presentation):
        window = Window(presentation)
        window.View.position = 4  # Run() may not start on slide 1
        self.SlideShowWindows = Collection([window])
        return window

    @property
    def view(self):
        return self.SlideShowWindows(1).View


@pytest.fixture
def app():
    return App()


@pytest.fixture
def ctrl(app):
    holder = {"app": app}
    controller = pp.PowerPointController(
        app_getter=lambda: holder["app"],
    )
    controller.holder = holder
    yield controller
    controller.stop()


@pytest.fixture
def show(ctrl, app):
    assert ctrl.start() is True
    return app.view


# ---------- controller with fake COM ----------

def test_no_powerpoint_returns_defaults():
    ctrl = pp.PowerPointController(app_getter=lambda: None)
    try:
        assert ctrl.slideshow_running() is False
        assert ctrl.state() is None
        assert ctrl.next_slide() is False
        assert ctrl.start() is False
        assert ctrl.slide_titles() == []
    finally:
        ctrl.stop()


def test_exceptions_never_reach_caller():
    def boom():
        raise RuntimeError("COM gone")

    ctrl = pp.PowerPointController(app_getter=boom)
    try:
        assert ctrl.slideshow_running() is False
        assert ctrl.goto_slide(2) is False
        assert ctrl.state() is None
    finally:
        ctrl.stop()


def test_timeout_returns_default():
    release = threading.Event()

    def slow():
        release.wait(5)
        return None

    ctrl = pp.PowerPointController(app_getter=slow, timeout=0.1)
    try:
        assert ctrl.slideshow_running() is False
    finally:
        release.set()
        ctrl.stop()


def test_start_and_end(ctrl, app):
    assert ctrl.slideshow_running() is False
    assert ctrl.state() is None
    assert ctrl.start() is True
    assert app.view.position == 1
    assert ctrl.slideshow_running() is True
    assert ctrl.start() is False  # already running
    assert ctrl.end() is True
    assert ctrl.slideshow_running() is False
    assert ctrl.end() is False


def test_start_needs_presentation(ctrl, app):
    app.Presentations = Collection()
    assert ctrl.has_presentation() is False
    assert ctrl.start() is False


def test_state(ctrl, show):
    show.position = 3
    state = ctrl.state()
    assert state == {
        "slide": 3, "total": 5, "title": "Quarterly results",
        "next_title": "Roadmap", "notes": "notes 3",
        "black": False, "white": False,
    }
    show.position = 5
    assert ctrl.state()["next_title"] == ""


def test_navigation(ctrl, show):
    assert ctrl.next_slide() is True
    assert show.position == 2
    assert ctrl.previous_slide() is True
    assert show.position == 1
    assert ctrl.last_slide() is True
    assert show.position == 5
    assert ctrl.first_slide() is True
    assert show.position == 1
    assert ctrl.goto_slide(4) is True
    assert show.position == 4
    assert ctrl.goto_slide(99) is False
    assert ctrl.goto_slide("x") is False
    assert show.position == 4


def test_history_and_back(ctrl, show):
    assert ctrl.back() is False
    ctrl.goto_slide(3)
    ctrl.next_slide()           # 4, not a jump
    ctrl.goto_slide(2)          # from 4 to 2
    ctrl.last_slide()           # from 2 to 5
    assert ctrl.history() == [1, 4, 2]
    assert ctrl.back() is True
    assert show.position == 2
    assert ctrl.back() is True
    assert show.position == 4
    assert ctrl.back() is True
    assert show.position == 1
    assert ctrl.back() is False


def test_goto_current_slide_not_recorded(ctrl, show):
    ctrl.goto_slide(1)
    ctrl.first_slide()
    assert ctrl.history() == []


def test_black_white_resume(ctrl, show):
    assert ctrl.resume() is False  # nothing to resume
    assert ctrl.black() is True
    assert show.State == pp.PP_SLIDESHOW_BLACK
    assert ctrl.state()["black"] is True
    assert ctrl.resume() is True
    assert show.State == pp.PP_SLIDESHOW_RUNNING
    assert ctrl.white() is True
    assert ctrl.state()["white"] is True
    assert ctrl.resume() is True
    assert show.State == pp.PP_SLIDESHOW_RUNNING


def test_navigation_leaves_blank_screen(ctrl, show):
    ctrl.black()
    ctrl.next_slide()
    assert show.State == pp.PP_SLIDESHOW_RUNNING
    assert show.position == 2


def test_slide_titles_fallback_to_first_text_shape(ctrl, app):
    slides = app.presentation.Slides.items
    slides[1] = Slide(2, None, others=["", "Body text\x0bmore"])
    slides[2] = Slide(3, None)
    assert ctrl.slide_titles() == [
        "Intro", "Body text more", "", "Roadmap", "Questions",
    ]


def test_module_functions_use_default_controller(ctrl, monkeypatch):
    previous = pp.set_controller(ctrl)
    try:
        assert pp.start() is True
        assert pp.next_slide() is True
        assert pp.state()["slide"] == 2
        assert pp.slideshow_running() is True
    finally:
        pp.set_controller(previous)


def test_is_powerpoint_foreground_handles_errors(monkeypatch):
    import win32gui

    monkeypatch.setattr(win32gui, "GetForegroundWindow", lambda: 0)
    assert pp.is_powerpoint_foreground() is False


def test_is_powerpoint_foreground_checks_process(monkeypatch):
    import win32api
    import win32gui
    import win32process

    closed = []
    monkeypatch.setattr(win32gui, "GetForegroundWindow", lambda: 42)
    monkeypatch.setattr(win32process, "GetWindowThreadProcessId", lambda h: (1, 1234))
    monkeypatch.setattr(win32api, "OpenProcess", lambda *a: "handle")
    monkeypatch.setattr(win32api, "CloseHandle", closed.append)

    monkeypatch.setattr(win32process, "GetModuleFileNameEx",
                        lambda h, m: r"C:\Program Files\Microsoft Office\root\Office16\POWERPNT.EXE")
    assert pp.is_powerpoint_foreground() is True

    monkeypatch.setattr(win32process, "GetModuleFileNameEx",
                        lambda h, m: r"C:\Program Files\Google\Chrome\chrome.exe")
    assert pp.is_powerpoint_foreground() is False
    assert closed == ["handle", "handle"]


# ---------- editing view navigation ----------

class _EditView:
    def __init__(self, index):
        self.Slide = type("S", (), {"SlideIndex": index})()
        self.went = None

    def GotoSlide(self, n):
        self.went = n
        self.Slide.SlideIndex = n


class _EditApp:
    def __init__(self, index=2, total=5):
        self.view = _EditView(index)
        slides = type("Slides", (), {"Count": total})()
        presentation = type("P", (), {"Slides": slides})()
        self.ActiveWindow = type("W", (), {"View": self.view, "Presentation": presentation})()

    def SlideShowWindows(self, n):
        raise RuntimeError("no slideshow")

    @property
    def SlideShowWindowsCount(self):
        return 0


@pytest.mark.parametrize(
    "name, arg, expected",
    [("goto", 4, 4), ("next", None, 3), ("previous", None, 1),
     ("first", None, 1), ("last", None, 5), ("goto", 9, False),
     ("goto", "x", False), ("dance", None, False)],
)
def test_edit_navigate(monkeypatch, name, arg, expected):
    app = _EditApp()
    monkeypatch.setattr(pp, "_running_view", lambda a: None)
    ctrl = pp.PowerPointController(app_getter=lambda: app)
    try:
        assert ctrl.edit_navigate(name, arg) == expected
        if expected:
            assert app.view.went == expected
    finally:
        ctrl.stop()


def test_edit_navigate_refuses_while_slideshow_runs(monkeypatch):
    app = _EditApp()
    monkeypatch.setattr(pp, "_running_view", lambda a: object())
    ctrl = pp.PowerPointController(app_getter=lambda: app)
    try:
        assert ctrl.edit_navigate("goto", 3) is False
        assert app.view.went is None
    finally:
        ctrl.stop()
