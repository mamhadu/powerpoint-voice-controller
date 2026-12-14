"""PowerPoint control through COM.

COM objects are bound to the apartment (thread) that created them, so a single
daemon worker thread owns every PowerPoint object. The public functions queue
work to that thread and wait for the result with a timeout; they return
None/False on any failure and never raise to the caller.

PowerPoint is never launched from here: the running instance is looked up with
GetActiveObject for every task and released afterwards, so closing PowerPoint
is never prevented by a lingering reference and a restarted PowerPoint is
picked up automatically.

The worker also refreshes the slide titles of the current presentation every
REFRESH_INTERVAL seconds (only while PowerPoint runs) and notifies the
recogniser vocabulary (``vocabulary.changed()``) when the set of titles
changes, so the titles can be spoken in "go to the <title> slide".
"""

import os
import queue
import re
import threading
import time
from difflib import SequenceMatcher

import vocabulary
from user_aliases import FILLER_WORDS

# PpSlideShowState
PP_SLIDESHOW_RUNNING = 1
PP_SLIDESHOW_PAUSED = 2
PP_SLIDESHOW_BLACK = 3
PP_SLIDESHOW_WHITE = 4
PP_SLIDESHOW_DONE = 5

# PpPlaceholderType
PP_PLACEHOLDER_BODY = 2

DEFAULT_TIMEOUT = 2.0
REFRESH_INTERVAL = 5.0
HISTORY_LIMIT = 50

# Fuzzy title matching: the best title must score at least TITLE_MIN_SCORE
# and beat the runner-up by TITLE_MIN_MARGIN.
TITLE_MIN_SCORE = 0.6
TITLE_MIN_MARGIN = 0.1
TITLE_WORD_RATIO = 0.8

POWERPOINT_EXE = "powerpnt.exe"
POWERPOINT_WINDOW_CLASS = "PPTFrameClass"

# Set (for example by the test suite) to never touch a real PowerPoint.
DISABLE_ENV = "PPVC_NO_POWERPOINT"

_STOP = object()


# ============================================================
# TEXT HELPERS AND TITLE MATCHING
# ============================================================

def _clean_text(text):
    """PowerPoint uses \\r / \\x0b for breaks: return single-line text."""
    return " ".join(str(text or "").replace("\x0b", " ").split())


def title_words(text):
    """Lower-case words of a title or utterance, without filler words."""
    words = re.findall(r"[a-z0-9']+", str(text).lower())
    return [word for word in words if word not in FILLER_WORDS]


def _word_close(heard, expected):
    if heard == expected:
        return True
    if min(len(heard), len(expected)) < 4:
        return False
    return SequenceMatcher(None, heard, expected).ratio() >= TITLE_WORD_RATIO


def title_score(spoken, title):
    """Similarity 0..1 between spoken words and title words (lists)."""
    if not spoken or not title:
        return 0.0
    if spoken == title:
        return 1.0
    if "".join(spoken) == "".join(title):  # "road map" vs "Roadmap"
        return 0.95

    spoken_set, title_set = set(spoken), set(title)
    spoken_hits = sum(
        1 for w in spoken_set if any(_word_close(w, t) for t in title_set)
    )
    title_hits = sum(
        1 for t in title_set if any(_word_close(w, t) for w in spoken_set)
    )
    ratio = SequenceMatcher(None, " ".join(spoken), " ".join(title)).ratio()

    return (
        0.5 * spoken_hits / len(spoken_set)
        + 0.3 * title_hits / len(title_set)
        + 0.2 * ratio
    )


def best_title_match(spoken, titles):
    """Return the 0-based index of the title clearly matching SPOKEN, or None.

    Titles that normalise to the same words count once (the first slide
    wins), so a repeated title does not make the match ambiguous.
    """
    spoken_words = title_words(spoken)
    if not spoken_words:
        return None

    scored = []
    seen = set()
    for index, title in enumerate(titles):
        words = title_words(title)
        key = tuple(words)
        if not words or key in seen:
            continue
        seen.add(key)
        scored.append((title_score(spoken_words, words), index))

    if not scored:
        return None

    scored.sort(key=lambda item: (-item[0], item[1]))
    best_score, best_index = scored[0]

    if best_score < TITLE_MIN_SCORE:
        return None
    if len(scored) > 1 and best_score - scored[1][0] < TITLE_MIN_MARGIN:
        return None
    return best_index


# ============================================================
# COM OBJECT HELPERS (worker thread only)
# ============================================================

def _default_app_getter():
    """Return the running PowerPoint.Application, or None. Never launches it."""
    if os.environ.get(DISABLE_ENV):
        return None

    try:
        import win32gui

        if not win32gui.FindWindow(POWERPOINT_WINDOW_CLASS, None):
            return None
    except Exception:
        pass

    try:
        import win32com.client

        return win32com.client.GetActiveObject("PowerPoint.Application")
    except Exception:
        return None


def _co_initialize():
    try:
        import pythoncom

        pythoncom.CoInitialize()
        return pythoncom
    except Exception:
        return None


def _slide_title(slide):
    shapes = slide.Shapes

    try:
        if shapes.HasTitle:
            text = _clean_text(shapes.Title.TextFrame.TextRange.Text)
            if text:
                return text
    except Exception:
        pass

    for i in range(1, shapes.Count + 1):
        try:
            shape = shapes(i)
            if shape.HasTextFrame and shape.TextFrame.HasText:
                text = _clean_text(shape.TextFrame.TextRange.Text)
                if text:
                    return text
        except Exception:
            continue
    return ""


def _slide_notes(slide):
    try:
        placeholders = slide.NotesPage.Shapes.Placeholders
        for i in range(1, placeholders.Count + 1):
            shape = placeholders(i)
            if (
                shape.PlaceholderFormat.Type == PP_PLACEHOLDER_BODY
                and shape.HasTextFrame
            ):
                return str(shape.TextFrame.TextRange.Text or "").replace(
                    "\r", "\n"
                ).replace("\x0b", "\n").strip()
    except Exception:
        pass
    return ""


def _presentation_titles(presentation):
    slides = presentation.Slides
    titles = []
    for i in range(1, slides.Count + 1):
        try:
            titles.append(_slide_title(slides(i)))
        except Exception:
            titles.append("")
    return titles


def _show_window(app):
    try:
        if app.SlideShowWindows.Count < 1:
            return None
        return app.SlideShowWindows(1)
    except Exception:
        return None


def _running_view(app):
    """View of the running slideshow, or None."""
    window = _show_window(app)
    if window is None:
        return None
    view = window.View
    if view.State == PP_SLIDESHOW_DONE:
        return None
    return view


def _current_presentation(app):
    window = _show_window(app)
    if window is not None:
        return window.Presentation
    try:
        return app.ActivePresentation
    except Exception:
        pass
    if app.Presentations.Count > 0:
        return app.Presentations(1)
    return None


def _current_index(view):
    try:
        return int(view.Slide.SlideIndex)
    except Exception:
        return int(view.CurrentShowPosition)


def _leave_blank(view):
    """Black/white screen -> back to the slide before navigating."""
    if view.State in (PP_SLIDESHOW_BLACK, PP_SLIDESHOW_WHITE):
        view.State = PP_SLIDESHOW_RUNNING


# ============================================================
# CONTROLLER
# ============================================================

class PowerPointController:
    """Owns the COM worker thread. APP_GETTER is the seam used by tests."""

    def __init__(
        self,
        app_getter=None,
        timeout=DEFAULT_TIMEOUT,
        refresh_interval=REFRESH_INTERVAL,
        on_titles_changed=None,
    ):
        self._get_app = app_getter or _default_app_getter
        self._timeout = timeout
        self._refresh_interval = refresh_interval
        self._on_titles_changed = on_titles_changed or vocabulary.changed
        self._tasks = queue.Queue()
        self._thread = None
        self._lock = threading.Lock()
        self._history = []
        self._titles = ()

    # ---------- worker plumbing ----------

    def ensure_started(self):
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._worker,
                    name="PowerPointCOM",
                    daemon=True,
                )
                self._thread.start()

    def stop(self, timeout=2.0):
        thread = self._thread
        if thread is not None and thread.is_alive():
            self._tasks.put(_STOP)
            thread.join(timeout)

    def _worker(self):
        com = _co_initialize()
        try:
            self.refresh_titles()
            next_refresh = time.monotonic() + self._refresh_interval

            while True:
                wait = max(0.0, next_refresh - time.monotonic())
                try:
                    task = self._tasks.get(timeout=wait)
                except queue.Empty:
                    task = None

                if task is _STOP:
                    break

                if task is not None:
                    self._run_task(*task)

                if time.monotonic() >= next_refresh:
                    self.refresh_titles()
                    next_refresh = time.monotonic() + self._refresh_interval
        finally:
            if com is not None:
                try:
                    com.CoUninitialize()
                except Exception:
                    pass

    @staticmethod
    def _run_task(func, box, done, cancelled):
        try:
            if not cancelled.is_set():
                box.append(func())
        except Exception as error:
            print(f"[POWERPOINT] {error}")
        finally:
            done.set()

    def _with_app(self, func):
        app = self._get_app()
        if app is None:
            return None
        try:
            return func(app)
        finally:
            del app

    def call(self, func, default=None):
        """Run FUNC(app) on the worker thread; DEFAULT on failure/timeout."""
        work = lambda: self._with_app(func)  # noqa: E731

        if threading.current_thread() is self._thread:
            try:
                result = work()
            except Exception:
                result = None
            return default if result is None else result

        self.ensure_started()
        box, done, cancelled = [], threading.Event(), threading.Event()
        self._tasks.put((work, box, done, cancelled))

        if not done.wait(self._timeout):
            cancelled.set()  # skip it if it has not started yet
            return default

        if not box or box[0] is None:
            return default
        return box[0]

    # ---------- titles ----------

    def refresh_titles(self):
        """Re-read the titles; notify the vocabulary when they changed."""
        def read(app):
            presentation = _current_presentation(app)
            return () if presentation is None else tuple(
                _presentation_titles(presentation)
            )

        try:
            titles = self._with_app(read) or ()
        except Exception:
            titles = ()

        if titles != self._titles:
            self._titles = titles
            try:
                self._on_titles_changed()
            except Exception:
                pass
        return list(titles)

    def cached_titles(self):
        return list(self._titles)

    def slide_titles(self):
        """Titles of every slide (index 0 = slide 1); [] when unavailable."""
        return self.call(
            lambda app: _presentation_titles(_current_presentation(app)),
            default=[],
        )

    # ---------- queries ----------

    def slideshow_running(self):
        return bool(self.call(
            lambda app: _running_view(app) is not None, default=False
        ))

    def has_presentation(self):
        return bool(self.call(
            lambda app: app.Presentations.Count > 0, default=False
        ))

    def state(self):
        def read(app):
            view = _running_view(app)
            if view is None:
                return None
            presentation = app.SlideShowWindows(1).Presentation
            slides = presentation.Slides
            total = int(slides.Count)
            index = _current_index(view)
            show_state = view.State

            title = notes = next_title = ""
            if 1 <= index <= total:
                slide = slides(index)
                title = _slide_title(slide)
                notes = _slide_notes(slide)
            if 1 <= index + 1 <= total:
                next_title = _slide_title(slides(index + 1))

            return {
                "slide": index,
                "total": total,
                "title": title,
                "next_title": next_title,
                "notes": notes,
                "black": show_state == PP_SLIDESHOW_BLACK,
                "white": show_state == PP_SLIDESHOW_WHITE,
            }

        return self.call(read)

    # ---------- navigation ----------

    def _navigate(self, move):
        def run(app):
            view = _running_view(app)
            if view is None:
                return False
            _leave_blank(view)
            return move(app, view) is not False

        return bool(self.call(run, default=False))

    def _remember(self, view, target=None):
        current = _current_index(view)
        if target is not None and current == target:
            return
        if self._history and self._history[-1] == current:
            return
        self._history.append(current)
        del self._history[:-HISTORY_LIMIT]

    def next_slide(self):
        return self._navigate(lambda app, view: view.Next())

    def previous_slide(self):
        return self._navigate(lambda app, view: view.Previous())

    def first_slide(self):
        def move(app, view):
            self._remember(view, 1)
            view.First()
        return self._navigate(move)

    def last_slide(self):
        def move(app, view):
            total = int(app.SlideShowWindows(1).Presentation.Slides.Count)
            self._remember(view, total)
            view.Last()
        return self._navigate(move)

    def _goto(self, app, view, number):
        total = int(app.SlideShowWindows(1).Presentation.Slides.Count)
        if not 1 <= number <= total:
            return False
        self._remember(view, number)
        view.GotoSlide(number)
        return True

    def goto_slide(self, number):
        try:
            number = int(number)
        except (TypeError, ValueError):
            return False
        return self._navigate(
            lambda app, view: self._goto(app, view, number)
        )

    def goto_title(self, spoken):
        def move(app, view):
            presentation = app.SlideShowWindows(1).Presentation
            index = best_title_match(spoken, _presentation_titles(presentation))
            if index is None:
                return False
            return self._goto(app, view, index + 1)
        return self._navigate(move)

    def back(self):
        def move(app, view):
            current = _current_index(view)
            while self._history and self._history[-1] == current:
                self._history.pop()
            if not self._history:
                return False
            view.GotoSlide(self._history.pop())
            return True
        return self._navigate(move)

    def history(self):
        return list(self._history)

    # ---------- screen ----------

    def _set_state(self, value, only_from=None):
        def run(app):
            view = _running_view(app)
            if view is None:
                return False
            if only_from is not None and view.State not in only_from:
                return False
            view.State = value
            return True
        return bool(self.call(run, default=False))

    def black(self):
        return self._set_state(PP_SLIDESHOW_BLACK)

    def white(self):
        return self._set_state(PP_SLIDESHOW_WHITE)

    def resume(self):
        """Leave a black/white screen; False if the screen was not blanked."""
        return self._set_state(
            PP_SLIDESHOW_RUNNING,
            only_from=(PP_SLIDESHOW_BLACK, PP_SLIDESHOW_WHITE),
        )

    # ---------- show ----------

    def start(self):
        """Run the active presentation's slideshow from slide 1."""
        def run(app):
            if _running_view(app) is not None:
                return False
            presentation = app.ActivePresentation
            window = presentation.SlideShowSettings.Run()
            self._history.clear()
            try:
                window.View.First()
            except Exception:
                pass
            return True
        return bool(self.call(run, default=False))

    def end(self):
        def run(app):
            view = _running_view(app)
            if view is None:
                return False
            view.Exit()
            self._history.clear()
            return True
        return bool(self.call(run, default=False))


# ============================================================
# FOREGROUND CHECK
# ============================================================

def is_powerpoint_foreground():
    """True when the foreground window belongs to the POWERPNT.EXE process."""
    try:
        import win32api
        import win32con
        import win32gui
        import win32process

        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return False

        _thread_id, pid = win32process.GetWindowThreadProcessId(hwnd)
        if not pid:
            return False

        handle = win32api.OpenProcess(
            win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ,
            False,
            pid,
        )
        try:
            path = win32process.GetModuleFileNameEx(handle, 0)
        finally:
            win32api.CloseHandle(handle)

        return os.path.basename(path).lower() == POWERPOINT_EXE
    except Exception:
        return False


# ============================================================
# MODULE-LEVEL API (default controller)
# ============================================================

_controller = None
_controller_lock = threading.Lock()


def controller():
    global _controller
    with _controller_lock:
        if _controller is None:
            _controller = PowerPointController()
        return _controller


def set_controller(new):
    """Replace the default controller (tests); returns the previous one."""
    global _controller
    with _controller_lock:
        previous, _controller = _controller, new
    return previous


def slideshow_running():
    return controller().slideshow_running()


def has_presentation():
    return controller().has_presentation()


def state():
    return controller().state()


def next_slide():
    return controller().next_slide()


def previous_slide():
    return controller().previous_slide()


def first_slide():
    return controller().first_slide()


def last_slide():
    return controller().last_slide()


def goto_slide(number):
    return controller().goto_slide(number)


def goto_title(spoken):
    return controller().goto_title(spoken)


def back():
    return controller().back()


def black():
    return controller().black()


def white():
    return controller().white()


def resume():
    return controller().resume()


def start():
    return controller().start()


def end():
    return controller().end()


def slide_titles():
    return controller().slide_titles()


def titles_provider():
    """Vocabulary provider: normalised titles of the current presentation.

    Uses the cache refreshed by the worker (never blocks on COM) and starts
    the worker on first use.
    """
    ctrl = controller()
    ctrl.ensure_started()
    phrases = []
    for title in ctrl.cached_titles():
        words = title_words(title)
        if words:
            phrases.append(" ".join(words))
    return phrases


vocabulary.register_provider(titles_provider)
